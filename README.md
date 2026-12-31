# Outlory

<img src="docs/assets/outlory-mark.svg" alt="Outlory outcome and check mark" width="88">

**Know what actually got done.**

An automation can report success while its output file is missing or stale.
Outlory checks the result, not just the exit code. It watches configured
local artifacts and independent deadlines without requiring an account, model
API, or external runtime package.

> First public beta, v0.1.0-beta.1. Local-first, experimental, no hosted service.
> Try it on a non-sensitive workflow before relying on it.

## Try it in one command

Download the source ZIP from the repository, extract it, and open a terminal
in the extracted directory with Python 3.11 or 3.13 installed:

```sh
python3 -m outlory demo
```

Open `outlory-demo/dashboard.html` in your browser. The demo runs a real
local synthetic task, checks its artifact, and detects two intentional
failures. It creates a new directory and refuses to overwrite an existing
one; use `--directory another-demo` to run it again.

| What happened | What Outlory reports |
| --- | --- |
| The task produces a fresh, configured report | VERIFIED |
| An existing report passes a static audit | OBSERVED_PASS |
| The process exits successfully but its report is unchanged | FAILED |
| A registered task does not start | MISSED_START |

The demo uses synthetic data, not a connected external agent.

## Check your own output

```sh
python3 -m outlory check-file "/absolute/output-directory/report.md"
```

No contract, database, login, or task change. The default freshness limit is
24 hours; set `--max-age-seconds` to match your real schedule. Markdown, JSON
and generic files have different rules. Output contains a verdict and reason
codes, rather than the filename, path, content, hash or exact mtime.

## Connect recurring tasks

1. **Audit** a local Markdown or JSON report without executing the task.
2. **Verify** a trusted command against before/after artifact evidence.
3. **Observe** deadlines in a separate process so a missed start is visible.

For a reusable contract:

```sh
python3 -m outlory init report.json --job daily --artifact report.md --preset report-markdown
python3 -m outlory audit report.json --root /absolute/report-directory
```

For JSON outputs, a custom contract may also require explicit completion
claims, compare declared totals with array lengths, and check source timestamps.
See [JSON acceptance rules](docs/JSON_ACCEPTANCE.md). These rules evaluate
producer claims and internal consistency; they do not establish data truth.

Use the [onboarding guide](docs/ONBOARDING.md) for scheduled operation and
[deadline configuration](docs/SCHEDULES.md). An existing scheduler still
runs your jobs; Outlory does not install one.

## Why local output evidence?

A heartbeat says a signal arrived. Outlory's focus is whether the
configured local output is present, changed as expected, and observed on
time. It can complement, not replace, infrastructure monitoring.

```text
Existing scheduler / agent
         |
         v
Trusted task ---> Local artifact ---> Evidence check
         |                                |
         +------ SQLite receipt ----------+
                         |
           Independent deadline observer
                         |
                Local inbox / dashboard
```

An observed pass is not proof of execution, factual accuracy, email delivery
or remote side effects. The local observer cannot alert while its host is
offline. The dashboard is unauthenticated; keep it on loopback only.

## When a check is inconclusive

A file that disappears mid-read can leave the initial state unknown.
Outlory reports `UNKNOWN` when it cannot establish a required change.
It also keeps a recorded missed deadline visible after a clock correction.
Check the machine clock before retrying a blocked completion. Keep receipts
and HTML exports private because they include task metadata.

## Portable option and integrity

For a single Python archive instead of the extracted source tree:

```sh
python3 scripts/build_zipapp.py
python3 dist/outlory.pyz demo --directory portable-demo
```

Check a trusted source snapshot before running anything:

```sh
python3 scripts/verify_source.py .
```

The verifier reads listed checkout files. It can also inspect a source or
GitHub ZIP without extracting or executing it; use a separately trusted
manifest for comparison. Checksums detect changes, not publisher identity.
See [source integrity](docs/SOURCE_INTEGRITY.md).

## Compatibility and status

For the beta, use Python 3.11 or 3.13 on Linux or macOS. The test matrix
also includes Python 3.9 on Ubuntu 22.04. Check the Actions run for the
exact commit you are using. Windows is unverified.
The local demo requires only Python; no pip installation or Git is needed.

Copyright 2026 Jingtian Wang. Licensed under [Apache-2.0](LICENSE).
See [NOTICE](NOTICE).
No hosted plan or pricing is live.

[中文快速开始](README.zh-CN.md) · [Integration protocol](docs/PROTOCOL.md) ·
[Security](SECURITY.md) · [Contributing](CONTRIBUTING.md) ·
[Optional beta feedback](docs/FEEDBACK_TEMPLATE.md)
