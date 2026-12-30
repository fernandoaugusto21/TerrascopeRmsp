"""Build the water bodies file of the reservoirs layer (sabesp_mananciais) from OpenStreetMap.

    python packaging/roads/build_water.py --pbf out/sudeste-latest.osm.pbf --out out/rmsp-mananciais.json.gz

It reads the same Geofabrik extract as the road and power files, in the same weekly job, with
pyosmium (a generator dependency only), and keeps:

- the reservoirs of Sabesp's supply systems (RESERVOIRS): each part of a `natural=water` area that
  holds one of the reservoir's points. Points, not names: four of them have no name in
  OpenStreetMap, and the Billings area also holds the Rio Grande reservoir, as a part of its own
  behind the Anchieta dam;
- the main rivers of each system (RIVERS): the `waterway` ways of those names with a node in the
  river's box, because the names repeat in other basins. Their course inside a reservoir is left out.

A reservoir that is not found stops the build, so a weekly file never loses one silently: the layer
keeps the file it has. A river that is not found is only reported.

Isolina (Cotia) is left out: OpenStreetMap has no water body at its station but small ponds. So is
the Santa Inês stream (Cantareira): the one of that name in the extract is another, near Mauá.

Data: © OpenStreetMap contributors, ODbL 1.0. The output is a derived database under the same
licence: it is published with the attribution in the file and in the release.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT.parents[1] / "src"))

import build_roads  # noqa: E402
from terrascope_rmsp import roads_format, water_format as fmt  # noqa: E402

TOLERANCE_METRES = roads_format.range_tolerance_metres(len(roads_format.LOD_ZOOMS) - 2)
MIN_ISLAND_KM2 = 0.02                  # a smaller island is a dot or two at the deepest zoom

# (system id, reservoir id, name, whether the system's volume counts it, points inside its parts),
# with the ids and names of Sabesp's API. The first point is where the name goes. "Counted" was read
# off the volumes of 30/12/2026: the system's hm³ is the sum of the counted reservoirs'.
RESERVOIRS = (
    (64, 1, "Jaguari/Jacareí", True, ((-46.4078, -22.9851), (-46.4234, -22.9284))),
    (64, 3, "Cachoeira", True, ((-46.2641, -23.0155),)),
    (64, 4, "Atibainha", True, ((-46.3777, -23.1829),)),
    (64, 5, "Paiva Castro", True, ((-46.6608, -23.3345), (-46.6448, -23.3553), (-46.6350, -23.3309))),
    (64, 6, "Águas Claras", True, ((-46.6590, -23.3991),)),
    (64, 35, "Jaguari (PBS)", False, ((-46.0792, -23.2132),)),
    (65, 10, "Paraitinga", True, ((-45.8870, -23.5178),)),
    (65, 11, "Ponte Nova", True, ((-45.9357, -23.5796), (-45.8583, -23.5568))),
    (65, 12, "Biritiba", True, ((-46.0899, -23.6395),)),
    (65, 13, "Jundiaí", True, ((-46.1825, -23.6268),)),
    (65, 14, "Taiaçupeba", True, ((-46.2781, -23.5828),)),
    (66, 15, "Guarapiranga", True, ((-46.7283, -23.7185),)),
    (66, 16, "Capivari", False, ((-46.7289, -23.9219),)),
    (66, 17, "Billings", False, ((-46.6330, -23.7701), (-46.4724, -23.7977))),   # and the Rio Pequeno arm
    (67, 18, "Pedro Beicht", True, ((-46.9609, -23.7188),)),
    (67, 19, "Cachoeira da Graça", False, ((-46.9658, -23.6547),)),
    (68, 20, "Rio Grande", True, ((-46.4901, -23.7576), (-46.4165, -23.7420))),
    (69, 21, "Ribeirão do Campo", True, ((-45.8305, -23.6425),)),
    (72, 33, "Cachoeira do França", True, ((-47.2055, -23.9223),)),
)

_CANTAREIRA = (-46.60, -23.40, -45.90, -22.70)
_ALTO_TIETE = (-46.38, -23.75, -45.73, -23.50)
# (system id, (west, south, east, north), names)
RIVERS = (
    (64, _CANTAREIRA, ("Rio Jaguari", "Rio Jacareí", "Rio da Cachoeira", "Rio Atibainha", "Rio Atibaia")),
    (64, (-46.80, -23.45, -46.50, -23.26), ("Rio Juqueri",)),
    (65, _ALTO_TIETE, ("Rio Tietê", "Rio Paraitinga", "Rio Biritiba-Mirim", "Rio Taiaçupeba", "Rio Taiaçupeba-Açu",
                       "Rio Taiaçupeba-Mirim", "Taiaçupeba-Açu", "Taiaçupeba-Mirim", "Rio Jundiaí")),
    (66, (-46.86, -24.01, -46.66, -23.52), ("Rio Pinheiros", "Rio Guarapiranga", "Rio Embu Mirim",
                                            "Rio Embu-Guaçu")),
    (66, (-46.80, -24.01, -46.62, -23.86), ("Rio Capivari",)),
    (67, (-47.05, -23.80, -46.84, -23.50), ("Rio Cotia", "Rio Capivari")),
    (68, (-46.55, -23.80, -46.28, -23.65), ("Rio Grande", "Rio Grande (Jurubatuba-Açú)")),
    (69, (-45.95, -23.72, -45.78, -23.60), ("Rio Claro",)),
    (72, (-47.36, -24.03, -46.88, -23.78), ("Rio Juquiá", "Rio Juquiá-Guaçu", "Rio São Lourenço")),
)
WATERWAYS = ("river", "stream", "canal")


def contains(ring: np.ndarray, lon: float, lat: float) -> bool:
    """Whether the closed ring holds the point (even-odd rule)."""
    x0, y0, x1, y1 = ring[:-1, 0], ring[:-1, 1], ring[1:, 0], ring[1:, 1]
    crossing = (y0 > lat) != (y1 > lat)
    if not crossing.any():
        return False
    x0, y0, x1, y1 = x0[crossing], y0[crossing], x1[crossing], y1[crossing]
    return bool(np.count_nonzero(lon < (x1 - x0) * (lat - y0) / (y1 - y0) + x0) % 2)


def area_km2(ring: np.ndarray) -> float:
    """The area of a closed ring, on a plane at its latitude."""
    x = (ring[:, 0] - ring[0, 0]) * 111.32 * np.cos(np.radians(ring[0, 1]))
    y = (ring[:, 1] - ring[0, 1]) * 110.57
    return abs(float(np.sum(x[:-1] * y[1:] - x[1:] * y[:-1]))) / 2


def wanted_points() -> dict[tuple[float, float], int]:
    """{point: index in RESERVOIRS} of every point."""
    return {point: index for index, row in enumerate(RESERVOIRS) for point in row[4]}


def rivers_of(name: str, points: np.ndarray) -> list[int]:
    """The systems of a waterway of this name, by its nodes in the boxes of RIVERS."""
    systems = []
    for system, (west, south, east, north), names in RIVERS:
        if name in names and system not in systems and bool(np.any(
                (points[:, 0] >= west) & (points[:, 0] <= east) & (points[:, 1] >= south) & (points[:, 1] <= north))):
            systems.append(system)
    return systems


def _points(nodes) -> np.ndarray:
    return np.array([(node.lon, node.lat) for node in nodes if node.location.valid()], dtype=np.float64).reshape(-1, 2)


def read_pbf(path: Path, log):
    """(parts, rivers) of a local extract: {point: [shore, island, ...]} for the water areas' parts
    that hold a wanted point, and [(way id, system, name, points)] for the rivers."""
    try:
        import osmium
    except ImportError as error:
        raise SystemExit("build_water.py needs pyosmium (pip install osmium)") from error

    log(f"pbf: {path}")
    wanted = wanted_points()
    names = {name for _system, _box, some in RIVERS for name in some}
    parts: dict[tuple[float, float], list[np.ndarray]] = {}
    rivers = []
    objects = (osmium.FileProcessor(str(path))   # the nodes too: the areas and ways take their positions
               .with_areas(osmium.filter.TagFilter(("natural", "water")))
               .with_filter(osmium.filter.KeyFilter("natural", "waterway")))
    for item in objects:
        if item.is_way():
            name = item.tags.get("name", "")
            if name in names and item.tags.get("waterway") in WATERWAYS:
                points = _points(item.nodes)
                if len(points) >= 2:
                    rivers += [(item.id, system, name, points) for system in rivers_of(name, points)]
            continue
        if not item.is_area() or item.tags.get("natural") != "water":
            continue
        for outer in item.outer_rings():
            shore = _points(outer)
            if len(shore) < 4:
                continue
            (west, south), (east, north) = shore.min(axis=0), shore.max(axis=0)
            held = [point for point in wanted if west <= point[0] <= east and south <= point[1] <= north
                    and contains(shore, *point)]
            for point in held:
                # Two areas may hold the point (a way and a relation of the same lake): the larger one.
                if point not in parts or area_km2(shore) > area_km2(parts[point][0]):
                    parts[point] = [shore] + [_points(inner) for inner in item.inner_rings(outer)]
    return parts, rivers


def flat(points: np.ndarray) -> list[int]:
    return np.rint(points * fmt.SCALE).astype(np.int64).ravel().tolist()


def outside_water(points: np.ndarray, shores: list[np.ndarray]) -> list[np.ndarray]:
    """The stretches of a river outside the shores, each with the node where it meets the water."""
    wet = np.zeros(len(points), dtype=bool)
    for shore in shores:
        (west, south), (east, north) = shore.min(axis=0), shore.max(axis=0)
        near = ((points[:, 0] >= west) & (points[:, 0] <= east) & (points[:, 1] >= south) & (points[:, 1] <= north))
        for index in np.flatnonzero(near & ~wet).tolist():
            wet[index] = contains(shore, *points[index].tolist())
    dry_segments = np.flatnonzero(~(wet[:-1] & wet[1:]))
    if not len(dry_segments):
        return []
    runs = np.split(dry_segments, np.flatnonzero(np.diff(dry_segments) > 1) + 1)
    return [points[run[0]:run[-1] + 2] for run in runs]


def simplify_ring(ring: np.ndarray) -> np.ndarray | None:
    """A closed ring simplified as two lines between its first point and the one farthest from it
    (the simplifier keeps the ends of a line, and those of a closed one are the same point)."""
    far = int(np.argmax(np.sum((ring - ring[0]) ** 2, axis=1)))
    if far == 0:
        return None
    out = np.concatenate((build_roads.simplify_line(ring[:far + 1], TOLERANCE_METRES),
                          build_roads.simplify_line(ring[far:], TOLERANCE_METRES)[1:]))
    return out if len(out) >= 4 else None


def build_document(parts, rivers, log) -> dict:
    """The file's document from what read_pbf found. Raises SystemExit when a reservoir is missing."""
    missing = [f"{RESERVOIRS[index][2]} {point}" for point, index in wanted_points().items() if point not in parts]
    if missing:
        raise SystemExit(f"no water area at: {', '.join(missing)}")
    reservoirs = []
    for system, number, name, counted, points in RESERVOIRS:
        rings, seen, area = [], set(), 0.0
        for point in points:
            shore, *islands = parts[point]
            if shore.tobytes() in seen:        # two points in the same part
                continue
            seen.add(shore.tobytes())
            area += area_km2(shore)
            rings += [shore] + [island for island in islands if len(island) >= 4 and area_km2(island) >= MIN_ISLAND_KM2]
        simple = [ring for ring in map(simplify_ring, rings) if ring is not None]
        if not simple:
            raise SystemExit(f"{name}: no outline left after the simplification")
        reservoirs.append({"system": system, "id": number, "name": name, "counted": counted,
                           "lon": round(points[0][0] * fmt.SCALE), "lat": round(points[0][1] * fmt.SCALE),
                           "rings": [flat(ring) for ring in simple]})
        log(f"reservoir {name}: {area:.2f} km2, {len(simple)} rings, {sum(map(len, simple))} points")
    records = []
    shores = [rings[0] for rings in parts.values()]
    for _way_id, system, name, points in sorted(rivers, key=lambda river: river[:2]):
        for stretch in outside_water(points, shores):
            line = build_roads.simplify_line(stretch, TOLERANCE_METRES)
            if len(line) >= 2:
                records.append({"system": system, "name": name, "xy": flat(line)})
    found = {(system, name) for _way_id, system, name, _points in rivers}
    for system, _box, names in RIVERS:
        for name in names:
            if (system, name) not in found:
                log(f"river not found: {name} (system {system})")
    stats = {"reservoirs": len(reservoirs), "rings": sum(len(item["rings"]) for item in reservoirs),
             "rivers": len(records), "points": sum(len(ring) // 2 for item in reservoirs for ring in item["rings"])
             + sum(len(record["xy"]) // 2 for record in records)}
    return {"reservoirs": reservoirs, "rivers": records, "stats": stats}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--pbf", type=Path, required=True, help="the .osm.pbf extract to read")
    parser.add_argument("--out", type=Path, required=True, help="the .json.gz file to write")
    args = parser.parse_args(argv)

    def log(message: str) -> None:
        print(message, flush=True)

    started = time.perf_counter()
    parts, rivers = read_pbf(args.pbf, log)
    log(f"read {len(parts)} reservoir parts and {len(rivers)} river ways in {time.perf_counter() - started:.1f} s")
    document = build_document(parts, rivers, log)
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
