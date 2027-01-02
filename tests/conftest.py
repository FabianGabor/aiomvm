"""A fake session and answers in the form of the app's API."""

import base64
import json
from collections.abc import AsyncIterator
from typing import Any

import pytest

from aiomvm.const import API_URL

SUBJECT = "11111111-2222-3333-4444-555555555555"
METERS_URL = f"{API_URL}meroora/v3/meroorak"
PROFILES_URL = f"{API_URL}api/v1/felhasznaloi-profil/list"
INVOICES_URL = f"{API_URL}api/v1/szamla/list"
DICTATION_URL = f"{API_URL}meroora/v3/diktalas"


def jwt(subject: str = SUBJECT) -> str:
    """Return an unsigned token with the account's ID."""
    payload = base64.urlsafe_b64encode(json.dumps({"sub": subject}).encode())
    return f"e30.{payload.decode().rstrip('=')}.sig"


def token_response(
    refresh: str = "refresh-1", subject: str = SUBJECT
) -> dict[str, Any]:
    """Return an answer of the token endpoint."""
    return {"access_token": jwt(subject), "refresh_token": refresh, "expires_in": 300}


def meters_payload() -> dict[str, Any]:
    """Return one electricity place with two registers and one gas place."""

    def register(serial: str, ident: str, kind: str, name: str, value: int) -> dict:
        return {
            "meroora": {
                "gyariSzam": serial,
                "diktalhato": True,
                "allapot": "AKTIV",
                "szamlaloTipusMegnevezes": name,
                "szamlaloTipus": kind,
                "szamlaloAzonosito": ident,
            },
            "utolsoMeroallas": {
                "meroallasErtek": value,
                "leolvasasDatum": "2026-12-05",
                "leolvasasOka": "Diktálás",
            },
        }

    def place(ident: str, name: str, utility: str) -> dict:
        return {
            "uzletiPartnerAzonosito": {"id": "UP1"},
            "felhasznalasiHelyAzonosito": {"id": ident},
            "nev": name,
            "cim": "4400 Példa utca 1.",
            "kozmuSzolgaltatas": utility,
        }

    return {
        "meroorak": [
            {
                "felhasznalasiHely": place("FH1", "Otthon", "ARAM"),
                "funkciok": {
                    "diktalasButtonConfig": {"visible": True, "enabled": True}
                },
                "diktalasiIdoszak": {
                    "formazott": "jan. 8-15.",
                    "kezdet": "2027-01-08",
                    "vege": "2027-01-15",
                },
                "evesLeolvasasiIdoszak": {
                    "kezdet": "2027-03-01",
                    "vege": "2027-03-31",
                },
                "meroorak": [
                    register("E100", "1", "MINDENNAPSZAKI", "Nappali", 12000),
                    register("E100", "2", "VEZERELT", "Vezérelt", 3000),
                ],
            },
            {
                "felhasznalasiHely": place("FH2", "Gáz", "GAZ"),
                "funkciok": {
                    "diktalasButtonConfig": {"visible": True, "enabled": False}
                },
                "meroorak": [register("G200", "1", "FOGYASZTOTT", "Gáz", 4500)],
            },
        ]
    }


def invoices_payload() -> dict[str, Any]:
    """Return one open and one settled invoice."""
    place = {
        "felhasznalasiHelyId": "FH1",
        "upId": "UP1",
        "nev": "Otthon",
        "teljesCim": "4400 Példa utca 1.",
        "szolgaltatasTipus": "ARAM",
    }

    def invoice(number: str, due: str, status: str, remaining: str) -> dict:
        return {
            "szamlaSorszam": number,
            "szamlaOsszeg": "12 345 Ft",
            "fizetendoOsszeg": remaining,
            "hatarido": due,
            "status": status,
            "kiegyenlitett": status == "KIEGYENLITETT",
            "elszamolasiIdoszak": "2026.12.",
        }

    return {
        "aktualisOsszegOsszesen": "12 345 Ft",
        "aktualisSzamlaList": [
            {
                "felhasznalasiHely": place,
                "szamlaInfo": invoice("SZ2", "2027.01.20.", "NYITOTT", "12 345 Ft"),
            }
        ],
        "legutobbiSzamlaList": [
            {
                "felhasznalasiHely": place,
                "folyoszamlaEgyenleg": "-1 200 Ft",
                "szamlaList": [
                    {
                        "szamlaInfo": invoice(
                            "SZ1", "2026.12.20.", "KIEGYENLITETT", "0 Ft"
                        )
                    }
                ],
            }
        ],
    }


class FakeResponse:
    """The parts of an aiohttp response that the client reads."""

    def __init__(
        self,
        status: int = 200,
        json_body: Any = None,
        text: str = "",
        headers: dict[str, str] | None = None,
        body: bytes = b"",
    ) -> None:
        self._bytes = body
        self.status = status
        self.headers = headers or {}
        self._text = text if json_body is None else json.dumps(json_body)

    @property
    def content(self) -> FakeResponse:
        return self

    async def iter_chunked(self, size: int) -> AsyncIterator[bytes]:
        for start in range(0, len(self._bytes), size):
            yield self._bytes[start : start + size]

    async def json(self, content_type: str | None = None) -> Any:
        return json.loads(self._text)

    async def __aenter__(self) -> FakeResponse:
        return self

    async def __aexit__(self, *args: object) -> None:
        return None


class FakeSession:
    """Answer by method and address; remember every request."""

    def __init__(self) -> None:
        self.answers: dict[tuple[str, str], FakeResponse | Exception] = {}
        self.calls: list[tuple[str, str, dict[str, Any]]] = []

    def add(self, method: str, url: str, **kwargs: Any) -> None:
        error = kwargs.pop("exc", None)
        if "json" in kwargs:
            kwargs["json_body"] = kwargs.pop("json")
        self.answers[method, url] = error or FakeResponse(**kwargs)

    def request(self, method: str, url: str, **kwargs: Any) -> FakeResponse:
        self.calls.append((method, url, kwargs))
        answer = self.answers[method, url]
        if isinstance(answer, Exception):
            raise answer
        return answer

    def post(self, url: str, **kwargs: Any) -> FakeResponse:
        return self.request("POST", url, **kwargs)


@pytest.fixture
def session() -> FakeSession:
    return FakeSession()
