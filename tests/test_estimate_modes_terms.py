from __future__ import annotations

import pytest

from zavisha_core.i18n import EN_TERMS, text

TERMS = {
    "estimate.modes": ("Mode of each specialisation", "Tryb pracy specjalizacji"),
    "estimate.scenario": ("scenario", "scenariusz"),
    "estimate.xlsx.sheet_comparison": ("Comparison", "Porównanie"),
    "estimate.xlsx.rate_general": ("General rate", "Stawka ogólna"),
    "estimate.xlsx.rate_ai": ("Own rate, with AI's help", "Stawka własna, z pomocą AI"),
    "estimate.xlsx.rate_native": ("Own rate, AI-Native", "Stawka własna, AI-Native"),
    "estimate.xlsx.is_main": ("main scenario", "scenariusz główny"),
    "estimate.xlsx.mode": ("Mode", "Tryb"),
    "estimate.xlsx.base_code": ("Specialisation", "Specjalizacja"),
    "estimate.xlsx.total_hours": ("Total hours", "Godziny razem"),
    "estimate.xlsx.total_amount": ("Total amount", "Kwota razem"),
    "estimate.xlsx.incomplete": ("incomplete", "niekompletny"),
    "estimate.xlsx.in_scenario": ("In scenario", "W scenariuszu"),
}


# AC-57
@pytest.mark.parametrize("key", sorted(TERMS))
def test_ac_57_term_gives_its_two_texts(key: str) -> None:
    english, polish = TERMS[key]
    assert text(key, "en") == english
    assert text(key, "pl") == polish
    assert EN_TERMS[key] == english


# AC-57: a key that is not a term is an error, never an empty text.
def test_ac_57_unknown_key_is_an_error() -> None:
    with pytest.raises(KeyError):
        text("estimate.no_such_term", "pl")
