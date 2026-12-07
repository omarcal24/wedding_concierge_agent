"""Airport codes for common departure cities.

This is fixed reference data, not a changing fact, so it lives in code and costs no API
calls. Several codes are comma-joined the way Google Flights accepts them. A city that is
not listed is looked up once through the flight provider and remembered.
"""

from __future__ import annotations

import re

from backend.app.domain.text import normalize_text

_AIRPORTS: dict[str, str] = {
    # Spain and Portugal
    "madrid": "MAD", "barcelona": "BCN", "valencia": "VLC", "sevilla": "SVQ", "seville": "SVQ",
    "bilbao": "BIO", "malaga": "AGP", "alicante": "ALC", "palma": "PMI",
    "palma de mallorca": "PMI", "ibiza": "IBZ", "menorca": "MAH", "las palmas": "LPA",
    "gran canaria": "LPA", "tenerife": "TFN,TFS", "lanzarote": "ACE", "fuerteventura": "FUE",
    "santiago de compostela": "SCQ", "a coruna": "LCG", "la coruna": "LCG", "vigo": "VGO",
    "zaragoza": "ZAZ", "granada": "GRX", "asturias": "OVD", "oviedo": "OVD", "santander": "SDR",
    "pamplona": "PNA", "san sebastian": "EAS", "girona": "GRO", "gerona": "GRO",
    "murcia": "RMU", "almeria": "LEI", "lisboa": "LIS",
    "lisbon": "LIS", "oporto": "OPO", "porto": "OPO", "faro": "FAO",
    # Europe
    "paris": "CDG,ORY", "londres": "LHR,LGW,STN,LTN", "london": "LHR,LGW,STN,LTN",
    "roma": "FCO,CIA", "rome": "FCO,CIA", "milan": "MXP,LIN,BGY", "berlin": "BER",
    "frankfurt": "FRA", "munich": "MUC", "amsterdam": "AMS", "bruselas": "BRU",
    "brussels": "BRU", "zurich": "ZRH", "ginebra": "GVA", "geneva": "GVA", "viena": "VIE",
    "vienna": "VIE", "dublin": "DUB", "copenhague": "CPH", "estocolmo": "ARN", "oslo": "OSL",
    "helsinki": "HEL", "praga": "PRG", "varsovia": "WAW", "atenas": "ATH", "estambul": "IST",
    "istanbul": "IST", "napoles": "NAP", "venecia": "VCE", "florencia": "FLR", "lyon": "LYS",
    "niza": "NCE", "marsella": "MRS", "manchester": "MAN",
    # North America
    "nueva york": "JFK,EWR,LGA", "new york": "JFK,EWR,LGA", "miami": "MIA", "orlando": "MCO",
    "los angeles": "LAX", "san francisco": "SFO", "chicago": "ORD,MDW", "boston": "BOS",
    "washington": "IAD,DCA,BWI", "atlanta": "ATL", "houston": "IAH,HOU", "dallas": "DFW",
    "las vegas": "LAS", "seattle": "SEA", "filadelfia": "PHL", "philadelphia": "PHL",
    "toronto": "YYZ", "montreal": "YUL", "vancouver": "YVR",
    # Mexico, Central America and the Caribbean
    "ciudad de mexico": "MEX", "mexico": "MEX", "mexico city": "MEX", "cancun": "CUN",
    "guadalajara": "GDL", "monterrey": "MTY", "panama": "PTY", "panama city": "PTY",
    "ciudad de panama": "PTY", "san jose de costa rica": "SJO", "san jose": "SJO",
    "costa rica": "SJO", "san salvador": "SAL", "guatemala": "GUA",
    "ciudad de guatemala": "GUA", "tegucigalpa": "TGU", "managua": "MGA",
    "santo domingo": "SDQ", "punta cana": "PUJ", "la habana": "HAV", "havana": "HAV",
    "san juan": "SJU", "puerto rico": "SJU",
    # South America
    "bogota": "BOG", "medellin": "MDE", "cali": "CLO", "cartagena": "CTG", "lima": "LIM",
    "quito": "UIO", "guayaquil": "GYE", "caracas": "CCS", "santiago": "SCL",
    "santiago de chile": "SCL", "buenos aires": "EZE,AEP", "montevideo": "MVD",
    "asuncion": "ASU", "la paz": "LPB", "santa cruz": "VVI", "sao paulo": "GRU,CGH,VCP",
    "rio de janeiro": "GIG,SDU", "brasilia": "BSB",
    # Africa and Asia
    "casablanca": "CMN", "marrakech": "RAK", "tanger": "TNG", "el cairo": "CAI", "cairo": "CAI",
    "tokio": "HND,NRT", "tokyo": "HND,NRT", "dubai": "DXB", "doha": "DOH", "pekin": "PEK",
    "beijing": "PEK", "shanghai": "PVG", "singapur": "SIN", "bangkok": "BKK", "delhi": "DEL",
}  # fmt: skip

_FILLER = re.compile(r"\b(?:ciudad(?:\s+de)?|city(?:\s+of)?|aeropuerto(?:\s+de)?|airport)\b")
_IATA_LIST = re.compile(r"^[A-Z]{3}(?:,[A-Z]{3})*$")


def airport_codes(place: str) -> str | None:
    """Comma-joined airport codes for a city name or a code the guest typed; None if unknown."""
    typed = place.strip()
    if _IATA_LIST.fullmatch(typed):
        return typed
    wanted = normalize_text(typed)
    stripped = " ".join(_FILLER.sub(" ", wanted).split())
    for candidate in (wanted, stripped):
        if candidate in _AIRPORTS:
            return _AIRPORTS[candidate]
    return None
