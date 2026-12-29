"""Build the power grid file of the GRANDE SP tab (osm_energia) from OpenStreetMap.

    python packaging/roads/build_power.py --pbf out/sudeste-latest.osm.pbf --out out/rmsp-energia.json.gz

It reads the same Geofabrik extract as the road file (build_roads.py, in the same weekly job), with
pyosmium (a generator dependency only), and keeps:

- the power lines (power=line) of 88 kV and up with a node inside one of the 39 municipalities of
  the RMSP; a line without a voltage tag is left out (it cannot be classed), and so are the
  distribution lines (power=minor_line, below 88 kV);
- the substations (power=substation, a node or a closed way) inside the 39 municipalities, of the
  kinds in power_format.SUBSTATION_KINDS: the industrial and traction ones belong to a customer.

The area is the one of the road file: the IBGE municipal mesh of the state, rasterised on a grid of
build_roads.AREA_CELL_DEGREES (about 55 m). Each line is simplified for half a braille dot at the
tab's deepest zoom (roads_format.range_tolerance_metres of the last range).

Data: © OpenStreetMap contributors, ODbL 1.0. The output is a derived database under the same
licence: it is published with the attribution in the file and in the release.
"""

from __future__ import annotations

import argparse
import sys
import time
from collections import Counter
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT.parents[1] / "src"))

import build_roads  # noqa: E402
from terrascope_rmsp import power_format as fmt, roads_format  # noqa: E402

TOLERANCE_METRES = roads_format.range_tolerance_metres(len(roads_format.LOD_ZOOMS) - 2)


def _text(value) -> str:
    return " ".join(str(value or "").split())


def line_record(tags: dict, points: np.ndarray) -> dict | None:
    """The file's record of one power line way, simplified; None for a line the file leaves out."""
    kv = fmt.voltage_kv(tags.get("voltage"))
    class_name = fmt.line_class(kv)
    if class_name is None or len(points) < 2:
        return None
    line = build_roads.simplify_line(points, TOLERANCE_METRES)
    if len(line) < 2:
        return None
    xy = np.rint(line * fmt.SCALE).astype(np.int64).ravel().tolist()
    return {"class": class_name, "kv": kv, "name": _text(tags.get("name")),
            "operator": _text(tags.get("operator")), "xy": xy}


def substation_record(tags: dict, lon: float, lat: float) -> dict | None:
    """The file's record of one substation, or None for a kind the file leaves out."""
    kind = _text(tags.get("substation")).lower()
    if kind not in fmt.SUBSTATION_KINDS:
        return None
    return {"name": _text(tags.get("name")), "operator": _text(tags.get("operator")),
            "kv": fmt.voltage_kv(tags.get("voltage")), "kind": kind,
            "lon": int(round(lon * fmt.SCALE)), "lat": int(round(lat * fmt.SCALE))}


def read_pbf(path: Path, bbox, log):
    """(lines, substations) of a local extract: {way id: (tags, lon/lat array)} for the power lines
    with a node in the box, and {id: (tags, lon, lat)} for the substations in it."""
    try:
        import osmium
    except ImportError as error:
        raise SystemExit("build_power.py needs pyosmium (pip install osmium)") from error

    west, south, east, north = bbox
    lines: dict[int, tuple[dict, np.ndarray]] = {}
    substations: dict[str, tuple[dict, float, float]] = {}

    def in_box(lon, lat) -> bool:
        return west <= lon <= east and south <= lat <= north

    class Handler(osmium.SimpleHandler):
        def node(self, node):
            if node.tags.get("power") == "substation" and node.location.valid():
                lon, lat = node.location.lon, node.location.lat
                if in_box(lon, lat):
                    substations[f"n{node.id}"] = (dict(node.tags), lon, lat)

        def way(self, way):
            power = way.tags.get("power", "")
            if power not in ("line", "substation"):
                return
            points = [(node.location.lon, node.location.lat) for node in way.nodes if node.location.valid()]
            if len(points) < 2:
                return
            array = np.array(points, dtype=np.float64)
            if power == "line":
                if any(in_box(lon, lat) for lon, lat in points):
                    lines[way.id] = (dict(way.tags), array)
                return
            lon, lat = (float(value) for value in array[:-1].mean(axis=0)) if len(array) > 2 else array[0]
            if in_box(lon, lat):
                substations[f"w{way.id}"] = (dict(way.tags), lon, lat)

    log(f"pbf: {path}")
    Handler().apply_file(str(path), locations=True)
    return lines, substations


