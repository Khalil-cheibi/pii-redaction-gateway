import random

import pytest

from pii_gateway.analyzer import Analyzer, resolve_overlaps
from pii_gateway.detectors import default_detectors
from pii_gateway.entities import Detection, EntityType
from tests.fakes import FixedDetector

TEXT = "0123456789" * 3


def _detection(entity: EntityType, start: int, end: int, score: float) -> Detection:
    return Detection(entity, start, end, score, "test", TEXT[start:end])


def _greedy_reference(detections: list[Detection]) -> tuple[Detection, ...]:
    """The specification, written the obvious quadratic way."""
    kept: list[Detection] = []
    for candidate in sorted(detections, key=lambda d: (-d.score, -d.length, d.start)):
        if all(candidate.end <= other.start or candidate.start >= other.end for other in kept):
            kept.append(candidate)
    return tuple(sorted(kept, key=lambda d: d.start))


def test_higher_score_wins_an_overlap() -> None:
    weak = _detection(EntityType.PHONE, 0, 12, 0.75)
    strong = _detection(EntityType.IBAN, 2, 10, 0.99)
    assert resolve_overlaps([weak, strong]) == (strong,)


def test_longer_span_wins_when_scores_tie() -> None:
    short = _detection(EntityType.IP, 0, 5, 0.9)
    long = _detection(EntityType.PHONE, 3, 12, 0.9)
    assert resolve_overlaps([short, long]) == (long,)


def test_no_detection_resolves_to_nothing() -> None:
    assert resolve_overlaps([]) == ()


def test_disjoint_and_adjacent_spans_are_all_kept_in_text_order() -> None:
    first = _detection(EntityType.EMAIL, 0, 5, 0.95)
    second = _detection(EntityType.IP, 5, 9, 0.6)
    third = _detection(EntityType.AHV, 20, 25, 0.99)
    assert resolve_overlaps([third, second, first]) == (first, second, third)


@pytest.mark.parametrize("seed", range(20))
def test_resolution_matches_the_greedy_specification_on_random_spans(seed: int) -> None:
    rng = random.Random(seed)
    detections = []
    for _ in range(60):
        start = rng.randrange(0, 28)
        end = rng.randrange(start + 1, 31)
        score = rng.choice((0.6, 0.75, 0.9, 0.99))
        detections.append(Detection(EntityType.PHONE, start, end, score, "test", "x"))
    assert resolve_overlaps(detections) == _greedy_reference(detections)


def test_analyzer_drops_detections_below_min_score() -> None:
    detector = FixedDetector(
        [(EntityType.IP, 0, 4, 0.3), (EntityType.EMAIL, 10, 14, 0.95)],
    )
    result = Analyzer([detector], min_score=0.5).analyze(TEXT)
    assert [d.entity_type for d in result] == [EntityType.EMAIL]


def test_analyzer_rejects_invalid_threshold() -> None:
    with pytest.raises(ValueError, match="min_score"):
        Analyzer([], min_score=1.5)


def test_default_detectors_find_every_type_in_a_mixed_text() -> None:
    text = (
        "Bonjour, je suis joignable au +41 22 123 45 67 ou anna.muster@example.com. "
        "IBAN CH93 0076 2011 6238 5295 7, AVS 756.1234.5678.97, née le 12.03.1985. "
        "Carte 4111 1111 1111 1111, connexion depuis 192.0.2.17."
    )
    found = {
        (d.entity_type, text[d.start : d.end]) for d in Analyzer(default_detectors()).analyze(text)
    }
    assert found == {
        (EntityType.PHONE, "+41 22 123 45 67"),
        (EntityType.EMAIL, "anna.muster@example.com"),
        (EntityType.IBAN, "CH93 0076 2011 6238 5295 7"),
        (EntityType.AHV, "756.1234.5678.97"),
        (EntityType.DOB, "12.03.1985"),
        (EntityType.CARD, "4111 1111 1111 1111"),
        (EntityType.IP, "192.0.2.17"),
    }


def test_default_detectors_leave_hard_negatives_alone() -> None:
    text = (
        "Commande CMD-2024-004512 du 2024-03-15 14:32:10, facture RE-2024-00917, "
        "montant CHF 1'250.50, référence QR 21 00000 00003 13947 14300 09017, version 10.4.2.1."
    )
    assert Analyzer(default_detectors()).analyze(text) == ()


def test_name_plugin_is_off_by_default_and_opt_in() -> None:
    text = "Merci Anna Meier"
    assert Analyzer(default_detectors()).analyze(text) == ()
    [person] = Analyzer(default_detectors(given_names=["Anna"])).analyze(text)
    assert person.entity_type is EntityType.PERSON
