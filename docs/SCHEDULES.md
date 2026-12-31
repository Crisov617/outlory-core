# Finite recurring plans (0.4.0-dev)

Outlory is the proposed brand; the internal module/CLI is still outlory.
The local schedule protocol separates advance expectations from actual task
launches. It does not create an OS schedule or hosted watcher for you.

## Reproducible real-time demonstration

From the repository root:

    python3 scripts/schedule_pilot.py

This creates a temporary database and report, builds an offline zipapp,
registers three prospective slots, schedules the producer with Python's
standard-library sched scheduler, and starts a separate watch process. The
first worker generates a real local Git health report. A duplicate trigger
is rejected. The second occurrence is intentionally not launched. The third
worker exits zero without updating the artifact. Expected statuses:

    VERIFIED_ON_TIME
    MISSED_START
    FAILED

The observer emits DEADLINE_MISSED and OUTCOME_NOT_VERIFIED. The pilot
terminates its watcher and deletes temporary data. It does not install cron,
launchd, or a background service, and does not represent a long-term uptime test.

## Contract template

List presets and create a report contract (will not overwrite a file):

    python3 -m outlory templates
    python3 -m outlory init examples/my-report.contract.json --job daily-report --artifact report.json --preset report-json --minimum-items 3 --max-age-seconds 3600

The file preset checks existence, nonempty bytes and freshness. The report-json
preset also checks a changed SHA-256 digest, a valid JSON object, generated_at
and items keys, minimum items array length, and a timezone-aware ISO timestamp
within the chosen age. JSON contracts and checked JSON reports must have
unique object keys and finite numbers. Use a timestamp such as
`2027-01-02T09:00:00-08:00` with an explicit, valid time zone offset.
The check rejects future timestamps over five seconds ahead of
the observer clock. Values are checked in memory, never emitted as evidence.
A generated_at field is a producer's claim, not trusted provenance. These rules
establish structural acceptance, not factual accuracy or remote delivery.

## Schedule creation

Run once before the first deadline, from the root of this project, adapting
the date to a future time:

    python3 -m outlory --db .outlory/daily.sqlite3 schedule-create examples/my-report.contract.json --id daily --first-due-at 2027-01-02T09:00:00-08:00 --every-seconds 86400 --count 7

A plan atomically pre-registers 1–366 occurrences. A fixed interval is in elapsed
seconds, not a calendar rule; a 24-hour interval is not always 09:00 local time
across DST. Plan IDs are stable; repeating the same plan is idempotent, changing
it under the same ID is rejected. The contract is snapshotted at registration:
editing the source JSON file does not change existing slots. Each slot has
its own stable ID, opens one interval before its deadline, and has an exclusive
right edge for choosing a new worker. Finish at exactly the deadline is allowed.
New and extended slots use the previous deadline as their opening instant,
including for fractional intervals. Existing stored windows are unchanged.

    python3 -m outlory --db .outlory/daily.sqlite3 schedule-show daily
    python3 -m outlory --db .outlory/daily.sqlite3 watch --interval 5

Run watch in a separate terminal (Ctrl-C stops it) or call scan periodically
from a separately managed job. If the observer is stopped, missed slots
remain registered and can be discovered after it returns, not while offline.
No heartbeat is sent off-host.

## Worker integration

The external scheduler calls the wrapper during each slot's interval:

    python3 -m outlory --db .outlory/daily.sqlite3 schedule-run daily -- python3 make_report.py

The command runs in the contract directory. Use an absolute command path when
necessary. A local executable, automation script, or trusted installed agent
CLI can be wrapped; no particular LLM vendor's CLI is required. The wrapper
observes process exit itself rather than accepting a self-reported exit code.
It suppresses stdin/stdout/stderr and never stores argv. This makes it unsuitable
for interactive tasks. Use begin/finish for external jobs that manage themselves,
with an explicitly known occurrence ID.

