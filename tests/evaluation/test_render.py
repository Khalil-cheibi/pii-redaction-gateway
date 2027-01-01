import json
from pathlib import Path
from typing import Any

import pytest

from pii_gateway.evaluation.metrics import SpanCounts
from pii_gateway.evaluation.render import (
    RESULTS_END,
    RESULTS_START,
    render_into,
    render_results,
    replace_between_markers,
)

METADATA = {
    "date": "2026-01-01T00:00:00+00:00",
    "git_commit": "abc1234",
    "hardware": "test machine",
    "python": "3.12.0",
    "platform": "test-os",
    "parameters": {
        "samples": 10,
        "seed": 1,
        "locales": ["fr_CH", "en"],
        "min_score": 0.5,
        "model": "fake-model",
    },
}
COUNTS = {
    "support": 4,
    "predicted": 4,
    "exact_matches": 3,
    "precision": 0.75,
    "recall": 0.75,
    "f1": 0.75,
    "masked_rate": 1.0,
}
DETECTION = {
    "default": {
        "per_type": {"EMAIL": COUNTS},
        "overall": COUNTS,
        "hard_negatives": {"ORDER": {"total": 5, "flagged": 1}},
        "analysis_latency_ms": {"p50": 0.2, "p95": 0.4},
    },
    "names_gazetteer": {"per_type": {"PERSON": COUNTS}},
}
LATENCY = {
    "overhead": [
        {
            "label": "short",
            "prompt_chars": 120,
            "requests": 5,
            "direct_ms": {"p50": 0.1, "p95": 0.2},
            "gateway_ms": {"p50": 0.9, "p95": 1.1},
            "overhead_ms": {"p50": 0.8, "p95": 0.9},
        }
    ]
}
E2E = {
    "prompts": 3,
    "answered": 2,
    "blocked_by_policy": 1,
    "failed": 0,
    "protected_values": 6,
    "leaked_values": 0,
    "names_sent_in_clear": 2,
    "placeholders_sent": 6,
    "placeholders_returned_intact": 5,
    "placeholder_fidelity": 0.8333,
    "values_restored_in_answer": 5,
    "latency_ms": {"p50": 900.0, "p95": 1500.0},
}


def _write(directory: Path, name: str, results: dict[str, Any]) -> None:
    payload = {"metadata": METADATA, "results": results}
    (directory / name).write_text(json.dumps(payload), encoding="utf-8")


def test_replace_between_markers_keeps_surrounding_text() -> None:
    document = f"intro\n{RESULTS_START}\nold\n{RESULTS_END}\noutro\n"
    assert replace_between_markers(document, "new") == (
        f"intro\n{RESULTS_START}\nnew\n{RESULTS_END}\noutro\n"
    )


@pytest.mark.parametrize(
    "document",
    [
        "no markers at all",
        f"{RESULTS_START} only the start",
        f"{RESULTS_END} reversed {RESULTS_START}",
        f"{RESULTS_START}{RESULTS_START}{RESULTS_END}",
    ],
)
def test_replace_between_markers_rejects_malformed_documents(document: str) -> None:
    with pytest.raises(ValueError, match="marker"):
        replace_between_markers(document, "new")


def test_render_results_includes_every_section(tmp_path: Path) -> None:
    _write(tmp_path, "detection.json", DETECTION)
    _write(tmp_path, "latency.json", LATENCY)
    _write(tmp_path, "e2e.json", E2E)
    markdown = render_results(tmp_path)

    assert "| EMAIL | 4 | 0.750 | 0.750 | 0.750 | 100.0 % |" in markdown
    assert "every character covered" in markdown
    assert "PERSON (opt-in gazetteer" in markdown
    assert "Hard negatives flagged as personal data: 1 of 5" in markdown
    assert "p50 0.200 ms, p95 0.400 ms" in markdown  # fixed precision, no "0.2" vs "0.25"
    assert "| short | 120 | 5 | 0.100 / 0.200 ms | 0.900 / 1.100 ms | 0.800 / 0.900 ms |" in (
        markdown
    )
    assert "`fake-model`" in markdown
    assert "to repeat every identifier" in markdown  # the prompt is disclosed
    assert "| Placeholders returned intact by the model | 5 of 6 (83.3 %) |" in markdown
    assert "| Latency p50 / p95 of answered prompts (gateway + LLM) | 900.0 / 1500.0 ms |" in (
        markdown
    )
    assert "commit `abc1234`" in markdown


