"""The requests of the dictation and of the invoices."""

import json
from dataclasses import replace

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer
from conftest import (
    DICTATION_URL,
    INVOICES_URL,
    PROFILES_URL,
    invoices_payload,
    meters_payload,
    token_response,
)

from aiomvm import (
    DictationStatus,
    MvmAuth,
    MvmAuthError,
    MvmClient,
    MvmConnectionError,
    MvmParseError,
    MvmRateLimitError,
    MvmRejectedError,
    MvmUnknownOutcomeError,
    ReadingInput,
)
from aiomvm import client as client_module
from aiomvm.const import TOKEN_URL
from aiomvm.parsers import parse_meters

FINISHED = {"meroallasSztornozva": False}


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
    session.add("PUT", f"{DICTATION_URL}/befejezes", json=FINISHED)
    checked = await mvm.async_validate_readings(meter.place, readings)
    assert checked.status is DictationStatus.PREPARED
    await mvm.async_start_dictation(meter.place, readings)
    await mvm.async_finish_dictation(meter.place, readings, "S1")
    sent = session.calls[-1][2]["data"]
    body = json.loads(b"".join([chunk async for chunk in sent]))
    assert body["jovahagyas"] is True
    assert body["diktalasSessionId"] == "S1"
    assert body["meroallasok"][0]["meroallas"] == 12100


async def test_finishing_is_never_repeated(session) -> None:
    mvm = client(session)
    meter = parse_meters(meters_payload())[0]
    session.add("PUT", f"{DICTATION_URL}/befejezes", status=401)
    with pytest.raises(MvmAuthError):
        await mvm.async_finish_dictation(
            meter.place, [ReadingInput(meter.registers[0], 1)], "S1"
        )
    assert [call[0] for call in session.calls].count("PUT") == 1


async def test_unknown_partner_is_refused(session) -> None:
    mvm = client(session)
    meter = parse_meters(meters_payload())[0]
    place = replace(meter.place, partner_id=None)
    with pytest.raises(MvmRejectedError):
        await mvm.async_start_dictation(place, [])
    assert session.calls == []


async def test_profile_stays_when_reloading_fails(session) -> None:
    mvm = client(session)
    session.add("POST", PROFILES_URL, json={"aktivProfil": 7})
    session.add("GET", INVOICES_URL, json=invoices_payload())
    await mvm.async_load_profile()
    session.add("POST", PROFILES_URL, status=500)
    with pytest.raises(MvmConnectionError):
        await mvm.async_load_profile()
    assert "Application-User-Profile" not in session.calls[-1][2]["headers"]
    await mvm.async_get_invoices()
    assert session.calls[-1][2]["headers"]["Application-User-Profile"] == "7"


async def test_cancelled_reading_is_an_error(session) -> None:
    mvm = client(session)
    meter = parse_meters(meters_payload())[0]
    session.add("PUT", f"{DICTATION_URL}/befejezes", json={"meroallasSztornozva": True})
    with pytest.raises(MvmRejectedError):
        await mvm.async_finish_dictation(
            meter.place, [ReadingInput(meter.registers[0], 1)], "S1"
        )


@pytest.mark.parametrize("answer", [{"status": 500}, {"text": "<html>"}])
async def test_finishing_without_an_answer_is_unknown(session, answer) -> None:
    mvm = client(session)
    meter = parse_meters(meters_payload())[0]
    session.add("PUT", f"{DICTATION_URL}/befejezes", **answer)
    with pytest.raises(MvmUnknownOutcomeError) as error:
        await mvm.async_finish_dictation(
            meter.place, [ReadingInput(meter.registers[0], 1)], "S1"
        )
    # The parse error underneath doesn't carry the response.
    assert getattr(error.value.__cause__, "__cause__", None) is None
    assert session.calls[-1][2]["raise_for_status"] is False
    assert session.calls[0][2]["raise_for_status"] is False


async def test_refused_profile_is_forgotten(session) -> None:
    mvm = client(session)
    session.add("POST", PROFILES_URL, json={"aktivProfil": 7})
    session.add("GET", INVOICES_URL, json=invoices_payload())
    await mvm.async_load_profile()
    session.add("POST", PROFILES_URL, status=404)
    with pytest.raises(MvmRejectedError):
        await mvm.async_load_profile()
    await mvm.async_get_invoices()
    assert "Application-User-Profile" not in session.calls[-1][2]["headers"]


