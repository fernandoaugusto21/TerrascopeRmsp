"""File format of the water bodies of the reservoirs layer (sabesp_mananciais), shared by the
generator (packaging/roads/build_water.py) and the layer (sources/mananciais.py).

The file is gzip-compressed JSON, published as an asset of the same weekly roads-* release as the
road and power files. It holds the OpenStreetMap outlines of the reservoirs of Sabesp's supply
systems and the main rivers of each system:

    format, version   "rmsp-mananciais", VERSION
    built, built_epoch, source, attribution, stats
    reservoirs        [{"system", "id", "name", "counted", "lon", "lat", "rings": [[lon, lat, ...]]}]
    rivers            [{"system", "name", "xy": [lon, lat, lon, lat, ...]}]

The coordinates are degrees * SCALE, as integers. `system` and `id` are the ids of Sabesp's API
(`sistemas`, `represas`). `counted` says whether the system's useful volume includes the reservoir.
`lon`, `lat` is a point well inside its largest part, for the name. A ring is closed: the shore of
one part of the reservoir, or an island. A river is an OpenStreetMap way,
or the stretch of it outside the reservoirs.

Stdlib only: no import of the Terrascope core or numpy, so the generator can run without them.
"""

from __future__ import annotations

import gzip
import json

FORMAT = "rmsp-mananciais"
VERSION = 1
ASSET_NAME = "rmsp-mananciais.json.gz"
SCALE = 1_000_000                      # degrees -> int (about 11 cm)
ATTRIBUTION = "© OpenStreetMap contributors (ODbL 1.0)"
GZIP_MAGIC = b"\x1f\x8b"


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


def _is_line(xy, least: int) -> bool:
    """Whether xy is a flat list of at least `least` integer points."""
    return (isinstance(xy, list) and len(xy) >= 2 * least and len(xy) % 2 == 0
            and all(isinstance(value, int) for value in xy))


def validate(document) -> None:
    """Raise ValueError when the document is not a usable file."""
    if not isinstance(document, dict):
        raise ValueError("not a JSON object")
    if document.get("format") != FORMAT:
        raise ValueError(f"not a {FORMAT} file (format {document.get('format')!r})")
    if document.get("version") != VERSION:
        raise ValueError(f"format version {document.get('version')!r}, expected {VERSION}")
    if not isinstance(document.get("built_epoch"), (int, float)):
        raise ValueError("no build time")
    reservoirs, rivers = document.get("reservoirs"), document.get("rivers")
    if not isinstance(reservoirs, list) or not reservoirs or not isinstance(rivers, list):
        raise ValueError("no reservoirs or rivers")
    for item in reservoirs:
        if not isinstance(item, dict) or not all(isinstance(item.get(k), int) for k in ("system", "id", "lon", "lat")):
            raise ValueError("a reservoir has no system, id or position")
        if not isinstance(item.get("name"), str) or not isinstance(item.get("counted"), bool):
            raise ValueError("a reservoir has no name, or does not say whether it is counted")
        rings = item.get("rings")
        if not isinstance(rings, list) or not rings or not all(_is_line(ring, 4) for ring in rings):
            raise ValueError(f"reservoir {item['name']} has no outline")
    for river in rivers:
        if not isinstance(river, dict) or not isinstance(river.get("system"), int) or not _is_line(river.get("xy"), 2):
            raise ValueError("a river has no system or fewer than 2 points")


def check(source) -> dict:
    """Open and validate a file; returns its document (the generator's check after writing)."""
    return read(source)
