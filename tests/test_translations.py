"""The package's catalogue: every message translated, and the texts switch with the language."""


import pytest

from terrascope.core import i18n
from terrascope_rmsp._i18n import LOCALE_DIR, _

POT = LOCALE_DIR / "terrascope_rmsp.pot"


@pytest.fixture
def language():
    yield
    i18n.activate("en")


def _pot_messages():
    from babel.messages.pofile import read_po

    with open(POT, "rb") as source:
        catalog = read_po(source)
    return [message.id for message in catalog if message.id]


def test_every_marked_message_has_a_portuguese_translation():
    from babel.messages.pofile import read_po

    po = LOCALE_DIR / "pt_BR" / "LC_MESSAGES" / "terrascope_rmsp.po"
    with open(po, "rb") as source:
        catalog = read_po(source)
    empty = [message.id for message in catalog if message.id and not message.string]
    assert empty == []
    assert set(_pot_messages()) == {message.id for message in catalog if message.id}


DATA = "Data: IBGE, IAG-USP, INMET, CGE, RainViewer, Open-Meteo, OpenStreetMap"


def test_texts_follow_the_active_language(language):
    i18n.activate("pt_BR")
    assert _(DATA).startswith("Dados: IBGE")
    i18n.activate("en")
    assert _(DATA) == DATA


def test_the_common_texts_come_from_terrascope_br_core(language):
    """The status texts of every layer live in TerrascopeBrCore's catalogue, not here."""
    from terrascope_br_core._i18n import _ as core_text

    i18n.activate("pt_BR")
    assert core_text("no data yet") == "sem dados ainda"
    i18n.activate("en")
    assert core_text("no update since %s") % "07/11" == "no update since 07/11"
