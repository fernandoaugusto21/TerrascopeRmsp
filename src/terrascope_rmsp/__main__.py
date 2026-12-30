"""`python -m terrascope_rmsp`: check that this environment can load the GRANDE SP tab.

Exit status: 0 when the core has the plugin API and the tab, the layers and the weather
provider of this package are registered; 1 otherwise, with one line per problem (see
terrascope_br_core.__main__.check). The common layers of the tab (IBGE outlines, INMET
warnings, rain and temperature) are TerrascopeBrCore's: `python -m terrascope_br_core`
checks them.
"""

from __future__ import annotations

import sys

from terrascope_br_core.__main__ import check, report

PACKAGE = "terrascope-rmsp"
EXPECTED_TABS = ("grande_sp",)
EXPECTED_LAYERS = ("br_viario", "br_radar", "br_pmsp_cge", "sabesp_pressao", "geosampa_piscinoes", "sabesp_mananciais",
                   "enel_falta_luz", "osm_energia", "geosampa_onibus", "osm_trilhos")
EXPECTED_PROVIDERS = ("rmsp",)


def main(argv: list[str] | None = None) -> int:
    problems = check(PACKAGE, EXPECTED_TABS, EXPECTED_LAYERS, EXPECTED_PROVIDERS)
    problems += [f"terrascope-br-core: {line}" for line in check() if "is not registered" in line]
    return report(PACKAGE, problems, EXPECTED_TABS, EXPECTED_LAYERS)


if __name__ == "__main__":
    sys.exit(main())
