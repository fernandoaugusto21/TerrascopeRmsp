"""The package's catalogue: every message translated, and the texts switch with the language."""

import pytest

from terrascope import testing
from terrascope.core import i18n
from terrascope_rmsp._i18n import LOCALE_DIR, _


@pytest.fixture
def language():
    yield
    i18n.activate("en")


def test_the_catalogue_is_complete_and_follows_the_language():
    testing.check_catalogue(LOCALE_DIR, "terrascope_rmsp")
    testing.check_translation_switches(
        _, "Data: IBGE, IAG-USP, INMET, CGE, RainViewer, Open-Meteo, OpenStreetMap", "Dados: IBGE")


def test_the_common_texts_come_from_terrascope_br_core(language):
    """The status texts of every layer live in TerrascopeBrCore's catalogue, not here."""
    from terrascope_br_core._i18n import _ as core_text

    i18n.activate("pt_BR")
    assert core_text("no data yet") == "sem dados ainda"
    i18n.activate("en")
    assert core_text("no update since %s") % "07/11" == "no update since 07/11"
