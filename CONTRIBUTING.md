# Contributing

Report a small reproducible issue using synthetic fixtures. Do not attach private
reports, tokens, receipts, commands, credentials, or absolute paths.

Run the tests from the source directory:

    python3 -m unittest discover -s tests -v

Document changed contract rules and verdicts, add regression coverage, and keep
the distinction between local evidence, process execution and actual delivery.
Do not add default telemetry or external notifications.

Contributions are subject to the [Apache-2.0 license](LICENSE).

The source inventory manifest is intentionally checked in CI. When changing
reviewed files, update their SHA-256 entries in SHA256SUMS.txt as part of the
same change. Add new tracked paths to the manifest and remove deleted paths.
Run the source verifier after updating the inventory.