Claim is a serialized SQLite transaction. Within the same plan, duplicate
triggers return ALREADY_CLAIMED without starting a second process. Previous
unfinished work prevents a new claim (PREVIOUS_UNFINISHED) instead of silently
overlapping. A crashed process may leave a slot unfinished and block future
workers until the operator verifies the situation and records its true outcome.
Do not fabricate a zero exit to release that state. Automatic recovery/cancellation, cross-plan locks and arbitrary retries are intentionally absent. Plans sharing
an output path can interfere; do not configure them to overlap. This is not a
sandbox, job queue or exactly-once guarantee for an external side effect.
An operator may explicitly close a started but unfinished occurrence after
checking that the previous process and any detached writers are stopped:

    python3 -m outlory --db .outlory/daily.sqlite3 abandon daily:slot:0001 --confirm-stopped

This records ABANDONED, a non-green terminal outcome, and an alert. It preserves
any deadline miss. The command does not kill a process or verify an artifact.
It cannot abandon an unstarted or already successfully finished occurrence.
After closing the claim, the external scheduler may run the next active slot;
the abandoned slot itself is not retried.

## Explicit renewal and named observers

    python3 -m outlory --db .outlory/daily.sqlite3 schedule-extend daily --additional-count 7 --request-id week-two

The renewal atomically adds 1–366 slots at the original cadence. Maximum
lifetime count is 3660. Each request ID belongs to one plan, and repeating the
same request with the same count returns the current plan without adding slots.
The original create request also remains idempotent after renewal. Renew
before the next unregistered deadline; a gap cannot be backfilled. If that
deadline passed, inspect the old plan and register a new future plan. There is
no automatic renewal; a crashed worker is still a separate problem to resolve.

    python3 -m outlory --db .outlory/daily.sqlite3 watch --consumer main --interval 5
    python3 -m outlory --db .outlory/daily.sqlite3 watch-health --consumer main --max-age-seconds 30

One consumer name should have one active observer process. The checkpoint
advances after the JSON line flushes to stdout; restarting the same consumer
resumes from that checkpoint. A crash between output and checkpoint can replay
an event. It is not exactly-once, a durable downstream acknowledgment, or
proof of human notification. The separate local query reports RECENT, STALE,
NEVER_SEEN or CLOCK_SKEW; exit 0 means RECENT, not guaranteed live. The same
host cannot alert while powered off. Use the short recovery pilot and opt-in
stability trial in SOAK_TEST.md.

## Cron / external scheduling example (not installed or live-tested)

Use separate absolute paths for the executable archive, DB, and trusted
command. First build the zipapp, create the contract and register the plan with
the SAME database. For a fixed-UTC daily plan, ensure scheduler timezone and
slot windows align. This illustrative cron line calls a worker daily; adapt
the paths and time to your actual environment:

    30 16 * * * /usr/bin/python3 '/absolute/path/outlory.pyz' --db '/absolute/path/monitor.sqlite3' schedule-run daily -- /usr/bin/python3 '/absolute/path/report.py'

Use an independent monitor process, or another scheduler entry calling scan.
Do not register the plan inside the worker: the observer would not know what
should have run if the worker never starts. Verify the scheduler machine's
timezone; do not assume cron uses UTC. No cron or launchd settings were changed
during development. GitHub Actions hosted runners are ephemeral; this local
SQLite/observer cannot automatically correlate separate runners or reliably
monitor a remote scheduler. Remote integrations need separate transport and
durability design, which are out of scope.

## Known scope

- The finite plan survives a process restart and catches missed starts on a
  later scan; it does not send notifications while the machine is powered off.
- Terminal JSONL and SQLite inbox only. No cloud, OS notification, email, or
  chat delivery acknowledgment.
- Status describes files and observed process with a few configured checks;
  it does not assert that an AI model actually reasoned correctly.
- No public name/package/remote repository has been registered.
