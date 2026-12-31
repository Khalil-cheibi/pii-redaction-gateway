"""Command-line interface: ``pii-gateway serve | redact | measure | render-results``."""

import logging
import sys
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from enum import StrEnum
from pathlib import Path
from typing import Annotated

import typer
from pydantic import ValidationError
from rich.console import Console
from rich.table import Table

from pii_gateway.config import Settings
from pii_gateway.errors import (
    BlockedByPolicyError,
    ConfigurationError,
    MeasurementError,
    describe_validation_error,
)

app = typer.Typer(
    help="OpenAI-compatible gateway that pseudonymises personal data before it reaches an LLM.",
    no_args_is_help=True,
    add_completion=False,
    # Explicit, whatever the typer version: the locals of ``redact`` hold the input text.
    pretty_exceptions_show_locals=False,
)
_stderr = Console(stderr=True)
_DEFAULT_MODEL = "qwen2.5:7b-instruct"
_DEFAULT_LLM_URL = "http://localhost:11434/v1"
_SMOKE_DIR = Path("results/smoke")
_COUNTS_TITLE = "Detected personal data"
_MAX_PORT = 65535


class LogLevel(StrEnum):
    """Levels understood by both ``logging`` and uvicorn."""

    CRITICAL = "critical"
    ERROR = "error"
    WARNING = "warning"
    INFO = "info"
    DEBUG = "debug"


def _configure_logging(level: str) -> None:
    logging.basicConfig(
        level=level.upper(), format="%(asctime)s %(levelname)s %(name)s %(message)s"
    )


def _fail(message: str, code: int = 2) -> typer.Exit:
    _stderr.print(f"[bold red]error:[/] {message}")
    return typer.Exit(code)


def _load_settings(build: Callable[[], Settings] = Settings) -> Settings:
    """Read the PII_GATEWAY_* environment; an invalid value ends the command cleanly."""
    try:
        return build()
    except ValidationError as error:
        raise _fail(f"invalid settings: {describe_validation_error(error)}") from error


def _with_files(policy: Path | None, names: Path | None) -> Settings:
    """Environment settings; files given on the command line take precedence."""
    overrides = {"policy_path": policy, "names_gazetteer_path": names}
    return Settings().model_copy(update={k: v for k, v in overrides.items() if v is not None})


@contextmanager
def _quiet(logger_names: Iterable[str]) -> Iterator[None]:
    """Silence per-request loggers for the duration of a measurement, then restore them."""
    loggers = [logging.getLogger(name) for name in logger_names]
    previous = [logger.level for logger in loggers]
    for logger in loggers:
        logger.setLevel(logging.WARNING)
    try:
        yield
    finally:
        for logger, level in zip(loggers, previous, strict=True):
            logger.setLevel(level)


@app.command()
def serve(
    host: Annotated[str, typer.Option(help="Interface to bind.")] = "127.0.0.1",
    port: Annotated[int, typer.Option(min=1, max=_MAX_PORT, help="Port to listen on.")] = 8080,
    log_level: Annotated[
        LogLevel, typer.Option(case_sensitive=False, help="Logging level.")
    ] = LogLevel.INFO,
) -> None:
    """Run the gateway. Configure it with PII_GATEWAY_* environment variables."""
    import uvicorn

    from pii_gateway.gateway.app import create_app

    _configure_logging(log_level.value)
    settings = _load_settings()
    try:
        application = create_app(settings)
    except ConfigurationError as error:
        raise _fail(str(error)) from error
    uvicorn.run(application, host=host, port=port, log_level=log_level.value)


