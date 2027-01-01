# pii-redaction-gateway

An OpenAI-compatible proxy that finds personal data in chat prompts, replaces it with placeholders before the request reaches an LLM (local or cloud), and puts the real values back into the answer, including in streamed answers.

[![CI](https://github.com/Khalil-cheibi/pii-redaction-gateway/actions/workflows/ci.yml/badge.svg)](https://github.com/Khalil-cheibi/pii-redaction-gateway/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.12](https://img.shields.io/badge/python-3.12-blue.svg)](https://www.python.org/)

## Why

Teams want to use LLMs on customer e-mails, tickets and forms, but the Swiss revised Federal Act on Data Protection (revFADP / nLPD) and the GDPR both require data minimisation: do not send personal data you do not need. Most prompts need the *structure* of a message ("refund this IBAN, then e-mail the customer"), not the values. This gateway sits between the application and the model, swaps the values for placeholders such as `<IBAN_1>`, and restores them in the response, so the model never sees them. It knows Swiss formats that generic tools miss: AHV/AVS numbers, CH/LI IBANs and Swiss phone numbering.

## Features

- **Detectors that validate, not just match**: e-mail (internationalised addresses such as `jörg.müller@…` included); phone numbers through Google's libphonenumber metadata (`phonenumbers`: CH, FR, DE, IT and international formats); IBAN with the ISO 13616 mod-97 check (CH, LI and EU/EEA countries); AHV/AVS `756.xxxx.xxxx.xx` (dotted, spaced, dashed or compact) with its EAN-13 check digit; payment cards with Luhn, scheme prefix and printed grouping; IPv4/IPv6; dates of birth only when a birth keyword precedes them (fr, de, it, en).
- **Optional person-name plugin** (off by default): a gazetteer of given names, for example exported from your own customer directory. Its limits are documented below.
- **Confidence scores and overlap resolution**: every detection has a score; a YAML threshold drops weak ones; overlapping detections are resolved by confidence, then length.
- **Policy per entity type** in YAML: `pseudonymise` (reversible placeholder), `redact` (irreversible marker) or `block` (HTTP 400 before anything is sent). Default: cards are blocked, everything else is pseudonymised.
- **Consistent placeholders per request**: the same value gets the same placeholder in every message of a request, also across spellings (`CH93 0076 …` and `CH9300762…` both become `<IBAN_1>`). The mapping lives in memory for the request only and is never logged.
- **OpenAI-compatible API**: `POST /v1/chat/completions` (JSON and server-sent events), `GET /v1/models` passthrough, `GET /health`. Message text (string content, text content parts) and tool-call arguments are pseudonymised; answer text (JSON and SSE) and non-streaming tool-call arguments are restored. Other request fields are forwarded as sent (see Limitations).
- **Streaming restoration** that survives placeholders split across chunks (`<PH` + `ONE_1>`), with a bounded hold-back buffer.
- **Safe proxying**: the upstream URL is fixed by configuration (never taken from the request), client `Authorization` headers are not forwarded, request-size limit, connect/read timeouts, OpenAI-style errors for upstream failures (502/504; the upstream's 4xx errors are relayed, except a refusal of the gateway's own credentials, which becomes a 502 with a generic message).
- **Audit log**: one JSON line per request with entity and action *counts*, outcome, status and duration; never values.
- **Evaluation tooling**: seeded synthetic corpus in fr_CH, de_CH, it_CH and en with hard negatives, precision/recall/F1 per entity type, proxy-overhead benchmark, end-to-end check through a local LLM.
- Typed (`mypy --strict`), linted (ruff), tested (pytest, coverage gate at 80 %), non-root Docker image built in CI.

## Architecture

```mermaid
flowchart LR
    client["Client or SDK<br/>(OpenAI-compatible)"] -->|"POST /v1/chat/completions"| limits
    subgraph gateway["pii-redaction-gateway"]
        limits["Size limit and<br/>request validation"] --> detect["Detectors<br/>email, phone, IBAN, AHV,<br/>card, IP, date of birth"]
        detect --> resolve["Score threshold and<br/>overlap resolution"]
        resolve --> policy["Policy<br/>pseudonymise / redact / block"]
        policy --> mapping[("Placeholder map<br/>this request only")]
        restore["Restore placeholders<br/>JSON or SSE stream"]
        mapping --> restore
    end
    policy -->|"placeholders only"| upstream["Upstream LLM<br/>Ollama, vLLM or cloud<br/>(fixed by configuration)"]
    upstream --> restore
    restore --> client
    policy -.->|"block"| rejected["HTTP 400<br/>pii_policy_blocked"]
    gateway -.-> audit["Audit log<br/>counts only"]
```

A request is read with a size limit and validated. Every message text goes through the detectors (in a worker thread, because detection is CPU-bound). The policy decides per entity type: a `block` match rejects the request before anything is forwarded; otherwise values become placeholders or redaction markers, and the placeholder map stays in memory. The pseudonymised request goes to the configured upstream; its answer (a JSON body or an SSE stream) is restored before it reaches the client. Detection, pseudonymisation and restoration are plain Python modules with no web dependency; the FastAPI layer only orchestrates them.

## Quickstart

Requires [uv](https://docs.astral.sh/uv/) and, for real answers, [Ollama](https://ollama.com/) with a chat model (`ollama pull qwen2.5:7b-instruct`).

```bash
uv sync --extra eval      # runtime + dev tools + evaluation extra (Faker)
uv run pytest             # unit tests with coverage gate; no network needed

# Pseudonymise a text locally (no LLM involved)
uv run pii-gateway redact "Contact anna.muster@example.com, IBAN CH93 0076 2011 6238 5295 7"

# Run the gateway in front of Ollama (default upstream http://localhost:11434/v1)
uv run pii-gateway serve --port 8080
```

Any OpenAI-compatible client works by pointing its base URL to `http://localhost:8080/v1`. Configuration uses `PII_GATEWAY_*` environment variables (see [.env.example](.env.example)): upstream URL and optional API key, policy file, gazetteer file, request-size limit and timeouts.

Container: the CI workflow builds this image, starts it and checks `/health` and the non-root user. The default upstream inside the image is Ollama on the Docker host.

```bash
docker build -t pii-redaction-gateway .
docker run --rm -p 8080:8080 --add-host=host.docker.internal:host-gateway pii-redaction-gateway
```

## Usage examples

The outputs below are copied from local runs against Ollama with `qwen2.5:7b-instruct`. They illustrate behaviour; they are not benchmark results. All personal data shown is fictional (IBAN from the SWIFT registry examples, reserved example domains).

Local redaction (entity counts are printed to stderr):

```text
$ echo "Contact anna.muster@example.com, IBAN CH93 0076 2011 6238 5295 7, AHV 756.1234.5678.97, Tel. +41 22 123 45 67" | uv run pii-gateway redact
Contact <EMAIL_1>, IBAN <IBAN_1>, AHV <AHV_1>, Tel. <PHONE_1>
```

Round trip through the gateway: the model received `<IBAN_1>` and `<EMAIL_1>`, the client gets the real values back.

```text
$ curl -s localhost:8080/v1/chat/completions -H 'content-type: application/json' -d '{
    "model": "qwen2.5:7b-instruct", "temperature": 0, "max_tokens": 80,
    "messages": [{"role": "user", "content": "Write one short sentence confirming that the refund goes to IBAN CH93 0076 2011 6238 5295 7 and that we will e-mail anna.muster@example.com."}]}'
...
"content": "The refund will go to IBAN CH93 0076 2011 6238 5295 7 and we will email you at anna.muster@example.com."
...
```

Streaming: the model wrote `<PHONE_1>` over several tokens; the gateway held the fragments back (the empty deltas) and released the restored number in one delta.

```text
delta contents: "call", " me", " on", " ", "", "", "", "+41 79 123 45 67", " or", " write", " to", ...
```

Block policy (card numbers by default), nothing is sent upstream:

```text
$ curl -s localhost:8080/v1/chat/completions -H 'content-type: application/json' \
    -d '{"model": "qwen2.5:7b-instruct", "messages": [{"role": "user", "content": "Charge card 4111 1111 1111 1111"}]}'
{"error":{"message":"request blocked by the PII policy (CARD x1)","type":"invalid_request_error","param":null,"code":"pii_policy_blocked"}}
```

Audit log line for the round trip above (abridged): `{"endpoint": "chat.completions", "entities": {"EMAIL": 1, "IBAN": 1}, "actions": {"pseudonymise": 2}, "outcome": "ok", "status": 200, "stream": false, ...}`.

Optional name detection with a gazetteer, and a custom policy:

```bash
uv run pii-gateway redact --names config/given-names.example.txt "Merci Anna Meier"   # -> Merci <PERSON_1>
PII_GATEWAY_POLICY_PATH=config/policy.yaml PII_GATEWAY_NAMES_GAZETTEER_PATH=config/given-names.example.txt uv run pii-gateway serve
```

## Evaluation

`pii-gateway measure` runs three measurements, writes machine-readable results with metadata (date, git commit, hardware string, library versions, model, corpus size and seed, parameters) to `results/*.json`, and renders them below through a tested renderer.

1. **Detection quality** on a seeded synthetic corpus: 4,000 support and operations messages in fr_CH, de_CH, it_CH and en built from templates and Faker names. Values are fictional but valid (AHV and IBAN numbers carry correct check digits, cards pass Luhn, phone numbers are valid in their numbering plan, IPs come from documentation and private ranges, e-mails use reserved domains), in canonical and hand-typed formats. Hard negatives that look like personal data are included: order numbers, invoice references, timestamps, dates without birth context, amounts, Swiss QR-bill references, version strings, customer numbers. Metrics: exact-span precision, recall and F1 per entity type and micro-averaged, plus a *masked* rate (share of gold values whose every character is covered by detections of any type: a value hidden under the wrong label is still hidden from the LLM, a partly hidden one is not), the number of hard negatives flagged, and detection time per message. Person names are reported separately with the opt-in gazetteer in a known-names setting (the gazetteer contains the generator's given names), so that row is an upper bound.
2. **Gateway overhead**: the same request sent to a fake upstream directly and through the gateway, in-process (httpx `MockTransport` and `ASGITransport`), paired and order-alternated, for a short prompt (one corpus sample) and a long one (25 samples joined into one message); p50/p95 of the direct time, the proxied time and the per-pair difference.
3. **End to end** through a real local model (default `qwen2.5:7b-instruct` on Ollama, temperature 0, non-streaming): a recording transport keeps what actually reached the model. Each prompt asks the model to answer one corpus message and to repeat every identifier, angle-bracket tokens included, so placeholder fidelity is measured on a cooperative prompt. Reported: protected values that reached the LLM in clear (exact-string match), placeholders returned intact by the model, original values present in the restored answer, requests blocked by policy, person names sent in clear (plugin off), latency of the answered prompts. If no prompt gets an answer because the model is unreachable or keeps failing, the command stops instead of rendering an empty result.

The detectors were developed against seed 13; the reported run uses seed 2026. Treat the detection numbers as an optimistic bound for real text: the corpus is generated with the same knowledge of formats as the detectors. They show that validation and hard-negative filtering work, not how the gateway performs on your data.

```bash
uv run --extra eval pii-gateway measure --hardware "Apple M4 Pro, 24 GB, macOS"   # full run, a few minutes with Ollama
uv run --extra eval pii-gateway measure --smoke                                    # tiny run into results/smoke/ (git-ignored)
uv run --extra eval pii-gateway measure --no-e2e                                   # without an LLM
uv run pii-gateway render-results                                                  # re-render results/*.json
```

### Results

<!-- RESULTS:START -->
**Detection quality** on the synthetic corpus (4000 samples, seed 2026, fr_CH, de_CH, it_CH, en; default detectors, min score 0.5). Exact span match; *Masked* = gold values with every character covered by detections of any type.

| Entity | Support | Precision | Recall | F1 | Masked |
|---|---:|---:|---:|---:|---:|
| EMAIL | 1366 | 1.000 | 1.000 | 1.000 | 100.0 % |
| PHONE | 838 | 1.000 | 0.990 | 0.995 | 99.0 % |
| IBAN | 446 | 1.000 | 1.000 | 1.000 | 100.0 % |
| AHV | 448 | 1.000 | 1.000 | 1.000 | 100.0 % |
| CARD | 491 | 1.000 | 1.000 | 1.000 | 100.0 % |
| IP | 432 | 1.000 | 1.000 | 1.000 | 100.0 % |
| DOB | 448 | 1.000 | 1.000 | 1.000 | 100.0 % |
| **Overall (micro)** | 4469 | 1.000 | 0.998 | 0.999 | 99.8 % |
| PERSON (opt-in gazetteer, known-names setting) | 2223 | 0.999 | 0.999 | 0.999 | 99.9 % |

Hard negatives flagged as personal data: 0 of 7116 (ORDER 0/1795, INVOICE 0/920, TIMESTAMP 0/868, DATE 0/1357, AMOUNT 0/869, QRREF 0/436, VERSION 0/436, CUSTOMER_NO 0/435).
Detection time per sample: p50 0.288 ms, p95 0.553 ms.

**Gateway overhead** (in-process, fake upstream that answers instantly; paired requests, so the difference is the gateway's own work).

| Prompt | Characters | Requests | Direct p50 / p95 | Through gateway p50 / p95 | Overhead p50 / p95 |
|---|---:|---:|---:|---:|---:|
| short (1 sample) | 129 | 500 | 0.060 / 0.064 ms | 0.608 / 0.697 ms | 0.548 / 0.639 ms |
| long (25 samples in one message) | 2898 | 500 | 0.079 / 0.093 ms | 5.902 / 6.271 ms | 5.824 / 6.188 ms |

**End to end** through `qwen2.5:7b-instruct` (40 prompts, temperature 0, non-streaming). Each prompt asks the model to answer a corpus message and to repeat every identifier, angle-bracket tokens included, so the placeholder figure holds for a cooperative prompt. Leaks are exact-string matches.

| Metric | Value |
|---|---:|
| Answered / blocked by policy / failed | 33 / 7 / 0 |
| Protected values that reached the LLM in clear | 0 of 51 |
| Placeholders returned intact by the model | 51 of 51 (100.0 %) |
| Original values present in the restored answer | 51 of 51 |
| Person names sent in clear (name plugin off) | 30 |
| Latency p50 / p95 of answered prompts (gateway + LLM) | 1754.5 / 2649.7 ms |

_Measured 2026-12-31T19:30:45+00:00 on Apple M4 Pro, 24 GB, macOS (macOS-26.6.2, Python 3.12.14), commit `2d4b176`._

Raw results: [`results/detection.json`](results/detection.json), [`results/latency.json`](results/latency.json) and [`results/e2e.json`](results/e2e.json).
<!-- RESULTS:END -->

## Design decisions and trade-offs

- **Validation instead of bigger regexes.** A 16-digit order number is not a card unless it passes Luhn, has a scheme prefix and is printed like a card; an IBAN must pass mod-97 for its country length; an AHV number must carry its EAN-13 check digit; a phone number must be valid in a numbering plan. Checksums give high precision without a model, deterministically and cheaply, which is what a proxy in the request path needs.
- **Placeholders keyed on normalised values, kept only in memory.** `<TYPE_n>` tokens are short enough for a model to copy and easy to find again. Values are normalised before numbering (E.164 phones, compact upper-case IBANs, ISO dates), so two spellings share one placeholder and the model can still reason about "the same account". The map exists only for the duration of the request; dataclasses holding personal data exclude it from `repr`, error messages carry counts, and placeholder-shaped text already present in the input is never reused, so restoration cannot rewrite it.
- **Streaming restoration with a bounded hold-back.** Only the suffix starting at the last `<` that can still become a placeholder (at most 24 characters) is held; anything else is released immediately, so `a < b` is not delayed. One restorer per choice; held text is flushed with `finish_reason` or before `[DONE]`. The alternative, buffering the whole answer, would defeat streaming.
- **Ambiguous phone formats are a deliberate precision/recall trade-off.** The evaluation showed that the Italian and German numbering plans accept dates (`07.06.2019`), Unix timestamps and short numbers as valid numbers. Dates, version strings and numbers with fewer than 8 digits are rejected, and a national number that only parses in a *foreign* plan needs a phone keyword nearby to pass the default threshold. Swiss national and all international formats need no keyword.
- **Fail closed, and never let the request choose the upstream.** The upstream base URL comes from configuration only (no SSRF), `block` rejects before forwarding, client credentials are not passed on, and upstream failures become explicit 502/504 errors (a stream that breaks mid-way ends with an error event). Gateway authentication and rate limiting are left to the platform in front of it.
- **Detection off the event loop, with bounded cost.** Regexes and libphonenumber are CPU-bound, so pseudonymisation runs in a worker thread; the async loop keeps serving streams while a large prompt is analysed. Overlap resolution marks the characters already taken instead of comparing every pair of detections, so even a prompt with tens of thousands of matches stays within seconds at the 1 MiB size limit.
- **Evaluation measures privacy, not only labels.** Besides exact-span F1, the *masked* rate counts a phone number detected as something else as protected (but not a value that is only partly covered), and the end-to-end check inspects what the upstream actually received. Synthetic, seeded data keeps the evaluation reproducible and free of real personal data, at the cost of realism (see above).

## Limitations and next steps

- **Names, addresses and free-text personal data are not covered by default.** The gazetteer plugin only finds listed given names (and surnames after a title or a known given name); it misses unlisted names and can fire on given names that are also ordinary words. Next step: a multilingual NER detector (spaCy or GLiNER) behind the same `Detector` protocol, evaluated on annotated data.
- **Hand-typed variants beyond the supported ones** (for example IBANs with irregular spacing, obfuscated e-mails such as `name (at) example.com`, dates of birth with two-digit years) are missed.
- **Only message text is inspected.** Other request fields are forwarded as sent: the `user` and `metadata` fields, a message's `name`, tool definitions and `response_format` schemas. Clients should not put personal data there.
- **Models can alter placeholders**: reformat, translate or drop them, or replace them with invented values (asked to lower-case a message, `qwen2.5:7b-instruct` once wrote a made-up e-mail address instead of `<EMAIL_1>`). Those values are not restored, and the client receives whatever the model wrote. Possible mitigations: an optional system hint, tolerant matching, a retry.
- **Tool-call arguments in streamed answers reach the client with placeholders** (non-streaming tool calls are restored); image and audio parts are passed through unchanged; only chat completions are proxied (no `/v1/completions`, `/v1/embeddings` or Responses API yet).
- **Not production-hardened on its own**: no authentication, rate limiting, TLS or multi-tenant policies; the audit log goes to standard logging. Run it behind an API gateway and ship the audit stream to your SIEM.
- **The synthetic corpus is an upper bound.** Before relying on the numbers, evaluate on a sample of your own messages, annotated under your data-protection rules.

## Project structure

```text
src/pii_gateway/
  checksums.py        Luhn, IBAN mod-97, EAN-13 (AHV)
  detectors/          one module per entity type + Detector protocol
  analyzer.py         runs detectors, threshold, overlap resolution
  policy.py           YAML policy: pseudonymise | redact | block
  pseudonymiser.py    per-request placeholders and restore map
  placeholders.py     placeholder syntax, restoration, streaming restorer
  gateway/            FastAPI app, upstream client, SSE relay, errors, audit
  evaluation/         corpus, metrics, latency, end-to-end, renderer, runner
  cli.py              serve | redact | measure | render-results
config/               example policy and gazetteer
tests/                unit tests (detectors, gateway, streaming, evaluation, CLI)
                      and one Ollama integration test (deselected by default)
```

## Licence

MIT, see [LICENSE](LICENSE).

## About

Author: Khalil Cheibi. Built with AI assistance (Claude Code): an AI agent wrote much of the code under the author's direction, and a scheduled agent makes some later updates. Every change passes the test suite and CI, and every result can be reproduced from this repository.
