"""The requests of the dictation and of the invoices."""

from conftest import (
    DICTATION_URL,
    INVOICES_URL,
    PROFILES_URL,
    invoices_payload,
    meters_payload,
    token_response,
)

from aiomvm import DictationStatus, MvmAuth, MvmClient, ReadingInput
from aiomvm.const import TOKEN_URL
from aiomvm.parsers import parse_meters


def client(session):
    session.add("POST", TOKEN_URL, json=token_response())
    return MvmClient(session, MvmAuth(session, "refresh-0"))


async def test_profile_and_invoices(session) -> None:
    mvm = client(session)
    session.add("POST", PROFILES_URL, json={"aktivProfil": 7})
    session.add("GET", INVOICES_URL, json=invoices_payload())
    await mvm.async_load_profile()
    assert (await mvm.async_get_invoices()).total_due == 12345
    assert session.calls[-1][2]["headers"]["Application-User-Profile"] == "7"
    assert session.calls[-1][2]["allow_redirects"] is False


async def test_dictation_steps(session) -> None:
    mvm = client(session)
    meter = parse_meters(meters_payload())[0]
    readings = [ReadingInput(meter.registers[0], 12100)]
    session.add("POST", f"{DICTATION_URL}/meroallas-validacio", json={})
    session.add(
        "POST",
        f"{DICTATION_URL}/inditas",
        json={"diktalasAllapot": "ELOKESZITETT"},
    )
    session.add("PUT", f"{DICTATION_URL}/befejezes", json={})
    checked = await mvm.async_validate_readings(meter.place, readings)
    assert checked.status is DictationStatus.PREPARED
    await mvm.async_start_dictation(meter.place, readings)
    await mvm.async_finish_dictation(meter.place, readings, "S1")
    body = session.calls[-1][2]["json"]
    assert body["jovahagyas"] is True
    assert body["diktalasSessionId"] == "S1"
    assert body["meroallasok"][0]["meroallas"] == 12100
