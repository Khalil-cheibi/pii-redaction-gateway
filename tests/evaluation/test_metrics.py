import pytest

from pii_gateway.entities import Detection, EntityType
from pii_gateway.evaluation.corpus import Span
from pii_gateway.evaluation.metrics import SpanCounts, count_type, flagged_negatives
from pii_gateway.evaluation.stats import percentile, ratio


def _detection(entity: EntityType, start: int, end: int) -> Detection:
    return Detection(entity, start, end, 0.9, "test", "x" * (end - start))


def test_exact_match_and_masked_rate() -> None:
    gold = [Span("PHONE", 0, 10), Span("PHONE", 20, 30), Span("EMAIL", 40, 50)]
    predicted = [
        _detection(EntityType.PHONE, 0, 10),  # exact
        _detection(EntityType.IBAN, 18, 32),  # wrong type, but hides the second phone
        _detection(EntityType.PHONE, 60, 70),  # false positive
    ]
    counts = count_type(gold, predicted, "PHONE")
    assert counts == SpanCounts(support=2, predicted=2, exact=1, masked=2)
    assert counts.precision == 0.5
    assert counts.recall == 0.5
    assert counts.f1 == 0.5
    assert counts.masked_rate == 1.0


def test_masked_means_every_character_is_covered() -> None:
    gold = [Span("IBAN", 0, 26), Span("IBAN", 30, 56), Span("IBAN", 60, 86)]
    predicted = [
        _detection(EntityType.PHONE, 5, 20),  # covers part of the first IBAN only
        _detection(EntityType.PHONE, 30, 40),  # two adjacent detections cover
        _detection(EntityType.EMAIL, 40, 56),  # the whole second IBAN
        _detection(EntityType.IBAN, 58, 90),  # a wider span covers the third
    ]
    counts = count_type(gold, predicted, "IBAN")
    assert counts.masked == 2  # a partly hidden value still leaks the rest


def test_empty_counts_do_not_divide_by_zero() -> None:
    empty = SpanCounts()
    assert (empty.precision, empty.recall, empty.f1, empty.masked_rate) == (0.0, 0.0, 0.0, 0.0)


def test_counts_add_up() -> None:
    total = SpanCounts(1, 2, 1, 1) + SpanCounts(3, 1, 1, 2)
    assert total == SpanCounts(4, 3, 2, 3)
    assert total.as_dict()["recall"] == 0.5


def test_as_dict_stores_every_count_next_to_the_rounded_ratios() -> None:
    # The renderer computes each ratio from the counts: printing a rounded ratio to fewer
    # decimals would round it twice (recall 830 / 838 is stored as 0.9905, printed 0.991).
    counts = SpanCounts(support=838, predicted=830, exact=830, masked=830)

    assert counts.as_dict() == {
        "support": 838,
        "predicted": 830,
        "exact_matches": 830,
        "masked": 830,
        "precision": 1.0,
        "recall": 0.9905,
        "f1": 0.9952,
        "masked_rate": 0.9905,
    }


def test_flagged_negatives_reports_overlapped_kinds() -> None:
    negatives = [Span("ORDER", 0, 8), Span("DATE", 10, 20)]
    assert flagged_negatives(negatives, [_detection(EntityType.PHONE, 5, 9)]) == ["ORDER"]


def test_percentile_interpolates_like_numpy() -> None:
    values = [1.0, 2.0, 3.0, 4.0]
    assert percentile(values, 50) == 2.5
    assert percentile(values, 95) == pytest.approx(3.85)
    assert percentile([7.0], 95) == 7.0
    with pytest.raises(ValueError, match="empty"):
        percentile([], 50)
    with pytest.raises(ValueError, match="q must"):
        percentile(values, 101)
    assert ratio(1, 0) == 0.0
