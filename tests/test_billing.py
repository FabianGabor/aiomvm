"""Billing data of electricity invoices."""

import traceback

import aiohttp
import pytest
from conftest import token_response

from aiomvm import (
    MvmAuth,
    MvmClient,
    MvmConnectionError,
    MvmParseError,
    MvmRejectedError,
)
from aiomvm.const import API_URL, TOKEN_URL
from aiomvm.parsers import parse_billing_data, parse_invoices

# A constant, so that the source lines in a traceback do not spell it out.
SECRET_NUMBER = "SECRET123"


@pytest.fixture
def client(session) -> MvmClient:
    return MvmClient(session, MvmAuth(session, "refresh-0"))


def url(number: str) -> str:
    return f"{API_URL}api/v1/aram-szamlamagyarazo/{number}/szamlazasi-adatok"


def test_meters_and_tariffs() -> None:
    data = {
        "diktalasAdatok": {"meroGyariszamList": ["E1", " E1 ", "E2", "", None]},
        "partnerAdatok": {"tarifaList": ["A1", "GEO", "A1"]},
    }
    parsed = parse_billing_data(data)
    assert (parsed.meter_serials, parsed.tariffs) == (("E1", "E2"), ("A1", "GEO"))


@pytest.mark.parametrize(
    "data",
    [
        {},
        {"diktalasAdatok": None, "partnerAdatok": []},
        {"diktalasAdatok": {}, "partnerAdatok": {"tarifaList": "A1"}},
    ],
)
def test_missing_lists_are_empty(data) -> None:
    parsed = parse_billing_data(data)
    assert (parsed.meter_serials, parsed.tariffs) == ((), ())


def test_not_an_object() -> None:
    with pytest.raises(MvmParseError):
        parse_billing_data([])


@pytest.mark.parametrize(
    ("raw", "expected"), [(True, True), (False, False), (None, None)]
)
def test_explanation_flag_of_invoices(raw, expected) -> None:
    info = {"szamlaSorszam": "S1", "szamlamagyarazoAvailable": raw}
    place = {"felhasznalasiHelyId": "FH1"}
    invoices = parse_invoices(
        {"aktualisSzamlaList": [{"felhasznalasiHely": place, "szamlaInfo": info}]}
    )
    assert invoices.invoices[0].explanation_available is expected


@pytest.mark.parametrize("number", ["", ".", ".."])
async def test_unusable_number_sends_nothing(client, session, number) -> None:
    with pytest.raises(MvmRejectedError):
        await client.async_get_billing_data(number)
    assert session.calls == []


async def test_request(client, session) -> None:
    session.add("POST", TOKEN_URL, json=token_response())
    # A slash must not become a part of the path.
    session.add(
        "GET",
        url("S%2F1"),
        json={"partnerAdatok": {"tarifaList": ["B"]}},
    )
    assert (await client.async_get_billing_data("S/1")).tariffs == ("B",)


@pytest.mark.parametrize("error", [aiohttp.ClientError, TimeoutError])
async def test_the_number_stays_out_of_errors(client, session, error) -> None:
    session.add("POST", TOKEN_URL, json=token_response())
    address = url(SECRET_NUMBER)
    session.add("GET", address, exc=error(f"failed for url='{address}'"))
    with pytest.raises(MvmConnectionError) as caught:
        await client.async_get_billing_data(SECRET_NUMBER)
    assert SECRET_NUMBER not in "".join(traceback.format_exception(caught.value))
    assert caught.value.__context__ is None


def test_numeric_serials_are_kept() -> None:
    data = {"diktalasAdatok": {"meroGyariszamList": [123, "123", True]}}
    assert parse_billing_data(data).meter_serials == ("123",)


def test_field_names_without_values() -> None:
    data = {
        "partnerAdatok": {"tarifaList": ["A1"], "12345678": "x"},
        "Kovacs Janos": 1,
        "egyeb": "secret",
    }
    assert parse_billing_data(data).fields == (
        "egyeb",
        "partnerAdatok",
        "partnerAdatok.tarifaList",
    )
