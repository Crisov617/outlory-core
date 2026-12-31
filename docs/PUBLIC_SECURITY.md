# Security and evidence limits

Use trusted commands and trusted local input only. Outlory is not a sandbox.
Commands execute with the user's permissions. Use a dedicated artifact
directory. Contracts and captured files are size-bounded; path containment
and local file checks do not protect against malicious local writers or
all filesystem races. SQLite receipts are local, unsigned metadata; they
are not tamper-proof attestations.

Audit only reads a static snapshot. Before/after verification can establish
configured local output evidence, but not truth, final delivery, remote
side effects, or that an external service performed a task. A local observer
cannot detect deadlines while its host or process is down.
Do not expose the unauthenticated dashboard remotely or proxy it. It binds to
numeric loopback; other local users may see it. Offline HTML snapshots contain
local metadata. Keep them private. On POSIX, new database files and HTML
exports default to owner-only access. Existing database and directory modes
stay unchanged. Check permissions before reusing an older installation.

No model APIs, external telemetry, hosted account, network notification or
billing is required or included. CI checks real loopback HTTP requests
on the configured Linux and macOS runners. This does not cover browser UI
behavior or replace an independent security review. Do not send passwords, keys, report bodies,
user paths or unredacted receipts when reporting a problem; use synthetic
fixtures and describe the observation in your own words.

The check-file convenience command emits only selected verdict/reason fields,
without file identity, exact times, size, hashes or contents. It is a static
check and may return errors; never share unreviewed terminal logs or receipts.
