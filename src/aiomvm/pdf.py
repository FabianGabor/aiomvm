"""Reading the PDF of an invoice, which names what the API leaves out."""

import re
from io import BytesIO
from typing import TYPE_CHECKING

from pypdf import PdfReader

from .errors import MvmParseError
from .models import BillingData

if TYPE_CHECKING:
    from collections.abc import Iterable

# Invoices have a few pages; more is not one.
_MAX_PAGES = 50
# A shorter serial number could be a part of any other number.
_MIN_SERIAL_LENGTH = 6
# A wide gap starts another column, which is not the name any more.
_TARIFF = re.compile(
    r"^[ \t]*Árszabás:[ \t]*(\S.*?)(?:[ \t]{2,}|\t|[ \t]*$)", re.MULTILINE
)
_MAX_TARIFF_LENGTH = 60
# The table's text may run on with the billed period after the serial number.
_AFTER_SERIAL = r"(?=\d{4}\.\d\d\.\d\d|(?![0-9A-Za-z]))"
# Two bytes of a character that were read as two characters.
_PAIR = re.compile(r"([\x00\x01])(.)", re.DOTALL)


def parse_invoice_pdf(data: bytes, meter_serials: Iterable[str]) -> BillingData:
    """
    Return which of the given meters an invoice bills, and its tariffs.

    This is slow and blocks, so call it outside of the event loop. The text of
    the invoice holds personal data and is not kept.
    """
    text = _text(data)
    return BillingData(
        meter_serials=tuple(
            serial for serial in dict.fromkeys(meter_serials) if _names(text, serial)
        ),
        tariffs=tuple(
            dict.fromkeys(
                name
                for name in _TARIFF.findall(text)
                if len(name) <= _MAX_TARIFF_LENGTH
            )
        ),
    )


def _text(data: bytes) -> str:
    try:
        pages = PdfReader(BytesIO(data)).pages
        if len(pages) <= _MAX_PAGES:
            return _decode("\n".join(page.extract_text() for page in pages))
    except Exception:  # noqa: BLE001, S110 - pypdf raises many kinds on a bad file
        pass
    # Raised outside the handler: the caught error may quote the invoice.
    msg = "The invoice PDF cannot be read"
    raise MvmParseError(msg)


def _decode(text: str) -> str:
    """Join the bytes of fonts that pypdf reads byte by byte, as in MVM's files."""
    if "\x00" not in text:
        return text
    return _PAIR.sub(lambda pair: chr(ord(pair[1]) * 256 + ord(pair[2])), text)


def _names(text: str, serial: str) -> bool:
    return len(serial) >= _MIN_SERIAL_LENGTH and bool(
        re.search(rf"(?<![0-9A-Za-z]){re.escape(serial)}{_AFTER_SERIAL}", text)
    )
