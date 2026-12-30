"""What the two transport layers share: groups of polylines drawn one colour each, with the group under
each cell kept for the clicks, and the marks of their stations or terminals."""

from __future__ import annotations

import math

import numpy as np

from terrascope.api import LayerRender, Marker, View

from terrascope_rmsp.sources import roads

NAME_ROWS = (0, 1, -1)               # a name goes beside its mark, else on the row below, else above (#88)


def draw_groups(view: View, groups: list[tuple[object, tuple, str]], covered: np.ndarray | None = None):
    """(line layers, owners) of [(name, prepared polylines, colour)]: braille lines, one colour a
    group, and the index of the group of each cell (-1 for none). Where two groups share a cell the
    first one shows. The cells of `covered` (see line_mask) are left to the layer that drew them, but
    keep their owner."""
    owners = np.full((view.height, view.width), -1, dtype=np.int64)
    layers = []
    for index, (_name, prepared, colour) in enumerate(groups):
        values = roads.rasterize(view, prepared)
        free = (values > 0) & (owners < 0)
        if free.any():
            owners[free] = index
            if covered is not None:
                free = free & ~covered
            cells = np.where(free, 0x2800 + values, 0x2800)
            layers.append((["".join(map(chr, row)) for row in cells.tolist()], colour))
    return layers, owners


def line_mask(view: View, render: LayerRender | None) -> np.ndarray:
    """The cells where the braille lines of a render are drawn."""
    mask = np.zeros((view.height, view.width), dtype=bool)
    for lines, _colour in (render.line_layers or ()) if render else ():
        for row, line in enumerate(lines[:view.height]):
            codes = np.frombuffer(line[:view.width].encode("utf-32-le"), dtype=np.uint32)
            mask[row, :len(codes)] |= (codes > 0x2800) & (codes <= 0x28FF)
    return mask


def marker_cells(render: LayerRender | None) -> set[tuple[int, int]]:
    """The cells of the marks and names of a render."""
    return {(int(marker.x) + dx, int(marker.y)) for marker in (render.markers if render else ())
            for dx in range(len(marker.label) if marker.label else 1)}


def group_at(owners: np.ndarray | None, x: int, y: int, radius: float) -> tuple[float, int] | None:
    """(distance, index) of the group nearest to the cell, within the radius."""
    if owners is None:
        return None
    reach = int(radius)
    top, left = max(0, y - reach), max(0, x - reach)
    rows, columns = np.nonzero(owners[top:y + reach + 1, left:x + reach + 1] >= 0)
    if not len(rows):
        return None
    distances = np.hypot(rows + top - y, columns + left - x)
    nearest = int(np.argmin(distances))
    if distances[nearest] > radius:
        return None
    return float(distances[nearest]), int(owners[rows[nearest] + top, columns[nearest] + left])


def place_marks(view: View, places: list[dict], colour: str, glyph: str, mark_zoom: float, name_zoom: float,
                selected_key: str | None, occupied=frozenset()) -> list[Marker]:
    """The marks of the places (key, name, lon, lat) in view from `mark_zoom`, and their names from
    `name_zoom`. A name goes on the first of NAME_ROWS where it touches no other name, no other mark and
    no cell of `occupied` (see marker_cells), and is left out when there is none. The selected place
    always shows both, its name beside the mark if no row is free."""
    if view.zoom < mark_zoom and selected_key is None:
        return []
    shown = []
    for place in sorted(places, key=lambda place: place["key"] != selected_key):
        if view.zoom >= mark_zoom or place["key"] == selected_key:
            cell = view.to_cell(place["lon"], place["lat"])
            if cell is not None:
                shown.append((place, *cell))
    markers = []
    taken = set(occupied) | {(x, y) for _place, x, y in shown}
    for place, x, y in shown:
        selected = place["key"] == selected_key
        markers.append(Marker(x, y, colour, glyph=glyph, item=place, selected=selected))
        if place["name"] and (view.zoom >= name_zoom or selected):
            spans = {row: {(x + 2 + dx, row) for dx in range(-1, len(place["name"]) + 1)}
                     for row in (y + dy for dy in NAME_ROWS) if 0 <= row < view.height}
            row = next((row for row, span in spans.items() if not span & taken), y if selected else None)
            if row is not None:
                taken |= spans[row]
                markers.append(Marker(x + 2, row, colour, label=place["name"], item=place, selected=selected))
    return markers


def mark_at(markers: list[Marker], x: int, y: int, radius: float) -> tuple[float, dict] | None:
    """(distance, item) of the mark or name nearest to the cell, within the radius."""
    best = None
    for marker in markers:
        if marker.item is None:
            continue
        span = len(marker.label) if marker.label else 1
        distance = math.hypot(max(marker.x - x, 0, x - (marker.x + span - 1)), marker.y - y)
        if distance <= radius and (best is None or distance < best[0]):
            best = (distance, marker.item)
    return best
