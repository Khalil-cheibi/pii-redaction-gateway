"""The measurement entry point behind ``pii-gateway measure``."""

import asyncio
import logging
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Final

from pii_gateway.analyzer import Analyzer
from pii_gateway.detectors import default_detectors
from pii_gateway.entities import EntityType
from pii_gateway.errors import MeasurementError
from pii_gateway.evaluation.corpus import LOCALES, Sample, faker_given_names, generate_corpus
from pii_gateway.evaluation.detection_eval import evaluate_detection
from pii_gateway.evaluation.e2e import run_end_to_end
from pii_gateway.evaluation.latency import measure_overhead
from pii_gateway.evaluation.render import render_into
from pii_gateway.evaluation.results import run_metadata, write_json
from pii_gateway.policy import DEFAULT_POLICY

LOGGER = logging.getLogger(__name__)
_LONG_PROMPT_SAMPLES: Final = 25
_WARMUP_FRACTION: Final = 10


@dataclass(frozen=True, slots=True)
class MeasureOptions:
    hardware: str
    seed: int
    samples: int
    latency_requests: int
    e2e_prompts: int
    run_e2e: bool
    model: str
    llm_base_url: str
    output_dir: Path
    readme: Path
    readme_target: Path | None  # None: update the README in place


def run_measurements(options: MeasureOptions) -> list[Path]:
    """Run every measurement, write results/*.json and render them into the README."""
    corpus = generate_corpus(options.samples, options.seed)
    parameters = {
        **asdict(options),
        "locales": list(LOCALES),
        "min_score": DEFAULT_POLICY.min_score,
    }
    parameters = {
        key: str(value) if isinstance(value, Path) else value for key, value in parameters.items()
    }
    metadata = run_metadata(hardware=options.hardware, parameters=parameters)
    written = [_detection(corpus, metadata, options.output_dir)]
    written.append(_latency(corpus, metadata, options))
    if options.run_e2e:
        written.append(_e2e(corpus, metadata, options))
    rendered = render_into(options.readme, options.output_dir, options.readme_target)
    LOGGER.info("rendered results into %s", rendered.name)
    return [*written, rendered]


def _detection(corpus: tuple[Sample, ...], metadata: dict[str, Any], output_dir: Path) -> Path:
    LOGGER.info("detection: %d samples", len(corpus))
    labels = [entity.value for entity in EntityType if entity is not EntityType.PERSON]
    default = evaluate_detection(corpus, Analyzer(default_detectors()), labels)
    with_names = Analyzer(default_detectors(given_names=faker_given_names()))
    names = evaluate_detection(corpus, with_names, [EntityType.PERSON.value])
    path = output_dir / "detection.json"
    results = {"default": default.as_dict(), "names_gazetteer": names.as_dict()}
    write_json(path, {"metadata": metadata, "results": results})
    return path


def _latency(corpus: tuple[Sample, ...], metadata: dict[str, Any], options: MeasureOptions) -> Path:
    # Card numbers are blocked by the default policy, so they are left out of this benchmark.
    usable = [s for s in corpus if s.entities and all(e.label != "CARD" for e in s.entities)]
    if not usable:
        msg = "the corpus has no sample usable for the latency benchmark; increase --samples"
        raise MeasurementError(msg)
    joined = usable[:_LONG_PROMPT_SAMPLES]
    # Both prompts are a single user message; the long one joins several corpus samples.
    prompts = {
        "short (1 sample)": usable[0].text,
        f"long ({len(joined)} samples in one message)": "\n".join(s.text for s in joined),
    }
    LOGGER.info("latency: %d paired requests per prompt", options.latency_requests)
    warmup = max(1, options.latency_requests // _WARMUP_FRACTION)
    overhead = asyncio.run(
        measure_overhead(prompts, requests=options.latency_requests, warmup=warmup)
    )
    path = options.output_dir / "latency.json"
    results = {"overhead": [item.as_dict() for item in overhead], "warmup_requests": warmup}
    write_json(path, {"metadata": metadata, "results": results})
    return path


def _e2e(corpus: tuple[Sample, ...], metadata: dict[str, Any], options: MeasureOptions) -> Path:
    samples = [s for s in corpus if s.entities][: options.e2e_prompts]
    LOGGER.info("end-to-end: %d prompts through %s", len(samples), options.model)
    report = asyncio.run(
        run_end_to_end(samples, base_url=options.llm_base_url, model=options.model)
    )
    if report.answered == 0 and report.failed > 0:
        # Rendering "0 answered" into the README would publish a broken setup as a result.
        msg = (
            f"no end-to-end prompt was answered by {options.model!r} at {options.llm_base_url} "
            "(is the server running and the model pulled?); nothing was rendered"
        )
        raise MeasurementError(msg)
    path = options.output_dir / "e2e.json"
    write_json(path, {"metadata": metadata, "results": report.as_dict()})
    return path
