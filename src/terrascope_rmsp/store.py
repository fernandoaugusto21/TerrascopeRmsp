"""Cache files of this package's layers: <cache-dir>/rmsp (see terrascope_br_core.store).
The choices the user makes (an on/off switch kept between runs) stay under the
Terrascope config folder's "br", shared by the Brazilian packages."""

from __future__ import annotations

from pathlib import Path

from terrascope_br_core.store import Store, age, read_bytes, write_bytes  # noqa: F401  (this module's API)

_own = Store("rmsp")


def base_dir() -> Path:
    """<cache-dir>/rmsp. Read at call time, after the command line was applied."""
    return _own.base_dir()


def path(*parts: str) -> Path:
    return _own.path(*parts)


def settings_path(*parts: str) -> Path:
    return _own.settings_path(*parts)
