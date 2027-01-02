"""The PDF of an invoice."""

import traceback

import pytest
from conftest import token_response

from aiomvm import (
    MvmAuth,
    MvmClient,
    MvmParseError,
    MvmRejectedError,
    parse_invoice_pdf,
)
from aiomvm.const import API_URL, TOKEN_URL

URL = f"{API_URL}api/v1/szamla/pdf-export"
TARIFF = 'ESZ "A1" Lakosság'


def pdf(lines: list[str], *, encoding: str = "cp1252", pages: int = 1) -> bytes:
    """Write a small PDF with the lines on every page."""

    def escaped(line: str) -> bytes:
        raw = line.encode(encoding, errors="replace")
        for char in (b"\\", b"(", b")"):
            raw = raw.replace(char, b"\\" + char)
        return raw

    stream = b"BT /F1 10 Tf 40 800 Td 14 TL " + b"".join(
        b"(" + escaped(line) + b") Tj T* " for line in lines
    )
    stream += b"ET"
    kids = " ".join("3 0 R" for _ in range(pages))
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {pages} >>".encode(),
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 5 0 R "
            b"/Resources << /Font << /F1 4 0 R >> >> >>"
        ),
        (
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica "
            b"/Encoding /WinAnsiEncoding >>"
        ),
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream),
    ]
    out = b"%PDF-1.4\n"
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\n" % (len(objects) + 1)
    return out + b"startxref\n%d\n%%%%EOF\n" % xref


INVOICE = [
    f"Árszabás: {TARIFF}",
    "Mérő gyártási",
    "E123456782026.11.01-2026.11.30",
    f"Árszabás: {TARIFF}",
]


@pytest.mark.parametrize("encoding", ["cp1252", "utf-16-be"])
def test_meter_and_tariff(encoding) -> None:
    data = pdf(INVOICE, encoding=encoding)
    found = parse_invoice_pdf(data, ["E12345678", "OTHER123", "E12345678"])
    assert (found.meter_serials, found.tariffs) == (("E12345678",), (TARIFF,))


@pytest.mark.parametrize(
    "serial",
    ["E1234", "", "12345678", "E99999999", "E.2345678"],
)
def test_only_whole_long_serials_count(serial) -> None:
    assert parse_invoice_pdf(pdf(INVOICE), [serial]).meter_serials == ()


def test_several_tariffs_and_none() -> None:
    lines = ["Árszabás: A", "  Árszabás:   B  ", "Árszabás:", "Nem Árszabás: C"]
    assert parse_invoice_pdf(pdf(lines), []).tariffs == ("A", "B")
    assert parse_invoice_pdf(pdf(["semmi"]), []).tariffs == ()


@pytest.mark.parametrize(
    "data",
    [b"", b"%PDF-1.4 SECRET", pdf(["x"], pages=51)],
    ids=["empty", "broken", "too long"],
)
def test_unreadable(data) -> None:
    with pytest.raises(MvmParseError) as error:
        parse_invoice_pdf(data, [])
    assert "SECRET" not in "".join(traceback.format_exception(error.value))


@pytest.fixture
def client(session) -> MvmClient:
    session.add("POST", TOKEN_URL, json=token_response())
    return MvmClient(session, MvmAuth(session, "refresh-0"))


async def test_download(client, session) -> None:
    data = pdf(INVOICE) + b"\n" * 200_000
    session.add("POST", URL, body=data)
    assert await client.async_get_invoice_pdf("SZ/1") == data
    sent = session.calls[-1][2]
    assert sent["json"] == {"szamlaSorszam": "SZ/1"}
    assert sent["headers"]["Accept"].startswith("application/pdf")
    assert sent["allow_redirects"] is False


@pytest.mark.parametrize(
    ("answer", "error"),
    [
        ({"body": b"<html>"}, MvmParseError),
        ({"body": b""}, MvmParseError),
        ({"body": b"%PDF-" + b"0" * 10_000_000}, MvmParseError),
        ({"status": 204}, MvmParseError),
        ({"status": 404}, MvmRejectedError),
    ],
    ids=["html", "empty", "too large", "no content", "unknown invoice"],
)
async def test_no_pdf(client, session, answer, error) -> None:
    session.add("POST", URL, **answer)
    with pytest.raises(error):
        await client.async_get_invoice_pdf("SZ1")


@pytest.mark.parametrize(
    ("line", "found"),
    [
        ("123456780", ()),
        ("12345678A", ()),
        ("12345678", ("12345678",)),
        ("12345678 1", ("12345678",)),
        ("123456782026.11.01", ("12345678",)),
        ("1234567890", ("1234567890",)),
    ],
)
def test_serial_is_not_a_part_of_a_longer_number(line, found) -> None:
    serials = ["12345678", "1234567890"]
    assert parse_invoice_pdf(pdf([line]), serials).meter_serials == found


def test_tariff_ends_before_another_column() -> None:
    lines = [f"Árszabás: {TARIFF}    Minta Utca 1", "Árszabás: " + "x" * 61]
    assert parse_invoice_pdf(pdf(lines), []).tariffs == (TARIFF,)
