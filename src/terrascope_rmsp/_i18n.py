"""Translation of this package's texts: domain "terrascope_rmsp", under
locale/<lang>/LC_MESSAGES/terrascope_rmsp.mo (see terrascope_br_core._i18n)."""

from __future__ import annotations

from pathlib import Path

from terrascope_br_core._i18n import N_, translator  # noqa: F401  (N_ is this module's API)

DOMAIN = "terrascope_rmsp"
LOCALE_DIR = Path(__file__).resolve().parent / "locale"

_, ngettext = translator(DOMAIN, LOCALE_DIR)
