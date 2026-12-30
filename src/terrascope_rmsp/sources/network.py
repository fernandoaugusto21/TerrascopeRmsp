"""What the two transport layers share: groups of polylines drawn one colour each, with the group under
each cell kept for the clicks, and the marks of their stations or terminals."""

from __future__ import annotations

import math

import numpy as np

from terrascope.api import Marker, View

from terrascope_rmsp.sources import roads


def draw_groups(view: View, groups: list[tuple[object, tuple, str]]):
    """(line layers, owners) of [(name, prepared polylines, colour)]: braille lines, one colour a
    group, and the index of the group of each cell (-1 for none). Where two groups share a cell the
    first one shows."""
    owners = np.full((view.height, view.width), -1, dtype=np.int64)
    layers = []
    for index, (_name, prepared, colour) in enumerate(groups):
        values = roads.rasterize(view, prepared)
        free = (values > 0) & (owners < 0)
        if free.any():
            owners[free] = index
            cells = np.where(free, 0x2800 + values, 0x2800)
            layers.append((["".join(map(chr, row)) for row in cells.tolist()], colour))
    return layers, owners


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
                selected_key: str | None) -> list[Marker]:
    """The marks of the places (key, name, lon, lat) in view from `mark_zoom`, and their names from
    `name_zoom` where the ones before leave room. The selected place always shows both."""
    if view.zoom < mark_zoom and selected_key is None:
        return []
    markers, taken = [], set()
    for place in sorted(places, key=lambda place: place["key"] != selected_key):
        selected = place["key"] == selected_key
        if view.zoom < mark_zoom and not selected:
            continue
        cell = view.to_cell(place["lon"], place["lat"])
        if cell is None:
            continue
        markers.append(Marker(cell[0], cell[1], colour, glyph=glyph, item=place, selected=selected))
        if place["name"] and (view.zoom >= name_zoom or selected):
            span = {(cell[0] + 2 + dx, cell[1]) for dx in range(-1, len(place["name"]) + 1)}
            if not span & taken:
                taken |= span
                markers.append(Marker(cell[0] + 2, cell[1], colour, label=place["name"], item=place, selected=selected))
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
