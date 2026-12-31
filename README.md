<p align="center"><img src="docs/assets/outlory-mark.svg" alt="Outlory" width="84"></p>

<h1 align="center">Outlory</h1>
<p align="center"><strong>Know what actually got done.</strong></p>
<p align="center">Local outcome verification for AI agents, scripts and scheduled automations.</p>
<p align="center"><a href="https://github.com/Crisov617/outlory-core/releases/download/v0.1.0-beta.2/Outlory-v0.1.0-beta.2.zip"><strong>Download portable beta</strong></a> · <a href="docs/QUICKSTART.md">Quickstart</a> · <a href="README.zh-CN.md">中文</a> · <a href="https://github.com/Crisov617/outlory-core/releases/tag/v0.1.0-beta.2">Release notes</a></p>

An AI agent says its daily report is finished. The file is yesterday's report.
A scheduled export never runs. Nothing tells you it was missed.
Outlory checks configured **local output evidence and deadlines**, not just process exit codes or heartbeats.

**Free, open source (Apache-2.0).** Python only; no pip install, model API, account, or network required for the local demo after download. This public maintenance beta is experimental; start with non-sensitive data.

## Try the real demo

1. [Download Outlory-v0.1.0-beta.2.zip](https://github.com/Crisov617/outlory-core/releases/download/v0.1.0-beta.2/Outlory-v0.1.0-beta.2.zip) and extract it.
2. Open a terminal in the folder containing `outlory.pyz`. Use Python 3.11 or 3.13 on macOS or Linux. For the Windows 3.11 demo, use PowerShell and replace `python3` in the commands below with `py -3.11`.
3. Run:

```sh
python3 outlory.pyz demo
```

Open `outlory-demo/dashboard.html` in your browser. No server is needed. The command deliberately creates a small synthetic report, runs a no-op and registers a task that never starts. **The two alerts are intentional.** The demo does not touch an existing report or schedule, and refuses to overwrite an existing demo directory.

### What the demo actually detects

| Synthetic scenario | Result | Evidence |
| :--- | :--- | :--- |
| A local command writes a fresh report | **VERIFIED** | Required before/after checks pass |
| The existing report is checked without executing a task | **OBSERVED_PASS** | Static rules pass |
| Process exits successfully but output is unchanged | **FAILED** | Required content change is missing |
| Registered deadline passes without a start | **MISSED_START** | Independent expectation is overdue |

[View the saved demo dashboard file](docs/assets/demo-dashboard.html) — use **Download raw file** on GitHub, then open the downloaded HTML locally. This is an actual export from the first public beta using only synthetic data, not a mockup or a connected customer. The saved snapshot contains one verified receipt and two persisted alerts; the static audit result appears in the terminal, not as a run receipt.

## Check an output you already have

Try the synthetic file first:

```sh
python3 outlory.pyz check-file outlory-demo/report.md
```

The result includes `"verdict": "OBSERVED_PASS"`. Then replace the path with a non-sensitive output on your own machine:

```sh
python3 outlory.pyz check-file "/absolute/path/to/report.md" --max-age-seconds 86400
```

Markdown, JSON and ordinary files have different default rules. The check is read-only, creates no database or contract, and does not execute the producer. Its normal result omits the actual content, filename, path, digest and exact modification time. Use `check-file --help` to adjust the rules.

## Go beyond a single check

| Your need | Start here |
| :--- | :--- |
| Check a Markdown/JSON report or export today | [Quickstart](docs/QUICKSTART.md) |
| Verify a trusted command actually changes its output | [Integration guide](docs/ONBOARDING.md) |
| Catch a registered job that never starts or completes | [Independent deadlines](docs/SCHEDULES.md) |
| Check JSON completion claims, counts and source timestamps | [JSON acceptance rules](docs/JSON_ACCEPTANCE.md) |
| Read local receipts and alerts programmatically | [Protocol](docs/PROTOCOL.md) |

Outlory complements a scheduler and heartbeat monitor. It is not a scheduler, cloud observability platform, or AI fact checker. A pass does **not** prove factual accuracy, email delivery, or arbitrary remote side effects. The local observer cannot alert when its host is offline. Keep the unauthenticated dashboard on loopback and receipts private. See [security](SECURITY.md).

## Build from source instead

Download the [reviewed beta source ZIP](https://github.com/Crisov617/outlory-core/releases/download/v0.1.0-beta.2/Outlory-v0.1.0-beta.2-source.zip) or use a checkout of `v0.1.0-beta.2`. From the source directory:

```sh
python3 -m outlory demo
python3 -m unittest discover -s tests -v
```

Use the [integrity guide](docs/SOURCE_INTEGRITY.md) and SHA-256 digests on the release page. A checksum detects changes, not publisher identity. For the beta, macOS/Linux with Python 3.11 or 3.13 are recommended. Windows/Python 3.11 has targeted coverage for the portable demo, Unicode paths, redirected JSON and static file checks. Full Windows support (including process supervision, filesystem permissions and scheduling) is not established. See [Actions](https://github.com/Crisov617/outlory-core/actions) for the exact commit's test results.

## Help shape the beta

Did the demo run? Did Outlory catch something your existing workflow missed? What would you need before using it every day?

[Share brief beta feedback](https://github.com/Crisov617/outlory-core/issues/new?template=beta-feedback.yml) (optional, GitHub account needed to post only), [keep private notes](docs/FEEDBACK_TEMPLATE.md), or [report a reproducible issue](https://github.com/Crisov617/outlory-core/issues/new/choose) with synthetic data. GitHub issues and your username are public; feedback is not anonymous. Please do not post real reports, credentials, private paths, receipts or sensitive screenshots. Report security issues [privately](SECURITY.md). Outlory does not upload feedback or collect usage telemetry; no hosted or paid plan is live.

[Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md) · [Apache-2.0 license](LICENSE) · [Notice](NOTICE)

Copyright 2026 Jingtian Wang.
