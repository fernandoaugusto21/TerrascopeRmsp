"""Build the rail network file (osm_trilhos) from OpenStreetMap.

    python packaging/roads/build_rail.py --pbf out/sudeste-latest.osm.pbf --out out/rmsp-trilhos.json.gz

It reads the same Geofabrik extract as the road, power and water files, in the same weekly job, with
pyosmium (a generator dependency only). It keeps the route relations (subway, train, monorail, light
rail) of the lines of rail_format.LINES that start in BOX: the numbers repeat in other cities of the
South-East. Of each one it takes the tracks (the ways that are not platforms) and the stops.

The stops of one name (sameness()) within SAME_STATION_METRES are one station, with the lines of all
of them, at their middle. Names are the ones of OpenStreetMap, without a "(Linha 4)" at the end.

A line of LINES that is not found stops the build, so a weekly file never loses one silently: the
layer keeps the file it has.

Data: © OpenStreetMap contributors, ODbL 1.0. The output is a derived database under the same
licence: it is published with the attribution in the file and in the release.
"""

from __future__ import annotations

import argparse
import re
import sys
import time
import unicodedata
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT.parents[1] / "src"))

import build_roads  # noqa: E402
from terrascope_rmsp import rail_format as fmt, roads_format  # noqa: E402

TOLERANCE_METRES = roads_format.range_tolerance_metres(len(roads_format.LOD_ZOOMS) - 2)
BOX = (-47.40, -24.10, -45.60, -23.00)   # west, south, east, north: Amador Bueno to Estudantes, Jundiaí to Rio Grande
ROUTES = ("subway", "train", "monorail", "light_rail")
NAMED = (("expresso aeroporto", "E"), ("aeromóvel gru", "G"))      # the services without a number
SAME_STATION_METRES = 600.0
# Stops the route relations leave out (30/12/2026), at the position of their station node: (code, name,
# lon, lat). One that OpenStreetMap adds later falls on the same station.
MORE_STOPS = (
    ("10", "Juventus - Mooca", -46.60816, -23.55801),
    ("10", "Tamanduateí", -46.58945, -23.59261),
)
_LINE_SUFFIX = re.compile(r"\s*\(Linhas? [^)]*\)\s*$")


def line_code(tags: dict) -> str | None:
    """The code (rail_format.LINES) of a route relation, or None when it is not one of them."""
    if tags.get("type") != "route" or tags.get("route") not in ROUTES or tags.get("state") in ("proposed", "construction"):
        return None
    name = tags.get("name", "").casefold()
    for start, code in NAMED:
        if name.startswith(start):
            return code
    ref = tags.get("ref", "")
    return ref if ref in fmt.CODES and ref.isdigit() else None


def sameness(name: str) -> str:
    """What two spellings of one station share: "Palmeiras - Barra Funda" and "Palmeiras-Barra Funda"."""
    plain = unicodedata.normalize("NFKD", _LINE_SUFFIX.sub("", name))
    return "".join(char for char in plain.casefold() if char.isalnum())


def in_box(lon: float, lat: float) -> bool:
    west, south, east, north = BOX
    return west <= lon <= east and south <= lat <= north


