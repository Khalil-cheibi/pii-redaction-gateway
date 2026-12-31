import logging
from pathlib import Path

import pytest
from typer.testing import CliRunner

from pii_gateway import cli
from pii_gateway.evaluation.render import RESULTS_END, RESULTS_START

runner = CliRunner()


def test_redact_argument_prints_placeholders_and_counts() -> None:
    result = runner.invoke(cli.app, ["redact", "Write to anna.muster@example.com"])
    assert result.exit_code == 0
    assert result.stdout == "Write to <EMAIL_1>\n"
    assert "EMAIL" in result.stderr
    assert "Detected personal data" in result.stderr  # the table title is not wrapped


def test_redact_reads_stdin_and_applies_a_policy_file(tmp_path: Path) -> None:
    policy = tmp_path / "policy.yaml"
    policy.write_text("entities:\n  IP: redact\n", encoding="utf-8")
    result = runner.invoke(cli.app, ["redact", "--policy", str(policy)], input="from 192.0.2.17\n")
    assert result.exit_code == 0
    assert result.stdout == "from <IP_REDACTED>\n"  # no extra blank line after piped input


def test_redact_uses_the_environment_policy_unless_an_option_overrides_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    redact_ip = tmp_path / "redact-ip.yaml"
    redact_ip.write_text("entities:\n  IP: redact\n", encoding="utf-8")
    block_ip = tmp_path / "block-ip.yaml"
    block_ip.write_text("entities:\n  IP: block\n", encoding="utf-8")
    monkeypatch.setenv("PII_GATEWAY_POLICY_PATH", str(redact_ip))

    from_environment = runner.invoke(cli.app, ["redact", "from 192.0.2.17"])
    from_option = runner.invoke(cli.app, ["redact", "--policy", str(block_ip), "from 192.0.2.17"])

    assert from_environment.stdout == "from <IP_REDACTED>\n"
    assert from_option.exit_code == 2
    assert "blocked" in from_option.stderr


def test_tracebacks_never_show_local_variables() -> None:
    # Locals of ``redact`` hold the text being protected.
    assert cli.app.pretty_exceptions_show_locals is False


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        (["redact", "card 4111 1111 1111 1111"], "blocked"),
        (["redact", "--policy", "missing.yaml", "hi"], "cannot read"),
    ],
)
def test_redact_errors_exit_with_code_2(arguments: list[str], message: str) -> None:
    result = runner.invoke(cli.app, arguments)
    assert result.exit_code == 2
    assert message in result.stderr


@pytest.mark.parametrize("command", [["serve"], ["redact", "hi"]])
def test_invalid_environment_settings_fail_with_a_clear_message(
    monkeypatch: pytest.MonkeyPatch, command: list[str]
) -> None:
    monkeypatch.setenv("PII_GATEWAY_UPSTREAM_BASE_URL", "not a url")
    result = runner.invoke(cli.app, command)
    assert result.exit_code == 2
    assert "invalid settings" in result.stderr
    assert "upstream_base_url" in result.stderr
    assert result.exception is None or isinstance(result.exception, SystemExit)


