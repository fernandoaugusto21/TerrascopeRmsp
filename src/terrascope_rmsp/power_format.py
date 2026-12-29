"""File format of the power grid layer (osm_energia), shared by the generator
(packaging/roads/build_power.py) and the layer (sources/power_grid.py).

The file is gzip-compressed JSON, published as an asset of the same weekly roads-* release as the
road file. It holds the OpenStreetMap power lines of 88 kV and up and the substations of the 39
municipalities of the Região Metropolitana de São Paulo:

    format, version   "rmsp-energia", VERSION
    built, built_epoch, source, attribution, bbox, area, stats
    lines             [{"class", "kv", "name", "operator", "xy": [lon, lat, lon, lat, ...]}]
    substations       [{"name", "operator", "kv", "kind", "lon", "lat"}]

The coordinates are degrees * SCALE, as integers. A line is one OpenStreetMap way, simplified
(Douglas-Peucker) for half a braille dot at the tab's deepest zoom: the lines are few and long, so
one geometry serves every zoom. `kv` is the highest voltage the way names (a way may carry two
circuits, "345000;88000"). A substation is a node, or a way whose centre is used.

Stdlib only: no import of the Terrascope core or numpy, so the generator can run without them.
"""

from __future__ import annotations

import gzip
import json

FORMAT = "rmsp-energia"
VERSION = 1
ASSET_NAME = "rmsp-energia.json.gz"
SCALE = 1_000_000                      # degrees -> int (about 11 cm)
ATTRIBUTION = "© OpenStreetMap contributors (ODbL 1.0)"
MIN_KV = 88.0                          # lines below this (distribution) are left out

# Voltage classes, top first: the first class is drawn over the later ones where two share a
# braille cell. (name, lowest kV, first zoom where it is drawn)
CLASSES = (
    ("ehv", 345.0, 16.0),              # 345, 440 and 500 kV: the national grid's trunk lines
    ("kv230", 230.0, 16.0),
    ("kv138", 138.0, 48.0),
    ("kv88", MIN_KV, 96.0),
)
CLASS_NAMES = tuple(name for name, _kv, _zoom in CLASSES)
# Substation kinds (the OpenStreetMap substation=* tag) kept in the file. Industrial and traction
# substations belong to a customer (a factory, the metro, the railway), not to the grid.
SUBSTATION_KINDS = ("transmission", "distribution", "transition", "converter", "compensation",
                    "switching", "")


def voltage_kv(tag: str | None) -> float | None:
    """The highest voltage of an OpenStreetMap voltage tag, in kV: "345000;88000" -> 345.0. None
    when the tag names no number."""
    best = None
    for part in str(tag or "").replace(",", ";").split(";"):
        part = part.strip()
        try:
            volts = float(part)
        except ValueError:
            continue
        if volts > 0:
            best = volts if best is None else max(best, volts)
    return round(best / 1000.0, 1) if best is not None else None


def line_class(kv: float | None) -> str | None:
    """The class of a line of this voltage, or None below MIN_KV (or without a voltage)."""
    if kv is None:
        return None
    for name, lowest, _zoom in CLASSES:
        if kv >= lowest:
            return name
    return None


def class_min_zoom(name: str) -> float:
    for class_name, _kv, zoom in CLASSES:
        if class_name == name:
            return zoom
    raise KeyError(name)


def classes_at(zoom: float) -> tuple[str, ...]:
    """Names of the classes drawn at this zoom, top first."""
    return tuple(name for name, _kv, min_zoom in CLASSES if zoom >= min_zoom)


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


GZIP_MAGIC = b"\x1f\x8b"


def read(source) -> dict:
    """The document of a file (a path or its bytes), validated: gzip JSON as written, or the JSON
    alone, as the download hands it over (terrascope_br_core.net.get undoes any body that starts with
    the gzip magic, the release asset too). Raises ValueError (or OSError for a path that cannot be
    read)."""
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
    """Raise ValueError when the document is not a usable power grid file."""
    if not isinstance(document, dict):
        raise ValueError("not a JSON object")
    if document.get("format") != FORMAT:
        raise ValueError(f"not a {FORMAT} file (format {document.get('format')!r})")
    if document.get("version") != VERSION:
        raise ValueError(f"format version {document.get('version')!r}, expected {VERSION}")
    if not isinstance(document.get("built_epoch"), (int, float)):
        raise ValueError("no build time")
    lines, substations = document.get("lines"), document.get("substations")
    if not isinstance(lines, list) or not isinstance(substations, list):
        raise ValueError("no lines or substations")
    for line in lines:
        xy = line.get("xy") if isinstance(line, dict) else None
        if (line.get("class") if isinstance(line, dict) else None) not in CLASS_NAMES:
            raise ValueError("a line has no known class")
        if not isinstance(xy, list) or len(xy) < 4 or len(xy) % 2 or not all(isinstance(v, int) for v in xy):
            raise ValueError("a line has fewer than 2 points or bad coordinates")
    for station in substations:
        if not isinstance(station, dict) or not all(isinstance(station.get(k), int) for k in ("lon", "lat")):
            raise ValueError("a substation has no position")


def check(source) -> dict:
    """Open and validate a file; returns its document (the generator's check after writing)."""
    return read(source)
