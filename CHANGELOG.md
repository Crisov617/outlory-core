# Changelog

## 0.1.0-beta.2 — maintenance beta

- Fix JSON CLI output when a redirected terminal cannot encode Unicode (including
  Chinese directory names). UTF-8 output stays readable; limited encodings use
  lossless JSON escapes instead of failing.
- Add six source and portable regression tests for Unicode paths, stdout encoding
  and read-only static file checks.
- Add a narrowly scoped Windows/Python 3.11 CI job for the exact source archive,
  encoding regressions and rebuilt portable bundle. Full Windows process and
  scheduling behavior is not established.
- Update bilingual onboarding and the portable quickstart. No added runtime
  dependencies, telemetry, paid services or changes to existing beta.1 assets.

## Onboarding documentation — after 0.1.0-beta.1

- Added a direct portable beta download, bilingual step-by-step quickstart, and a
  real synthetic saved-dashboard sample. No runtime changes; published beta
  tag and assets are unchanged.
- Added an optional public GitHub beta experience form and clarified local
  private-note feedback. No mandatory sign-up or telemetry.

## 0.1.0-beta.1 — first public beta

- Offline demo, one-command static checks for Markdown, JSON and generic files.
- Trusted local command verification with before/after evidence and SQLite receipts.
- Independently registered deadlines, missed-start detection, local alerts and dashboard.
- Custom JSON rules for expected scalar values, array/count consistency and timestamp age.
- Local source manifest verification and a portable Python archive with LICENSE and NOTICE.
- English and Chinese quickstarts. No runtime third-party packages or required model APIs.
- Experimental local-only scope. Windows, remote delivery, factual accuracy and
  off-host alerting are not verified or provided.
