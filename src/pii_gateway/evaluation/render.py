"""Renders result JSON files into the README, between the results markers.

Every figure is rounded once: ratios are computed from the stored counts, not from the
stored ratios (already rounded to 4 decimals), and timings keep their stored decimals.
"""

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from pii_gateway.evaluation.results import LLM_LATENCY_DECIMALS, TIMING_DECIMALS, read_json
from pii_gateway.evaluation.stats import f1_score, ratio

RESULTS_START = "<!-- RESULTS:START -->"
RESULTS_END = "<!-- RESULTS:END -->"
RESULT_FILES = ("detection.json", "latency.json", "e2e.json")
RESULTS_DIR_LINK = "results"


def replace_between_markers(document: str, block: str) -> str:
    """Replace what lies between the two markers; both must appear once, in order."""
    if document.count(RESULTS_START) != 1 or document.count(RESULTS_END) != 1:
        msg = "the document must contain each results marker exactly once"
        raise ValueError(msg)
    start = document.index(RESULTS_START) + len(RESULTS_START)
    end = document.index(RESULTS_END)
    if end < start:
        msg = "the results end marker comes before the start marker"
        raise ValueError(msg)
    return f"{document[:start]}\n{block.strip()}\n{document[end:]}"


def render_results(results_dir: Path) -> str:
    """Markdown for every result file present in ``results_dir``."""
    sections = []
    payloads = {name: read_json(results_dir / name) for name in RESULT_FILES}
    if (detection := payloads["detection.json"]) is not None:
        sections.append(render_detection(detection))
    if (latency := payloads["latency.json"]) is not None:
        sections.append(render_latency(latency))
    if (e2e := payloads["e2e.json"]) is not None:
        sections.append(render_e2e(e2e))
    if not sections:
        msg = f"no result files found in {results_dir.name!r}"
        raise FileNotFoundError(msg)
    first = next(p for p in payloads.values() if p is not None)
    sections.append(render_metadata(first["metadata"]))
    present = [name for name, payload in payloads.items() if payload is not None]
    sections.append(render_raw_links(present))
    return "\n\n".join(sections)


def render_raw_links(names: Sequence[str]) -> str:
    """'Raw results: a, b and c.' with each file linked to its path in the repository."""
    links = [f"[`{path}`]({path})" for path in (f"{RESULTS_DIR_LINK}/{name}" for name in names)]
    listed = links[0] if len(links) == 1 else f"{', '.join(links[:-1])} and {links[-1]}"
    return f"Raw results: {listed}."


def _pct(value: float) -> str:
    return f"{value * 100:.1f} %"


def _ms(timings: Mapping[str, float], digits: int = TIMING_DECIMALS) -> str:
    """'p50 / p95 ms' with the stored number of decimals, so columns read consistently."""
    return f"{timings['p50']:.{digits}f} / {timings['p95']:.{digits}f} ms"


def _masked_rate(counts: Mapping[str, Any]) -> float:
    """From the masked count; files written before it was stored only hold the rounded rate."""
    if "masked" not in counts:
        return float(counts["masked_rate"])
    return ratio(counts["masked"], counts["support"])


def _row(label: str, counts: Mapping[str, Any]) -> str:
    support, exact = counts["support"], counts["exact_matches"]
    precision, recall = ratio(exact, counts["predicted"]), ratio(exact, support)
    return (
        f"| {label} | {support} | {precision:.3f} | {recall:.3f} "
        f"| {f1_score(precision, recall):.3f} | {_pct(_masked_rate(counts))} |"
    )


