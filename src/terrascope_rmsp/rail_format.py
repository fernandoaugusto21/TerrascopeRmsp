"""File format of the rail network layer (osm_trilhos), shared by the generator
(packaging/roads/build_rail.py) and the layer (sources/trilhos.py), and the table of the lines.

The file is gzip-compressed JSON, published as an asset of the same weekly roads-* release as the
road, power and water files. It holds the OpenStreetMap tracks and stations of LINES:

    format, version   "rmsp-trilhos", VERSION
    built, built_epoch, source, attribution, stats
    lines             [{"code", "paths": [[lon, lat, lon, lat, ...], ...]}]
    stations          [{"name", "lines": [code, ...], "lon", "lat"}]

The coordinates are degrees * SCALE, as integers. A path is an OpenStreetMap way of the line; a
station is one name at one place, with every line of LINES that stops there.

Stdlib only: no import of the Terrascope core or numpy, so the generator can run without them.
"""

from __future__ import annotations

import gzip
import json

FORMAT = "rmsp-trilhos"
VERSION = 1
ASSET_NAME = "rmsp-trilhos.json.gz"
SCALE = 1_000_000                      # degrees -> int (about 11 cm)
ATTRIBUTION = "© OpenStreetMap contributors (ODbL 1.0)"
GZIP_MAGIC = b"\x1f\x8b"

# (code, name, colour, operator), in the order they are drawn: where two lines share a cell the first
# one shows. The names and operators are the ones of 30/12/2026 (OpenStreetMap still gives CPTM on the
# lines Trivia Trens runs); the colours are the lines' own, lighter where the official one is too dark
# for the map. The code is the line's number, or a letter for the two services without one.
LINES = (
    ("1", "Azul", "#3d86e0", "Metrô"),
    ("2", "Verde", "#1fa37a", "Metrô"),
    ("3", "Vermelha", "#ef3f32", "Metrô"),
    ("4", "Amarela", "#ffd500", "ViaQuatro"),
    ("5", "Lilás", "#b35cf0", "ViaMobilidade"),
    ("6", "Laranja", "#f96815", "LinhaUni"),
    ("15", "Prata", "#a9bdc0", "Metrô"),
    ("17", "Ouro", "#d9a100", "ViaMobilidade"),
    ("7", "Rubi", "#d6246e", "TIC Trens"),
    ("8", "Diamante", "#9a9a92", "ViaMobilidade"),
    ("9", "Esmeralda", "#00c4a7", "ViaMobilidade"),
    ("10", "Turquesa", "#00ced1", "CPTM"),
    ("11", "Coral", "#ff7f50", "Trivia Trens"),
    ("12", "Safira", "#6a66e8", "Trivia Trens"),
    ("13", "Jade", "#4fc46f", "Trivia Trens"),
    ("E", "Expresso Aeroporto", "#8fb8ff", "Trivia Trens"),
    ("G", "Aeromóvel GRU", "#d8d8d8", "GRU Airport"),
)
CODES = tuple(code for code, _name, _colour, _operator in LINES)


def write(target, document: dict) -> None:
    """Write the file to a path or a binary file object. `document` gets the format and version."""
    header = dict(document, format=FORMAT, version=VERSION)
    validate(header)
    data = gzip.compress(json.dumps(header, ensure_ascii=False, sort_keys=True).encode("utf-8"), mtime=0)
    if hasattr(target, "write"):
        target.write(data)
    else:
        with open(target, "wb") as handle:
            handle.write(data)


def read(source) -> dict:
    """The document of a file (a path or its bytes), validated: gzip JSON as written, or the JSON
    alone, as the download hands it over (see power_format.read). Raises ValueError (or OSError for
    a path that cannot be read)."""
    if isinstance(source, (bytes, bytearray)):
        data = bytes(source)
    else:
        with open(source, "rb") as handle:
            data = handle.read()
    try:
        text = gzip.decompress(data) if data[:2] == GZIP_MAGIC else data
        document = json.loads(text.decode("utf-8"))
    except (OSError, EOFError, UnicodeDecodeError, ValueError) as error:
        raise ValueError(f"not a JSON file, gzip or plain: {error}") from error
    validate(document)
    return document


def validate(document) -> None:
    """Raise ValueError when the document is not a usable file. A line of a code this version does
    not know is accepted (the layer leaves it out)."""
    if not isinstance(document, dict):
        raise ValueError("not a JSON object")
    if document.get("format") != FORMAT:
        raise ValueError(f"not a {FORMAT} file (format {document.get('format')!r})")
    if document.get("version") != VERSION:
        raise ValueError(f"format version {document.get('version')!r}, expected {VERSION}")
    if not isinstance(document.get("built_epoch"), (int, float)):
        raise ValueError("no build time")
    lines, stations = document.get("lines"), document.get("stations")
    if not isinstance(lines, list) or not lines or not isinstance(stations, list):
        raise ValueError("no lines or stations")
    for line in lines:
        if not isinstance(line, dict) or not isinstance(line.get("code"), str):
            raise ValueError("a line has no code")
        paths = line.get("paths")
        if not isinstance(paths, list) or not paths or not all(
                isinstance(xy, list) and len(xy) >= 4 and len(xy) % 2 == 0
                and all(isinstance(value, int) for value in xy) for xy in paths):
            raise ValueError(f"line {line['code']} has no path, or one with fewer than 2 points")
    for station in stations:
        if not isinstance(station, dict) or not all(isinstance(station.get(k), int) for k in ("lon", "lat")):
            raise ValueError("a station has no position")
        codes = station.get("lines")
        if not isinstance(station.get("name"), str) or not isinstance(codes, list) or not codes \
                or not all(isinstance(code, str) for code in codes):
            raise ValueError("a station has no name or no line")


def check(source) -> dict:
    """Open and validate a file; returns its document (the generator's check after writing)."""
    return read(source)