def test_serve_builds_the_app_and_starts_uvicorn(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []
    monkeypatch.setattr("uvicorn.run", lambda app, **kwargs: calls.append(kwargs))
    result = runner.invoke(cli.app, ["serve", "--port", "9999"])
    assert result.exit_code == 0
    assert calls == [{"host": "127.0.0.1", "port": 9999, "log_level": "info"}]


def test_serve_accepts_a_log_level_in_any_case(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []
    monkeypatch.setattr("uvicorn.run", lambda app, **kwargs: calls.append(kwargs))
    result = runner.invoke(cli.app, ["serve", "--log-level", "WARNING"])
    assert result.exit_code == 0
    assert calls == [{"host": "127.0.0.1", "port": 8080, "log_level": "warning"}]


@pytest.mark.parametrize(
    ("arguments", "option"),
    [
        (["serve", "--log-level", "loud"], "--log-level"),
        (["serve", "--port", "70000"], "--port"),
        (["serve", "--port", "0"], "--port"),
        (["measure", "--smoke", "--no-e2e", "--samples", "0"], "--samples"),
        (["measure", "--smoke", "--no-e2e", "--samples", "-5"], "--samples"),
    ],
)
def test_out_of_range_options_are_rejected_before_anything_runs(
    monkeypatch: pytest.MonkeyPatch, arguments: list[str], option: str
) -> None:
    calls = []
    monkeypatch.setattr("uvicorn.run", lambda app, **kwargs: calls.append(kwargs))
    result = runner.invoke(cli.app, arguments)
    assert result.exit_code == 2
    assert option in result.stderr
    assert calls == []


def test_serve_fails_fast_on_bad_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PII_GATEWAY_POLICY_PATH", "does-not-exist.yaml")
    result = runner.invoke(cli.app, ["serve"])
    assert result.exit_code == 2
    assert "cannot read policy file" in result.stderr


def test_measure_smoke_writes_results_and_a_readme_preview(tmp_path: Path) -> None:
    readme = tmp_path / "README.md"
    readme.write_text(f"# x\n{RESULTS_START}\npending\n{RESULTS_END}\n", encoding="utf-8")
    out = tmp_path / "out"
    audit_level = logging.getLogger("pii_gateway.audit").level
    result = runner.invoke(
        cli.app,
        ["measure", "--smoke", "--no-e2e", "--samples", "40", "--output-dir", str(out),
         "--readme", str(readme), "--hardware", "test box"],
    )  # fmt: skip
    assert result.exit_code == 0, result.output
    assert logging.getLogger("pii_gateway.audit").level == audit_level  # silenced, then restored
    assert {p.name for p in out.iterdir()} == {
        "detection.json",
        "latency.json",
        "README.preview.md",
    }
    assert "pending" in readme.read_text(encoding="utf-8")
    preview = (out / "README.preview.md").read_text(encoding="utf-8")
    assert "Detection quality" in preview
    assert "test box" in preview
    assert "| short (1 sample) |" in preview
    long_label = next(line for line in preview.splitlines() if line.startswith("| long ("))
    count = int(long_label.removeprefix("| long (").split(" ")[0])
    assert 1 <= count <= 25  # the label states how many samples were really joined
    assert "samples in one message) |" in long_label


def test_measure_fails_instead_of_rendering_when_the_llm_never_answers(tmp_path: Path) -> None:
    readme = tmp_path / "README.md"
    readme.write_text(f"# x\n{RESULTS_START}\npending\n{RESULTS_END}\n", encoding="utf-8")
    out = tmp_path / "out"
    result = runner.invoke(
        cli.app,
        ["measure", "--smoke", "--samples", "20", "--seed", "2026", "--output-dir", str(out),
         "--readme", str(readme),
         "--llm-base-url", "http://127.0.0.1:9/v1"],  # nothing listens on the discard port
    )  # fmt: skip
    assert result.exit_code == 2
    assert "no end-to-end prompt was answered" in result.stderr
    assert not (out / "e2e.json").exists()
    assert not (out / "README.preview.md").exists()


def test_render_results_updates_the_readme_and_reports_missing_files(tmp_path: Path) -> None:
    readme = tmp_path / "README.md"
    readme.write_text(f"{RESULTS_START}\npending\n{RESULTS_END}\n", encoding="utf-8")
    missing = runner.invoke(
        cli.app, ["render-results", "--results-dir", str(tmp_path), "--readme", str(readme)]
    )
    assert missing.exit_code == 2

    out = tmp_path / "out"
    runner.invoke(
        cli.app,
        ["measure", "--smoke", "--no-e2e", "--samples", "20", "--output-dir", str(out),
         "--readme", str(readme)],
    )  # fmt: skip
    rendered = runner.invoke(
        cli.app, ["render-results", "--results-dir", str(out), "--readme", str(readme)]
    )
    assert rendered.exit_code == 0
    assert "Gateway overhead" in readme.read_text(encoding="utf-8")
