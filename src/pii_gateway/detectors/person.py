"""Optional person-name detector backed by a gazetteer (a list of given names).

Off by default. It is deliberately simple and its limits are real:

* it only knows the given names in the list you provide (for example an export of
  your own customer directory, which turns it into "known-entity" redaction);
* a surname is only found next to a known given name or after a title (Mme, Herr, Dr ...);
* given names that are also ordinary words ("Rose", "Pierre" at the start of a
  sentence about stones) produce false positives, and lower-case names are missed.

A statistical NER model (spaCy, GLiNER, ...) can be added behind the same Detector
protocol if better recall is needed.
"""

import re
from collections.abc import Iterable, Iterator, Sequence
from pathlib import Path
from typing import Final

from pii_gateway.entities import Detection, EntityType
from pii_gateway.errors import ConfigurationError

_FULL_NAME_SCORE: Final = 0.75
_GIVEN_NAME_SCORE: Final = 0.6
_TITLED_SURNAME_SCORE: Final = 0.65
_WORD = re.compile(r"[^\W\d_]+(?:['\u2019-][^\W\d_]+)*")  # apostrophes and hyphens
_TITLES: Final = frozenset(
    {"mme", "mlle", "m.", "herr", "frau", "sig.", "sig.ra", "signor", "signora",
     "mr", "mr.", "mrs", "mrs.", "ms", "ms.", "dr", "dr.", "prof.", "monsieur", "madame"}
)  # fmt: skip


def load_gazetteer(path: Path) -> frozenset[str]:
    """Read one given name per line (UTF-8); blank lines and '#' comments are ignored."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as error:
        msg = f"cannot read the names gazetteer at {path.name!r}: {error.strerror}"
        raise ConfigurationError(msg) from error
    except UnicodeDecodeError as error:
        msg = f"the names gazetteer {path.name!r} is not valid UTF-8"
        raise ConfigurationError(msg) from error
    names = frozenset(
        stripped.casefold() for line in lines if (stripped := line.strip()) and stripped[0] != "#"
    )
    if not names:
        msg = f"the names gazetteer {path.name!r} is empty"
        raise ConfigurationError(msg)
    return names


class GazetteerNameDetector:
    name = "person_gazetteer"

    def __init__(self, given_names: Iterable[str]) -> None:
        self._given_names = frozenset(name.casefold() for name in given_names)

    def detect(self, text: str) -> Iterator[Detection]:
        tokens = list(_WORD.finditer(text))
        index = 0
        while index < len(tokens):
            detection, consumed = self._match_at(text, tokens, index)
            if detection is not None:
                yield detection
            index += consumed

    def _match_at(
        self, text: str, tokens: Sequence[re.Match[str]], index: int
    ) -> tuple[Detection | None, int]:
        token = tokens[index]
        if self._is_given_name(token.group()):
            following = _next_capitalised(text, tokens, index, allowed_gap=" ")
            if following is not None:
                return self._detection(text, token.start(), following.end(), _FULL_NAME_SCORE), 2
            return self._detection(text, token.start(), token.end(), _GIVEN_NAME_SCORE), 1
        following = _next_capitalised(text, tokens, index, allowed_gap=" .")
        if _is_title(text, token) and following is not None:
            if self._is_given_name(following.group()):
                return None, 1  # "Frau Anna Meier": let the given-name rule take the full name
            span = (following.start(), following.end())
            return self._detection(text, *span, _TITLED_SURNAME_SCORE), 2
        return None, 1

    def _is_given_name(self, word: str) -> bool:
        return word[0].isupper() and word.casefold() in self._given_names

    def _detection(self, text: str, start: int, end: int, score: float) -> Detection:
        surface = text[start:end]
        return Detection(
            entity_type=EntityType.PERSON,
            start=start,
            end=end,
            score=score,
            detector=self.name,
            text=surface,
            normalised=surface.casefold(),
        )


def _is_title(text: str, token: re.Match[str]) -> bool:
    word = token.group().casefold()
    with_dot = word + "." if text[token.end() : token.end() + 1] == "." else word
    return word in _TITLES or with_dot in _TITLES


def _next_capitalised(
    text: str, tokens: Sequence[re.Match[str]], index: int, allowed_gap: str
) -> re.Match[str] | None:
    """The next token if it is capitalised and only ``allowed_gap`` characters separate it."""
    if index + 1 >= len(tokens):
        return None
    following = tokens[index + 1]
    gap = text[tokens[index].end() : following.start()]
    if not gap or gap.strip(allowed_gap) or not following.group()[0].isupper():
        return None
    return following
