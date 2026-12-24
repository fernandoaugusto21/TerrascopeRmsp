"""Test setup: isolated config and cache folders, and the pt_BR catalogue compiled (terrascope.testing)."""

import pathlib

from terrascope import testing

testing.isolate("terrascope-rmsp")
testing.compile_catalogues(pathlib.Path(__file__).resolve().parents[1] / "src" / "terrascope_rmsp" / "locale",
                           "terrascope_rmsp")
testing.start_in_english()
