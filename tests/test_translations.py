"""The package's catalogue: every message translated, and the texts switch with the language."""

from terrascope import testing
from terrascope_rmsp._i18n import LOCALE_DIR, _


def test_every_marked_message_has_a_portuguese_translation():
    testing.check_catalogue(LOCALE_DIR, "terrascope_rmsp")


def test_texts_follow_the_active_language():
    testing.check_translation_switches(_, "Greater São Paulo: roads, the IAG-USP radar, CGE flooding and city "
                                          "weather, with municipality outlines, INMET warnings and rain and "
                                          "temperature", "Grande São Paulo")


def test_the_common_texts_come_from_terrascope_br_core():
    """The status texts of every layer live in TerrascopeBrCore's catalogue, not here."""
    from terrascope_br_core._i18n import _ as core_text

    testing.check_translation_switches(core_text, "no data yet", "sem dados ainda")
    assert core_text("no update since %s") % "07/11" == "no update since 07/11"