async def test_finishing_is_not_resent_on_a_broken_connection(monkeypatch) -> None:
    """aiohttp would resend a PUT on a kept-alive connection that the server drops."""
    received: list[str] = []

    async def handle(request: web.Request) -> web.Response:
        # Before reading: an empty resend would hang while the body is awaited.
        received.append(request.method)
        await request.read()
        if request.method == "PUT":
            request.transport.close()
        return web.json_response({"meroorak": []})

    app = web.Application()
    app.router.add_route("*", "/{path:.*}", handle)
    async with TestServer(app) as server, aiohttp.ClientSession() as http:
        monkeypatch.setattr(client_module, "API_URL", str(server.make_url("/")))
        auth = MvmAuth(http, "refresh-0")

        async def token(*, rejected: str | None = None) -> str:
            return "token"

        monkeypatch.setattr(auth, "async_access_token", token)
        mvm = MvmClient(http, auth)
        meter = parse_meters(meters_payload())[0]
        await mvm.async_get_meters()  # leaves a connection to be reused
        with pytest.raises(MvmUnknownOutcomeError):
            await mvm.async_finish_dictation(
                meter.place, [ReadingInput(meter.registers[0], 1)], "S1"
            )
    assert received == ["POST", "PUT"]


async def test_rate_limited_finish_is_not_an_unknown_outcome(session) -> None:
    mvm = client(session)
    meter = parse_meters(meters_payload())[0]
    session.add("PUT", f"{DICTATION_URL}/befejezes", status=429)
    with pytest.raises(MvmRateLimitError):
        await mvm.async_finish_dictation(
            meter.place, [ReadingInput(meter.registers[0], 1)], "S1"
        )


async def test_failed_refresh_before_finishing_sends_nothing(session) -> None:
    session.add("POST", TOKEN_URL, status=500)
    mvm = MvmClient(session, MvmAuth(session, "refresh-0"))
    meter = parse_meters(meters_payload())[0]
    with pytest.raises(MvmConnectionError):
        await mvm.async_finish_dictation(
            meter.place, [ReadingInput(meter.registers[0], 1)], "S1"
        )
    assert [call[0] for call in session.calls] == ["POST"]


@pytest.mark.parametrize("url", [TOKEN_URL, INVOICES_URL])
async def test_unreadable_answers_are_not_kept_in_the_error(session, url) -> None:
    mvm = client(session)
    session.add("POST" if url == TOKEN_URL else "GET", url, text="<secret>")
    with pytest.raises(MvmParseError) as error:
        await mvm.async_get_invoices()
    assert error.value.__cause__ is None
    assert error.value.__context__ is None


async def test_finishing_asks_for_the_token_once(session, monkeypatch) -> None:
    mvm = client(session)
    meter = parse_meters(meters_payload())[0]
    session.add("PUT", f"{DICTATION_URL}/befejezes", json=FINISHED)
    asked: list[str] = []

    async def token(*, rejected: str | None = None) -> str:
        if asked:
            raise MvmConnectionError
        asked.append("token")
        return "token"

    monkeypatch.setattr(mvm._auth, "async_access_token", token)
    await mvm.async_finish_dictation(
        meter.place, [ReadingInput(meter.registers[0], 1)], "S1"
    )
    assert session.calls[-1][0] == "PUT"


@pytest.mark.parametrize("lifetime", ["<secret>", None])
async def test_bad_token_field_is_not_kept_in_the_error(session, lifetime) -> None:
    session.add("POST", TOKEN_URL, json={**token_response(), "expires_in": lifetime})
    with pytest.raises(MvmParseError) as error:
        await MvmAuth(session, "refresh-0").async_access_token()
    assert error.value.__cause__ is None
    assert error.value.__context__ is None


@pytest.mark.parametrize(
    "answer",
    [
        {"json": {}},
        {"json": []},
        {"json": {"meroallasSztornozva": "false"}},
        {"json": {"meroallasSztornozva": 0}},
        {"status": 204},
    ],
)
async def test_finishing_needs_an_explicit_answer(session, answer) -> None:
    mvm = client(session)
    meter = parse_meters(meters_payload())[0]
    session.add("PUT", f"{DICTATION_URL}/befejezes", **answer)
    with pytest.raises(MvmUnknownOutcomeError):
        await mvm.async_finish_dictation(
            meter.place, [ReadingInput(meter.registers[0], 1)], "S1"
        )


async def test_body_leaves_out_what_mvm_did_not_send(session) -> None:
    mvm = client(session)
    payload = meters_payload()
    meter_data = payload["meroorak"][0]["meroorak"][0]["meroora"]
    del meter_data["szamlaloAzonosito"]
    del meter_data["szamlaloTipus"]
    meter = parse_meters(payload)[0]
    session.add("POST", f"{DICTATION_URL}/meroallas-validacio", json={})
    await mvm.async_validate_readings(
        meter.place, [ReadingInput(meter.registers[0], 12100)]
    )
    sent = session.calls[-1][2]["data"]
    body = json.loads(b"".join([chunk async for chunk in sent]))
    assert body["meroallasok"] == [{"gyariSzam": "E100", "meroallas": 12100}]