def read_pbf(path: Path, log):
    """(tracks, stops) of a local extract: {code: {way id: points}} and [(code, name, lon, lat)]."""
    try:
        import osmium
    except ImportError as error:
        raise SystemExit("build_rail.py needs pyosmium (pip install osmium)") from error

    log(f"pbf: {path}")
    routes = []
    for item in osmium.FileProcessor(str(path), osmium.osm.RELATION).with_filter(osmium.filter.KeyFilter("route")):
        code = line_code(dict(item.tags))
        if code is not None:
            routes.append((code, [member.ref for member in item.members
                                  if member.type == "w" and not member.role.startswith("platform")],
                           [member.ref for member in item.members
                            if member.type == "n" and member.role.startswith("stop")]))
    # The nodes of the tracks are known only after the ways, which come after the nodes in the file:
    # a pass for each, instead of an index of the position of every node of the South-East.
    ways: dict[int, list[int]] = {}
    wanted = {ref for _code, tracks, _stops in routes for ref in tracks}
    if wanted:
        for item in osmium.FileProcessor(str(path), osmium.osm.WAY).with_filter(osmium.filter.IdFilter(wanted)):
            ways[item.id] = [node.ref for node in item.nodes]
    nodes: dict[int, tuple[float, float, str]] = {}
    wanted = {ref for refs in ways.values() for ref in refs} | {ref for *_route, stops in routes for ref in stops}
    if wanted:
        for item in osmium.FileProcessor(str(path), osmium.osm.NODE).with_filter(osmium.filter.IdFilter(wanted)):
            nodes[item.id] = (item.lon, item.lat, item.tags.get("name", ""))
    tracks_of: dict[str, dict[int, np.ndarray]] = {}
    stops_of = []
    for code, tracks, stops in routes:
        found = [nodes[ref] for ref in stops if ref in nodes]
        if not found or not in_box(*found[0][:2]):
            continue
        for ref in tracks:
            points = np.array([nodes[node][:2] for node in ways.get(ref, ()) if node in nodes]).reshape(-1, 2)
            if len(points) >= 2:
                tracks_of.setdefault(code, {})[ref] = points
        stops_of += [(code, name, lon, lat) for lon, lat, name in found if name]
    return tracks_of, stops_of + [stop for stop in MORE_STOPS if stop[0] in tracks_of]


def stations_of(stops) -> list[dict]:
    """The stations of the stops [(code, name, lon, lat)], sorted by name."""
    groups: list[dict] = []
    for code, name, lon, lat in sorted(stops, key=lambda stop: (fmt.CODES.index(stop[0]), stop[1:])):
        same = sameness(name)
        for group in groups:
            lon0, lat0 = group["points"][0]
            east = (lon - lon0) * 111_320 * np.cos(np.radians(lat0))
            if group["same"] == same and np.hypot(east, (lat - lat0) * 110_570) <= SAME_STATION_METRES:
                break
        else:
            group = {"same": same, "name": _LINE_SUFFIX.sub("", name), "points": [], "lines": []}
            groups.append(group)
        group["points"].append((lon, lat))
        if code not in group["lines"]:
            group["lines"].append(code)
    out = []
    for group in groups:
        lon, lat = np.mean(group["points"], axis=0).tolist()
        out.append({"name": group["name"], "lines": group["lines"],
                    "lon": round(lon * fmt.SCALE), "lat": round(lat * fmt.SCALE)})
    return sorted(out, key=lambda station: (station["name"], station["lon"]))


def build_document(tracks, stops, log) -> dict:
    """The file's document from what read_pbf found. Raises SystemExit when a line is missing."""
    missing = [code for code in fmt.CODES if not tracks.get(code) or not any(stop[0] == code for stop in stops)]
    if missing:
        raise SystemExit(f"no track or stop of the lines: {', '.join(missing)}")
    lines = []
    for code in fmt.CODES:
        paths = [build_roads.simplify_line(points, TOLERANCE_METRES) for _way, points in sorted(tracks[code].items())]
        paths = [np.rint(path * fmt.SCALE).astype(np.int64).ravel().tolist() for path in paths if len(path) >= 2]
        lines.append({"code": code, "paths": paths})
        log(f"line {code}: {len(paths)} paths, {sum(map(len, paths)) // 2} points, "
            f"{len({sameness(stop[1]) for stop in stops if stop[0] == code})} stations")
    stations = stations_of(stops)
    stats = {"lines": len(lines), "paths": sum(len(line["paths"]) for line in lines), "stations": len(stations),
             "points": sum(len(path) // 2 for line in lines for path in line["paths"])}
    return {"lines": lines, "stations": stations, "stats": stats}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--pbf", type=Path, required=True, help="the .osm.pbf extract to read")
    parser.add_argument("--out", type=Path, required=True, help="the .json.gz file to write")
    args = parser.parse_args(argv)

    def log(message: str) -> None:
        print(message, flush=True)

    started = time.perf_counter()
    tracks, stops = read_pbf(args.pbf, log)
    log(f"read {sum(map(len, tracks.values()))} tracks and {len(stops)} stops in {time.perf_counter() - started:.1f} s")
    document = build_document(tracks, stops, log)
    document.update({
        "built": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "built_epoch": int(time.time()),
        "source": f"pbf extract {args.pbf.name} (Geofabrik): OpenStreetMap",
        "attribution": fmt.ATTRIBUTION,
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
