"""The GRANDE SP tab (Greater São Paulo, the RMSP). Terrascope reads it through the
`terrascope.tabs` entry point."""

from __future__ import annotations

from terrascope_rmsp._i18n import _


def _core_names_layer_credits() -> bool:
    """True when the core draws the layers' own credits (Layer.credits)."""
    try:
        from terrascope.core.layer import Layer
    except ImportError:
        return False
    return callable(getattr(Layer, "credits", None))


def _braille_inmet_edges() -> None:
    """The INMET warnings draw their edges as braille lines on this tab (a map of a
    few cities, where full-colour edge cells cover the names). An older
    terrascope-br-core has no BRAILLE_EDGE_TABS and keeps the cells."""
    try:
        from terrascope_br_core.sources import inmet
    except ImportError:
        return
    tabs = getattr(inmet, "BRAILLE_EDGE_TABS", None)
    if tabs is not None:
        tabs.add("grande_sp")


def grande_sp_tabs() -> list[dict]:
    _braille_inmet_edges()
    attribution = _("Data: IBGE, IAG-USP, INMET, CGE, RainViewer, Open-Meteo, OpenStreetMap")
    if not _core_names_layer_credits():
        # An older core does not draw the layers' credits: GeoSampa (CC BY-SA 4.0 asks to
        # be named) goes in the tab's line instead.
        attribution += " · GeoSampa (CC BY-SA 4.0)"
    return [
        {
            "name": "grande_sp",
            "label": _("GRANDE SP"),
            "color": "#4e79a7",
            "blurb": _("Greater São Paulo: roads, the IAG-USP radar, CGE flooding and city weather, with "
                       "municipality outlines, INMET warnings and rain and temperature"),
            # The common layers come from TerrascopeBrCore; the others from this package.
            "layers": [
                "basemap",
                "br_global_rain",
                "br_global_temp",
                "br_viario",
                "br_ufs",
                "br_municipios",
                "br_radar",
                "br_inmet_alerts",
                "br_inundation_cge",
            ],
            "detailed": True,
            # The city temperature labels take the place of the basemap's city names (as on the WEATHER tab).
            "place_names": False,
            "attribution": attribution,
            # The 39 municipalities of the RMSP (about 1.5 by 0.9 degrees) in view.
            "view": {"lat": -23.55, "lon": -46.63, "zoom": 96},
            # The core's limit for a tab (TAB_ZOOM_MAX_LIMIT): one braille dot is about 17 m at 4096 on a
            # map of 58 cell rows. The road network has a finer range for each zoom (roads_format.LOD_ZOOMS).
            "zoom_max": 4096,
        }
    ]
