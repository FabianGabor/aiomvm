"""
Pure parsers of the API responses.

The field names are those of the Android app's own data classes.
"""

import re
from collections import Counter
from typing import Any

from .errors import MvmParseError
from .models import (
    BillingData,
    DictationResult,
    DictationStatus,
    Invoice,
    Invoices,
    Meter,
    MeterReading,
    Period,
    Place,
    PreparedValue,
    ReadingQuality,
    Register,
    Utility,
)
from .values import (
    read_amount,
    read_bool,
    read_date,
    read_id,
    read_int,
    read_list,
    read_object,
    read_text,
    require_text,
)

_UTILITIES = {"ARAM": Utility.ELECTRICITY, "GAZ": Utility.GAS}
_QUALITIES = {
    "OK": ReadingQuality.OK,
    "KEVESEBB_MINT_LEGUTOBBI": ReadingQuality.BELOW_LAST,
    "HATARERTEK_FELETTI": ReadingQuality.ABOVE_LIMIT,
}
_STATUSES = {
    "ELOKESZITETT": DictationStatus.PREPARED,
    "BEFEJEZETT": DictationStatus.FINISHED,
}
_SETTLED = {
    "KIEGYENLITETT": True,
    "NYITOTT": False,
    "FOLYAMATBAN": False,
    "RESZBEN_KIEGYENLITETT": False,
}


_FIELD_NAME = re.compile(r"[A-Za-z_]{1,40}(\.[A-Za-z_]{1,40})?")


def parse_active_profile(data: object) -> str | None:
    """Return the ID of the selected user profile."""
    profile = read_int(read_object(data, "profiles").get("aktivProfil"))
    return str(profile) if profile else None


def parse_meters(data: object) -> tuple[Meter, ...]:
    """Parse the response of ``meroora/v3/meroorak``."""
    items = read_object(data, "meters").get("meroorak")
    if items is None:
        msg = "The list of meters is missing"
        raise MvmParseError(msg)
    return tuple(_parse_meter(item) for item in read_list(items, "meters"))


def _parse_meter(item: dict[str, Any]) -> Meter:
    place = read_object(item.get("felhasznalasiHely"), "consumption place")
    functions = item.get("funkciok") or {}
    button = read_object(functions, "functions").get("diktalasButtonConfig") or {}
    return Meter(
        place=Place(
            id=read_id(place.get("felhasznalasiHelyAzonosito"), "place ID"),
            partner_id=read_id(place.get("uzletiPartnerAzonosito"), "partner ID"),
            name=read_text(place.get("nev")),
            address=read_text(place.get("cim")),
            utility=_UTILITIES.get(str(place.get("kozmuSzolgaltatas"))),
        ),
        registers=_distinct(
            [
                _parse_register(register)
                for register in read_list(item.get("meroorak"), "registers")
            ]
        ),
        dictation_period=_parse_period(item.get("diktalasiIdoszak")),
        annual_reading_period=_parse_period(item.get("evesLeolvasasiIdoszak")),
        dictation_enabled=read_bool(
            read_object(button, "dictation button").get("enabled")
        ),
    )


def _distinct(registers: list[Register]) -> tuple[Register, ...]:
    """Leave out the counters that cannot be told apart from each other."""
    keys = Counter(register.key for register in registers)
    return tuple(register for register in registers if keys[register.key] == 1)


def _number_or_text(value: object) -> str | None:
    """Return an identifier that may arrive as a number, as the app accepts it."""
    return str(value) if type(value) is int else read_text(value)


def _echoed_value(value: object) -> str | None:
    """Return a dictated value as text; the app also accepts a JSON number."""
    if type(value) is int:
        return str(value)
    if type(value) is not float:
        return read_text(value)
    if value.is_integer():
        return str(int(value))
    # A decimal comma: "1.234" would read as a thousands separator.
    return str(value).replace(".", ",")


def _parse_register(item: dict[str, Any]) -> Register:
    meter = read_object(item.get("meroora"), "meter")
    return Register(
        meter_serial=require_text(meter.get("gyariSzam"), "serial number"),
        # Optional in the app too.
        register_id=_number_or_text(meter.get("szamlaloAzonosito")),
        register_type=read_text(meter.get("szamlaloTipus")),
        register_name=read_text(meter.get("szamlaloTipusMegnevezes")),
        dictatable=read_bool(meter.get("diktalhato")) is True,
        last_reading=_parse_reading(item.get("utolsoMeroallas")),
    )


def _parse_reading(value: object) -> MeterReading | None:
    if not isinstance(value, dict):
        return None
    number = read_int(value.get("meroallasErtek"))
    if number is None:
        return None
    return MeterReading(
        value=number,
        read_on=read_date(value.get("leolvasasDatum")),
        reason=read_text(value.get("leolvasasOka")),
    )


def _parse_period(value: object) -> Period | None:
    if not isinstance(value, dict):
        return None
    period = Period(read_date(value.get("kezdet")), read_date(value.get("vege")))
    return period if period.start or period.end else None