def render_detection(payload: Mapping[str, Any]) -> str:
    params = payload["metadata"]["parameters"]
    results = payload["results"]
    lines = [
        f"**Detection quality** on the synthetic corpus ({params['samples']} samples, "
        f"seed {params['seed']}, {', '.join(params['locales'])}; default detectors, "
        f"min score {params['min_score']}). Exact span match; *Masked* = gold values with "
        "every character covered by detections of any type.",
        "",
        "| Entity | Support | Precision | Recall | F1 | Masked |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    lines += [_row(label, counts) for label, counts in results["default"]["per_type"].items()]
    lines.append(_row("**Overall (micro)**", results["default"]["overall"]))
    if person := results.get("names_gazetteer", {}).get("per_type", {}).get("PERSON"):
        lines.append(_row("PERSON (opt-in gazetteer, known-names setting)", person))
    negatives = results["default"]["hard_negatives"]
    flagged = sum(item["flagged"] for item in negatives.values())
    total = sum(item["total"] for item in negatives.values())
    details = ", ".join(
        f"{kind} {item['flagged']}/{item['total']}" for kind, item in negatives.items()
    )
    latency = results["default"]["analysis_latency_ms"]
    lines += [
        "",
        f"Hard negatives flagged as personal data: {flagged} of {total} ({details}).",
        f"Detection time per sample: p50 {latency['p50']:.{TIMING_DECIMALS}f} ms, "
        f"p95 {latency['p95']:.{TIMING_DECIMALS}f} ms.",
    ]
    return "\n".join(lines)


def render_latency(payload: Mapping[str, Any]) -> str:
    lines = [
        "**Gateway overhead** (in-process, fake upstream that answers instantly; "
        "paired requests, so the difference is the gateway's own work).",
        "",
        "| Prompt | Characters | Requests | Direct p50 / p95 | Through gateway p50 / p95 "
        "| Overhead p50 / p95 |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for item in payload["results"]["overhead"]:
        lines.append(
            f"| {item['label']} | {item['prompt_chars']} | {item['requests']} "
            f"| {_ms(item['direct_ms'])} | {_ms(item['gateway_ms'])} | {_ms(item['overhead_ms'])} |"
        )
    return "\n".join(lines)


def render_e2e(payload: Mapping[str, Any]) -> str:
    params, results = payload["metadata"]["parameters"], payload["results"]
    sent, returned = results["placeholders_sent"], results["placeholders_returned_intact"]
    return "\n".join(
        [
            f"**End to end** through `{params['model']}` ({results['prompts']} prompts, "
            "temperature 0, non-streaming). Each prompt asks the model to answer a corpus "
            "message and to repeat every identifier, angle-bracket tokens included, so the "
            "placeholder figure holds for a cooperative prompt. Leaks are exact-string matches.",
            "",
            "| Metric | Value |",
            "|---|---:|",
            f"| Answered / blocked by policy / failed | {results['answered']} / "
            f"{results['blocked_by_policy']} / {results['failed']} |",
            f"| Protected values that reached the LLM in clear | {results['leaked_values']} of "
            f"{results['protected_values']} |",
            f"| Placeholders returned intact by the model | {returned} of {sent} "
            f"({_pct(ratio(returned, sent))}) |",
            f"| Original values present in the restored answer | "
            f"{results['values_restored_in_answer']} of {results['protected_values']} |",
            f"| Person names sent in clear (name plugin off) | {results['names_sent_in_clear']} |",
            f"| Latency p50 / p95 of answered prompts (gateway + LLM) "
            f"| {_ms(results['latency_ms'], digits=LLM_LATENCY_DECIMALS)} |",
        ]
    )


def render_metadata(metadata: Mapping[str, Any]) -> str:
    return (
        f"_Measured {metadata['date']} on {metadata['hardware']} ({metadata['platform']}, "
        f"Python {metadata['python']}), commit `{metadata['git_commit']}`._"
    )


def render_into(readme: Path, results_dir: Path, target: Path | None = None) -> Path:
    """Write ``readme`` with the rendered results to ``target`` (default: in place)."""
    document = readme.read_text(encoding="utf-8")
    output = target or readme
    output.write_text(replace_between_markers(document, render_results(results_dir)), "utf-8")
    return output