def inside_mask(mask: np.ndarray, bbox, cell: float, lon: float, lat: float) -> bool:
    west, _south, _east, north = bbox
    row, col = int(np.floor((north - lat) / cell)), int(np.floor((lon - west) / cell))
    return 0 <= row < mask.shape[0] and 0 <= col < mask.shape[1] and bool(mask[row, col])


def build_document(lines, substations, mask, bbox, cell, log) -> dict:
    """The file's document from what read_pbf found, kept to the area of `mask`."""
    ways = {way_id: ("line", points) for way_id, (_tags, points) in lines.items()}
    kept_ids = build_roads.clip_ways(ways, mask, bbox, cell)
    records, skipped = [], Counter()
    for way_id in sorted(kept_ids):
        tags, points = lines[way_id]
        record = line_record(tags, points)
        if record is None:
            skipped["no voltage" if fmt.voltage_kv(tags.get("voltage")) is None else "below 88 kV"] += 1
            continue
        records.append(record)
    stations = []
    for station_id in sorted(substations):
        tags, lon, lat = substations[station_id]
        if not inside_mask(mask, bbox, cell, lon, lat):
            continue
        record = substation_record(tags, lon, lat)
        if record is None:
            skipped[f"substation {_text(tags.get('substation')).lower()}"] += 1
            continue
        stations.append(record)
    by_class = Counter(record["class"] for record in records)
    stats = {"lines": dict(sorted(by_class.items())), "points": sum(len(r["xy"]) // 2 for r in records),
             "substations": len(stations), "named_substations": sum(1 for s in stations if s["name"]),
             "skipped": dict(sorted(skipped.items()))}
    log(f"area: kept {len(records)} of {len(lines)} lines in the box, {len(stations)} of "
        f"{len(substations)} substations; skipped {dict(skipped)}")
    return {"lines": records, "substations": stations, "stats": stats}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--pbf", type=Path, required=True, help="the .osm.pbf extract to read")
    parser.add_argument("--out", type=Path, required=True, help="the .json.gz file to write")
    parser.add_argument("--municipalities", type=Path,
                        help="the IBGE municipal mesh of SP (GeoJSON) instead of downloading it")
    args = parser.parse_args(argv)

    def log(message: str) -> None:
        print(message, flush=True)

    started = time.perf_counter()
    rings = build_roads.municipality_rings(build_roads.load_mesh(args.municipalities, log), build_roads.RMSP_CODES)
    bbox = build_roads.rings_box(rings, build_roads.AREA_MARGIN_DEGREES)
    cell = build_roads.AREA_CELL_DEGREES
    mask = build_roads.area_mask(rings, bbox, cell)
    lines, substations = read_pbf(args.pbf, bbox, log)
    read_seconds = time.perf_counter() - started
    log(f"read {len(lines)} power lines and {len(substations)} substations in {read_seconds:.1f} s")
    document = build_document(lines, substations, mask, bbox, cell, log)
    document.update({
        "built": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "built_epoch": int(time.time()),
        "source": f"pbf extract {args.pbf.name} (Geofabrik): OpenStreetMap",
        "attribution": fmt.ATTRIBUTION,
        "bbox": list(bbox),
        "area": f"{len(build_roads.RMSP_CODES)} municipalities of the Região Metropolitana de São Paulo (IBGE)",
        "tolerance_m": round(TOLERANCE_METRES, 1),
    })
    args.out.parent.mkdir(parents=True, exist_ok=True)
    fmt.write(args.out, document)
    fmt.check(args.out)
    log(f"wrote {args.out} ({args.out.stat().st_size / 2**10:.0f} KiB) in {time.perf_counter() - started:.1f} s: "
        f"{document['stats']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
