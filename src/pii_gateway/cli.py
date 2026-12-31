"""Command-line interface: ``pii-gateway serve | redact | measure | render-results``."""

import logging
import sys
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

from pii_gateway.config import Settings
from pii_gateway.errors import BlockedByPolicyError, ConfigurationError

app = typer.Typer(
    help="OpenAI-compatible gateway that pseudonymises personal data before it reaches an LLM.",
    no_args_is_help=True,
    add_completion=False,
)
_stderr = Console(stderr=True)
_DEFAULT_MODEL = "qwen2.5:7b-instruct"
_DEFAULT_LLM_URL = "http://localhost:11434/v1"
_SMOKE_DIR = Path("results/smoke")


def _configure_logging(level: str) -> None:
    logging.basicConfig(
        level=level.upper(), format="%(asctime)s %(levelname)s %(name)s %(message)s"
    )


def _fail(message: str, code: int = 2) -> typer.Exit:
    _stderr.print(f"[bold red]error:[/] {message}")
    return typer.Exit(code)


@app.command()
def serve(
    host: Annotated[str, typer.Option(help="Interface to bind.")] = "127.0.0.1",
    port: Annotated[int, typer.Option(help="Port to listen on.")] = 8080,
    log_level: Annotated[str, typer.Option(help="Logging level.")] = "info",
) -> None:
    """Run the gateway. Configure it with PII_GATEWAY_* environment variables."""
    import uvicorn

    from pii_gateway.gateway.app import create_app

    _configure_logging(log_level)
    try:
        application = create_app(Settings())
    except ConfigurationError as error:
        raise _fail(str(error)) from error
    uvicorn.run(application, host=host, port=port, log_level=log_level.lower())


@app.command()
def redact(
    text: Annotated[str | None, typer.Argument(help="Text to redact (default: stdin).")] = None,
    policy: Annotated[Path | None, typer.Option(help="YAML policy file.")] = None,
    names: Annotated[Path | None, typer.Option(help="Gazetteer of given names.")] = None,
) -> None:
    """Pseudonymise a text locally and print it; entity counts go to stderr."""
    from pii_gateway.factory import build_pseudonymiser

    source = text if text is not None else sys.stdin.read()
    try:
        pseudonymiser = build_pseudonymiser(
            Settings(policy_path=policy, names_gazetteer_path=names)
        )
        batch = pseudonymiser.pseudonymise([source])
    except (ConfigurationError, BlockedByPolicyError) as error:
        raise _fail(str(error)) from error
    typer.echo(batch.texts[0])
    table = Table("Entity", "Count", title="Detected personal data")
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
    samples: Annotated[int | None, typer.Option(help="Corpus size.")] = None,
    e2e: Annotated[bool, typer.Option(help="Run the end-to-end check through the LLM.")] = True,
    model: Annotated[
        str, typer.Option(envvar="PII_GATEWAY_EVAL_MODEL", help="Model for the end-to-end check.")
    ] = _DEFAULT_MODEL,
    llm_base_url: Annotated[
        str, typer.Option(envvar="PII_GATEWAY_EVAL_BASE_URL", help="OpenAI-compatible base URL.")
    ] = _DEFAULT_LLM_URL,
    output_dir: Annotated[Path | None, typer.Option(help="Where to write results JSON.")] = None,
    readme: Annotated[Path, typer.Option(help="README with the results markers.")] = Path(
        "README.md"
    ),
) -> None:
    """Evaluate detection, gateway overhead and (optionally) an end-to-end LLM round trip."""
    try:
        from pii_gateway.evaluation.runner import MeasureOptions, run_measurements
    except ImportError as error:
        raise _fail("install the evaluation extra: uv sync --extra eval") from error

    _configure_logging("info")
    # Per-request log lines would add terminal I/O to the latency being measured.
    for noisy in ("httpx", "pii_gateway.audit"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    results_dir = output_dir or (_SMOKE_DIR if smoke else Path("results"))
    options = MeasureOptions(
        hardware=hardware,
        seed=seed,
        samples=samples or (200 if smoke else 4000),
        latency_requests=20 if smoke else 400,
        e2e_prompts=2 if smoke else 24,
        run_e2e=e2e,
        model=model,
        llm_base_url=llm_base_url,
        output_dir=results_dir,
        readme=readme,
        readme_target=results_dir / "README.preview.md" if smoke else None,
    )
    for path in run_measurements(options):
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
