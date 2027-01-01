"""Billing data of electricity invoices."""

import pytest
from conftest import token_response

from aiomvm import (
    BillingData,
    MvmAuth,
    MvmClient,
    MvmParseError,
    MvmRejectedError,
)
from aiomvm.const import API_URL, TOKEN_URL
from aiomvm.parsers import parse_billing_data, parse_invoices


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
    assert parse_billing_data(data) == BillingData(("E1", "E2"), ("A1", "GEO"))


@pytest.mark.parametrize(
    "data",
    [
        {},
        {"diktalasAdatok": None, "partnerAdatok": []},
        {"diktalasAdatok": {}, "partnerAdatok": {"tarifaList": "A1"}},
    ],
)
def test_missing_lists_are_empty(data) -> None:
    assert parse_billing_data(data) == BillingData((), ())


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
    assert await client.async_get_billing_data("S/1") == BillingData((), ("B",))