@app.command()
def redact(
    text: Annotated[str | None, typer.Argument(help="Text to redact (default: stdin).")] = None,
    policy: Annotated[
        Path | None, typer.Option(help="YAML policy file (default: PII_GATEWAY_POLICY_PATH).")
    ] = None,
    names: Annotated[
        Path | None,
        typer.Option(help="Gazetteer of given names (default: PII_GATEWAY_NAMES_GAZETTEER_PATH)."),
    ] = None,
) -> None:
    """Pseudonymise a text locally and print it; entity counts go to stderr."""
    from pii_gateway.factory import build_pseudonymiser

    source = text if text is not None else sys.stdin.read()
    settings = _load_settings(lambda: _with_files(policy, names))
    try:
        batch = build_pseudonymiser(settings).pseudonymise([source])
    except (ConfigurationError, BlockedByPolicyError) as error:
        raise _fail(str(error)) from error
    redacted = batch.texts[0]
    typer.echo(redacted, nl=not redacted.endswith("\n"))  # piped input keeps its own newline
    table = Table("Entity", "Count", title=_COUNTS_TITLE, min_width=len(_COUNTS_TITLE) + 4)
    for entity, count in sorted(batch.entity_counts.items()):
        table.add_row(entity.value, str(count))
    _stderr.print(table)


@app.command()
def measure(
    smoke: Annotated[bool, typer.Option(help="Tiny run (< 2 min) into results/smoke/.")] = False,
    hardware: Annotated[
        str, typer.Option(envvar="PII_GATEWAY_HARDWARE", help="Hardware description.")
    ] = "unspecified",
    seed: Annotated[int, typer.Option(help="Corpus seed (development used 13).")] = 2026,
    samples: Annotated[
        int | None, typer.Option(min=1, help="Corpus size (default: 4000, 200 with --smoke).")
    ] = None,
    e2e: Annotated[bool, typer.Option(help="Run the end-to-end check through the LLM.")] = True,
    model: Annotated[
        str, typer.Option(envvar="PII_GATEWAY_EVAL_MODEL", help="Model for the end-to-end check.")
    ] = _DEFAULT_MODEL,
    llm_base_url: Annotated[
        str, typer.Option(envvar="PII_GATEWAY_EVAL_BASE_URL", help="OpenAI-compatible base URL.")
    ] = _DEFAULT_LLM_URL,
    output_dir: Annotated[
        Path | None,
        typer.Option(help="Where to write results JSON (default: results/, results/smoke/)."),
    ] = None,
    readme: Annotated[Path, typer.Option(help="README with the results markers.")] = Path(
        "README.md"
    ),
) -> None:
    """Evaluate detection, gateway overhead and (optionally) an end-to-end LLM round trip."""
    try:
        from pii_gateway.evaluation.runner import MeasureOptions, run_measurements
    except ImportError as error:
        raise _fail("install the evaluation extra: uv sync --extra eval") from error

    _configure_logging(LogLevel.INFO.value)
    results_dir = output_dir or (_SMOKE_DIR if smoke else Path("results"))
    options = MeasureOptions(
        hardware=hardware,
        seed=seed,
        samples=samples if samples is not None else (200 if smoke else 4000),
        latency_requests=20 if smoke else 500,
        e2e_prompts=2 if smoke else 40,
        run_e2e=e2e,
        model=model,
        llm_base_url=llm_base_url,
        output_dir=results_dir,
        readme=readme,
        readme_target=results_dir / "README.preview.md" if smoke else None,
    )
    # Per-request log lines would add terminal I/O to the latency being measured.
    with _quiet(("httpx", "pii_gateway.audit")):
        try:
            written = run_measurements(options)
        except MeasurementError as error:
            raise _fail(str(error)) from error
    for path in written:
        _stderr.print(f"wrote {path}")


@app.command("render-results")
def render_results(
    results_dir: Annotated[Path, typer.Option(help="Directory with the JSON results.")] = Path(
        "results"
    ),
    readme: Annotated[Path, typer.Option(help="README with the results markers.")] = Path(
        "README.md"
    ),
) -> None:
    """Re-render existing results/*.json into the README."""
    from pii_gateway.evaluation.render import render_into

    try:
        render_into(readme, results_dir)
    except (FileNotFoundError, ValueError) as error:
        raise _fail(str(error)) from error
    _stderr.print(f"rendered {results_dir} into {readme}")