def test_every_detection_row_rounds_the_ratios_of_its_counts_once(tmp_path: Path) -> None:
    # Rounded to 4 decimals first, as the JSON stores them, these ratios printed one unit
    # off: PHONE of the seed-2026 run showed 0.991 and 99.1 %, and every ratio of the
    # two other rows lies as close to a rounding boundary.
    phone = SpanCounts(support=838, predicted=830, exact=830, masked=830)
    overall = SpanCounts(support=126, predicted=141, exact=103, masked=103)
    person = SpanCounts(support=118, predicted=118, exact=100, masked=100)
    default = {
        **DETECTION["default"],
        "per_type": {"PHONE": phone.as_dict()},
        "overall": overall.as_dict(),
    }
    names = {"per_type": {"PERSON": person.as_dict()}}
    _write(tmp_path, "detection.json", {"default": default, "names_gazetteer": names})

    markdown = render_results(tmp_path)

    assert "| PHONE | 838 | 1.000 | 0.990 | 0.995 | 99.0 % |" in markdown
    assert "| **Overall (micro)** | 126 | 0.730 | 0.817 | 0.772 | 81.7 % |" in markdown
    assert (
        "| PERSON (opt-in gazetteer, known-names setting) | 118 | 0.847 | 0.847 | 0.847 | 84.7 % |"
    ) in markdown


def test_masked_column_comes_from_the_masked_count_not_the_exact_matches(tmp_path: Path) -> None:
    # A value can be fully masked by detections of other types without an exact span match,
    # so Masked (830 of 838) must not fall back to Recall (820 of 838 = 97.9 %).
    phone = SpanCounts(support=838, predicted=830, exact=820, masked=830)
    default = {**DETECTION["default"], "per_type": {"PHONE": phone.as_dict()}}
    _write(tmp_path, "detection.json", {**DETECTION, "default": default})

    markdown = render_results(tmp_path)

    assert "| PHONE | 838 | 0.988 | 0.979 | 0.983 | 99.0 % |" in markdown


def test_detection_files_without_a_masked_count_fall_back_to_the_stored_rate(
    tmp_path: Path,
) -> None:
    # Written before the count was stored: only the rate, rounded to 4 decimals, is known.
    legacy_phone = {
        "support": 838,
        "predicted": 830,
        "exact_matches": 830,
        "precision": 1.0,
        "recall": 0.9905,
        "f1": 0.9952,
        "masked_rate": 0.9952,
    }
    default = {**DETECTION["default"], "per_type": {"PHONE": legacy_phone}}
    _write(tmp_path, "detection.json", {**DETECTION, "default": default})

    markdown = render_results(tmp_path)

    assert "| PHONE | 838 | 1.000 | 0.990 | 0.995 | 99.5 % |" in markdown


def test_placeholder_share_is_computed_from_the_counts(tmp_path: Path) -> None:
    # 830 of 838 is stored as 0.9905, which a second rounding printed as 99.1 %.
    counts = {"placeholders_sent": 838, "placeholders_returned_intact": 830}
    _write(tmp_path, "e2e.json", {**E2E, **counts, "placeholder_fidelity": 0.9905})

    markdown = render_results(tmp_path)

    assert "| Placeholders returned intact by the model | 830 of 838 (99.0 %) |" in markdown


def test_llm_latency_is_shown_with_the_decimals_it_was_stored_with(tmp_path: Path) -> None:
    # Stored with 1 decimal: printing 0 would round it twice (1754.5 became 1754).
    _write(tmp_path, "e2e.json", {**E2E, "latency_ms": {"p50": 1754.5, "p95": 2649.7}})

    markdown = render_results(tmp_path)

    assert "| Latency p50 / p95 of answered prompts (gateway + LLM) | 1754.5 / 2649.7 ms |" in (
        markdown
    )


def test_render_into_writes_a_copy_when_asked(tmp_path: Path) -> None:
    _write(tmp_path, "latency.json", LATENCY)
    readme = tmp_path / "README.md"
    readme.write_text(f"# T\n{RESULTS_START}\npending\n{RESULTS_END}\n", encoding="utf-8")
    preview = render_into(readme, tmp_path, tmp_path / "preview.md")

    assert "pending" in readme.read_text(encoding="utf-8")
    assert "Gateway overhead" in preview.read_text(encoding="utf-8")


def test_render_results_needs_at_least_one_file(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        render_results(tmp_path)


def test_block_ends_with_a_line_linking_the_raw_results_files(tmp_path: Path) -> None:
    _write(tmp_path, "detection.json", DETECTION)
    _write(tmp_path, "latency.json", LATENCY)
    _write(tmp_path, "e2e.json", E2E)

    markdown = render_results(tmp_path)

    assert markdown.endswith(
        "\n\nRaw results: [`results/detection.json`](results/detection.json), "
        "[`results/latency.json`](results/latency.json) and "
        "[`results/e2e.json`](results/e2e.json)."
    )


def test_raw_results_line_lists_only_the_files_present_without_and_for_one(
    tmp_path: Path,
) -> None:
    _write(tmp_path, "latency.json", LATENCY)

    markdown = render_results(tmp_path)

    assert markdown.endswith("\n\nRaw results: [`results/latency.json`](results/latency.json).")