def parse_invoices(data: object) -> Invoices:
    """Parse the response of ``api/v1/szamla/list``."""
    response = read_object(data, "invoices")
    current = response.get("aktualisSzamlaList")
    latest = response.get("legutobbiSzamlaList")
    # Without the current list the debts would look smaller than they may be.
    if current is None:
        msg = "The list of current invoices is missing"
        raise MvmParseError(msg)

    invoices: dict[str, Invoice] = {}
    places: dict[str, Place] = {}
    balances: dict[str, int] = {}
    fields: set[str] = set()

    def add(entries: list[dict[str, Any]]) -> None:
        for entry in entries:
            place = _parse_legacy_place(entry.get("felhasznalasiHely"))
            places.setdefault(place.id, place)
            invoice = _parse_invoice(entry.get("szamlaInfo"), place.id)
            fields.update(filter(_FIELD_NAME.fullmatch, entry["szamlaInfo"]))
            invoices.setdefault(invoice.number, invoice)

    # The current list comes first: its places and invoices are the fresher ones.
    add(read_list(current, "current invoices"))
    for group in read_list(latest, "latest invoices"):
        place = _parse_legacy_place(group.get("felhasznalasiHely"))
        places.setdefault(place.id, place)
        balance = read_amount(group.get("folyoszamlaEgyenleg"))
        if balance is not None:
            balances[place.id] = balance
        # An invoice of a group may leave out the place that the group names.
        add(
            [
                {
                    **info,
                    "felhasznalasiHely": info.get("felhasznalasiHely")
                    or group.get("felhasznalasiHely"),
                }
                for info in read_list(group.get("szamlaList"), "invoices of a place")
            ]
        )

    return Invoices(
        total_due=read_amount(response.get("aktualisOsszegOsszesen")),
        invoices=tuple(invoices.values()),
        places=tuple(places.values()),
        balances=balances,
        invoice_fields=tuple(sorted(fields)),
    )


def _parse_legacy_place(value: object) -> Place:
    place = read_object(value, "consumption place of an invoice")
    return Place(
        id=require_text(place.get("felhasznalasiHelyId"), "place ID"),
        partner_id=read_text(place.get("upId")),
        name=read_text(place.get("nev")),
        address=read_text(place.get("teljesCim")) or read_text(place.get("cim")),
        utility=_UTILITIES.get(str(place.get("szolgaltatasTipus"))),
    )


def _parse_invoice(value: object, place_id: str) -> Invoice:
    info = read_object(value, "invoice")
    status = read_text(info.get("status"))
    return Invoice(
        number=require_text(info.get("szamlaSorszam"), "invoice number"),
        place_id=place_id,
        amount=read_amount(info.get("szamlaOsszeg")),
        amount_due=read_amount(info.get("fizetendoOsszeg")),
        due_date=read_date(info.get("hatarido")),
        settled=_parse_settled(
            flag=read_bool(info.get("kiegyenlitett")), status=status
        ),
        status=status,
        billing_period=read_text(info.get("elszamolasiIdoszak")),
        explanation_available=read_bool(info.get("szamlamagyarazoAvailable")),
        meter_serial=_number_or_text(info.get("meroszam")),
    )


def parse_billing_data(data: object) -> BillingData:
    """Parse the response of ``api/v1/aram-szamlamagyarazo/.../szamlazasi-adatok``."""
    response = read_object(data, "billing data")
    return BillingData(
        meter_serials=_texts(response.get("diktalasAdatok"), "meroGyariszamList"),
        tariffs=_texts(response.get("partnerAdatok"), "tarifaList"),
        fields=_field_names(response),
    )


def _field_names(response: dict[str, Any]) -> tuple[str, ...]:
    """Return the names of the fields, two levels deep, never a value."""
    names: list[str] = []
    for name, value in response.items():
        names.append(name)
        if isinstance(value, dict):
            names.extend(f"{name}.{inner}" for inner in value)
    # Only names that look like field names: a map could be keyed by data.
    return tuple(sorted(n for n in names if _FIELD_NAME.fullmatch(n)))


def _texts(part: object, name: str) -> tuple[str, ...]:
    """Return the different texts of a list; nothing if the list is missing."""
    values = part.get(name) if isinstance(part, dict) else None
    if not isinstance(values, list):
        return ()
    return tuple(
        dict.fromkeys(text for value in values if (text := _number_or_text(value)))
    )


def _parse_settled(*, flag: bool | None, status: str | None) -> bool | None:
    known = _SETTLED.get(status) if status else None
    # The two fields disagree: the payment state is unknown.
    if flag is not None and known is not None and flag != known:
        return None
    return flag if flag is not None else known


def parse_dictation(
    data: object, status: DictationStatus | None = None
) -> DictationResult:
    """
    Parse the response of a dictation step.

    The validation step has no status of its own, so the caller passes it.
    """
    response = read_object(data, "dictation")
    if status is None:
        status = _STATUSES.get(str(response.get("diktalasAllapot")))
        if status is None:
            msg = "Unknown state of the dictation"
            raise MvmParseError(msg)
    prepared = response.get("elokeszitettAdatok", response)
    prepared = prepared if isinstance(prepared, dict) else {}
    return DictationResult(
        status=status,
        session_id=read_text(prepared.get("diktalasSessionId")),
        expected_invoice=read_text(prepared.get("varhatoSzamlaertek")),
        values=tuple(
            PreparedValue(
                meter_serial=_number_or_text(value.get("gyariSzam")),
                register_type=read_text(value.get("szamlaloTipus")),
                value=_echoed_value(value.get("rogzitettErtek")),
                quality=_QUALITIES.get(str(value.get("rogzitettErtekMinosites"))),
            )
            for value in read_list(
                prepared.get("elokeszitettErtekek"), "prepared values"
            )
        ),
    )
