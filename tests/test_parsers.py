"""Parsers of the API responses."""

import dataclasses
import typing
from datetime import date

import pytest
from conftest import invoices_payload, meters_payload

import aiomvm
from aiomvm import (
    DictationStatus,
    MvmParseError,
    ReadingQuality,
    Utility,
)
from aiomvm.parsers import (
    parse_active_profile,
    parse_dictation,
    parse_invoices,
    parse_meters,
)


def test_meters() -> None:
    electricity, gas = parse_meters(meters_payload())
    assert electricity.place.id == "FH1"
    assert electricity.place.partner_id == "UP1"
    assert electricity.place.utility is Utility.ELECTRICITY
    assert electricity.dictation_enabled
    assert electricity.dictation_period.end == date(2027, 1, 15)
    assert [r.key for r in electricity.registers] == ["E100-1", "E100-2"]
    assert electricity.registers[0].last_reading.value == 12000
    assert gas.place.utility is Utility.GAS
    assert not gas.dictation_enabled
    assert gas.dictation_period is None


def test_meter_with_missing_optional_values() -> None:
    payload = meters_payload()
    item = payload["meroorak"][0]
    item["funkciok"] = None
    item["diktalasiIdoszak"] = {"formazott": "?"}
    item["meroorak"][0]["utolsoMeroallas"] = None
    item["meroorak"][1]["utolsoMeroallas"] = {"meroallasErtek": None}
    meter = parse_meters(payload)[0]
    assert not meter.dictation_enabled
    assert meter.dictation_period is None
    assert all(r.last_reading is None for r in meter.registers)


@pytest.mark.parametrize("absent", [None, "", "   "])
def test_counter_without_an_id_or_a_type(absent: str | None) -> None:
    payload = meters_payload()
    first, second = payload["meroorak"][0]["meroorak"]
    first["meroora"]["szamlaloAzonosito"] = absent
    second["meroora"]["szamlaloAzonosito"] = absent
    second["meroora"]["szamlaloTipus"] = absent
    first_register, second_register = parse_meters(payload)[0].registers
    assert first_register.register_id is None
    assert first_register.key == f"E100-{first_register.register_type}"
    assert second_register.register_type is None
    assert second_register.key == "E100"
    assert first_register.last_reading.value == 12000


@pytest.mark.parametrize(
    ("sent", "read"), [(1, "1"), (0, "0"), (True, None), (1.5, None)]
)
def test_numeric_counter_id(sent: object, read: str | None) -> None:
    payload = meters_payload()
    payload["meroorak"][0]["meroorak"][0]["meroora"]["szamlaloAzonosito"] = sent
    assert parse_meters(payload)[0].registers[0].register_id == read


def test_counters_that_cannot_be_told_apart_are_left_out() -> None:
    payload = meters_payload()
    electricity = payload["meroorak"][0]
    first = electricity["meroorak"][0]
    del first["meroora"]["szamlaloAzonosito"]
    electricity["meroorak"] = [first, first, electricity["meroorak"][1]]
    assert [r.key for r in parse_meters(payload)[0].registers] == ["E100-2"]


@pytest.mark.parametrize("payload", [None, [], {}, {"meroorak": [{}]}])
def test_meters_of_wrong_shape(payload: object) -> None:
    with pytest.raises(MvmParseError):
        parse_meters(payload)


def test_invoices() -> None:
    result = parse_invoices(invoices_payload())
    assert result.total_due == 12345
    assert [i.number for i in result.invoices] == ["SZ2", "SZ1"]
    assert result.invoices[0].due_date == date(2027, 1, 20)
    assert not result.invoices[0].settled
    assert result.invoices[1].settled
    assert result.balances == {"FH1": -1200}
    assert [p.id for p in result.places] == ["FH1"]


def test_empty_invoices() -> None:
    result = parse_invoices({"aktualisSzamlaList": []})
    assert result.invoices == ()
    assert result.total_due is None


@pytest.mark.parametrize(
    "payload",
    [{}, {"aktualisSzamlaList": [{}]}, {"aktualisSzamlaList": "none"}],
)
def test_invoices_of_wrong_shape(payload: object) -> None:
    with pytest.raises(MvmParseError):
        parse_invoices(payload)


def test_active_profile() -> None:
    assert parse_active_profile({"aktivProfil": 7}) == "7"
    assert parse_active_profile({"aktivProfil": 0}) is None
    assert parse_active_profile({}) is None


def test_dictation() -> None:
    result = parse_dictation(
        {
            "diktalasAllapot": "ELOKESZITETT",
            "elokeszitettAdatok": {
                "diktalasSessionId": "S1",
                "varhatoSzamlaertek": "5 000 Ft",
                "elokeszitettErtekek": [
                    {
                        "gyariSzam": "E100",
                        "rogzitettErtek": "12100",
                        "rogzitettErtekMinosites": "HATARERTEK_FELETTI",
                        "szamlaloTipus": "VEZERELT",
                    }
                ],
            },
        }
    )
    assert result.status is DictationStatus.PREPARED
    assert result.session_id == "S1"
    assert result.values[0].quality is ReadingQuality.ABOVE_LIMIT


