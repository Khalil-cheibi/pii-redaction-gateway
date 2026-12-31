from collections.abc import Callable
from pathlib import Path

import pytest

from pii_gateway.detectors.base import Detector
from pii_gateway.detectors.person import GazetteerNameDetector, load_gazetteer
from pii_gateway.errors import ConfigurationError

Found = Callable[[Detector, str], list[str]]
NAMES = ["Anna", "Jean-Luc", "Lukas", "Giulia"]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Bonjour Jean-Luc Rochat, merci", ["Jean-Luc Rochat"]),
        ("Grüezi Anna, wie geht's?", ["Anna"]),
        ("Termin mit Herr Brunner morgen", ["Brunner"]),
        ("Lettre à Mme DUPRAZ et à M. Favre", ["DUPRAZ", "Favre"]),
        ("Giulia Bernasconi e Lukas Meier", ["Giulia Bernasconi", "Lukas Meier"]),
    ],
)
def test_finds_gazetteer_names_and_titled_surnames(
    found: Found, text: str, expected: list[str]
) -> None:
    assert found(GazetteerNameDetector(NAMES), text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("anna in lower case", []),
        ("Annabelle is a different name", []),
        ("ANNA MEIER signed", ["ANNA MEIER"]),
        ("Frau Anna Meier", ["Anna Meier"]),
    ],
)
def test_matches_whole_capitalised_tokens_only(
    found: Found, text: str, expected: list[str]
) -> None:
    assert found(GazetteerNameDetector(NAMES), text) == expected


def test_misses_names_outside_the_gazetteer(found: Found) -> None:
    assert found(GazetteerNameDetector(NAMES), "Bonjour Sophie Martin") == []


def test_load_gazetteer_skips_comments_and_blank_lines(tmp_path: Path) -> None:
    path = tmp_path / "names.txt"
    path.write_text("# given names\nAnna\n\n  Lukas  \n", encoding="utf-8")
    assert load_gazetteer(path) == frozenset({"anna", "lukas"})


def test_load_gazetteer_fails_clearly(tmp_path: Path) -> None:
    with pytest.raises(ConfigurationError, match="gazetteer"):
        load_gazetteer(tmp_path / "missing.txt")
    empty = tmp_path / "empty.txt"
    empty.write_text("# nothing\n", encoding="utf-8")
    with pytest.raises(ConfigurationError, match="empty"):
        load_gazetteer(empty)
    latin1 = tmp_path / "latin1.txt"
    latin1.write_bytes("Zoë\nJérôme\n".encode("latin-1"))
    with pytest.raises(ConfigurationError, match="UTF-8"):
        load_gazetteer(latin1)