@pytest.mark.parametrize(
    ("raw", "value"),
    [
        (12100, "12100"),
        (12100.0, "12100"),
        (12100.4, "12100,4"),
        (1.234, "1,234"),
        (123.456, "123,456"),
        (0, "0"),
        (True, None),
        (None, None),
        ("  ", None),
        ([12100], None),
    ],
)
def test_dictation_value_as_number(raw: object, value: str | None) -> None:
    result = parse_dictation(
        {"elokeszitettErtekek": [{"gyariSzam": 100, "rogzitettErtek": raw}]},
        DictationStatus.PREPARED,
    )
    assert result.values[0].value == value
    assert result.values[0].meter_serial == "100"


def test_dictation_without_prepared_data() -> None:
    result = parse_dictation(
        {"diktalasAllapot": "BEFEJEZETT", "elokeszitettAdatok": None}
    )
    assert result.status is DictationStatus.FINISHED
    assert result.values == ()


def test_dictation_with_unknown_state() -> None:
    with pytest.raises(MvmParseError):
        parse_dictation({"diktalasAllapot": "?"})


@pytest.mark.parametrize(
    ("flag", "status", "settled"),
    [
        (None, None, None),
        (None, "?", None),
        (None, "NYITOTT", False),
        (None, "KIEGYENLITETT", True),
        (True, None, True),
        (False, None, False),
    ],
)
def test_settlement_may_be_unknown(
    flag: bool | None, status: str | None, settled: bool | None
) -> None:
    payload = invoices_payload()
    info = payload["aktualisSzamlaList"][0]["szamlaInfo"]
    info["kiegyenlitett"], info["status"] = flag, status
    assert parse_invoices(payload).invoices[0].settled is settled


def test_current_place_wins_and_partner_may_be_unknown() -> None:
    payload = invoices_payload()
    group = payload["legutobbiSzamlaList"][0]
    group["felhasznalasiHely"] = {**group["felhasznalasiHely"], "upId": None}
    assert parse_invoices(payload).places[0].partner_id == "UP1"
    payload["aktualisSzamlaList"] = []
    assert parse_invoices(payload).places[0].partner_id is None


def test_missing_current_list_is_an_error() -> None:
    payload = invoices_payload()
    del payload["aktualisSzamlaList"]
    with pytest.raises(MvmParseError):
        parse_invoices(payload)


def test_type_hints_of_the_public_models_resolve() -> None:
    for name in aiomvm.__all__:
        if dataclasses.is_dataclass(value := getattr(aiomvm, name)):
            typing.get_type_hints(value)


@pytest.mark.parametrize(
    ("flag", "status", "settled"),
    [
        (True, "NYITOTT", None),
        (False, "KIEGYENLITETT", None),
        (True, "?", True),
        (None, "NYITOTT", False),
    ],
)
def test_disagreeing_settlement_is_unknown(flag, status, settled) -> None:
    payload = invoices_payload()
    info = payload["aktualisSzamlaList"][0]["szamlaInfo"]
    info["kiegyenlitett"], info["status"] = flag, status
    assert parse_invoices(payload).invoices[0].settled is settled


def test_unknown_dictation_button_is_not_disabled() -> None:
    payload = meters_payload()
    payload["meroorak"][0]["funkciok"] = {}
    assert parse_meters(payload)[0].dictation_enabled is None


def test_invoice_with_an_empty_place_uses_the_one_of_its_group() -> None:
    payload = invoices_payload()
    entry = payload["legutobbiSzamlaList"][0]["szamlaList"][0]
    entry["felhasznalasiHely"] = None
    assert {i.place_id for i in parse_invoices(payload).invoices} == {"FH1"}


@pytest.mark.parametrize(
    ("value", "serial"),
    [("E1", "E1"), (12345, "12345"), (" E1 ", "E1"), ("", None), (None, None)],
)
def test_invoice_names_its_meter(value, serial) -> None:
    payload = invoices_payload()
    payload["aktualisSzamlaList"][0]["szamlaInfo"]["meroszam"] = value
    assert parse_invoices(payload).invoices[0].meter_serial == serial


def test_invoice_fields_are_names_only() -> None:
    payload = invoices_payload()
    info = payload["aktualisSzamlaList"][0]["szamlaInfo"]
    info["meroszam"] = "SECRET-1"
    info["123456"] = "keyed by data"
    fields = parse_invoices(payload).invoice_fields
    assert "meroszam" in fields
    assert "szamlaSorszam" in fields
    assert "123456" not in fields
    assert "SECRET-1" not in str(fields)
