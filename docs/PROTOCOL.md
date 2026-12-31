# Local integration protocol v1

This interface is for trusted local schedulers, shell scripts, Python workers,
and headless agents. It is a local CLI contract, not a network API. The runner
and observer must have access to the same file and SQLite database. Use an
absolute database path in every invocation from different working directories.

## Life cycle

1. An independent planner registers a single expected occurrence before its deadline:
   expect CONTRACT --id JOB-YYYY-MM-DD --due-at ISO-8601-with-timezone
2. Immediately before the worker runs, begin ID captures a file baseline.
3. The worker runs. On completion, finish ID --exit-code N asks the observer to
   read the files and record the reported exit status.
4. The monitor runs scan periodically, separately from the worker. It detects
   registered occurrences that never started as well as ones that did not finish.
   Alternatively watch polls and emits local JSON Lines notifications.
5. status ID reads the observed lifecycle, history reads completed receipts,
   and alerts --after N reads a durable, numbered local notification inbox.

Example, with a directory containing the contract and worker:

    DB="$PWD/.outlory/runs.sqlite3"
    python3 -m outlory --db "$DB" expect examples/report.contract.json --id nightly-2027-01-01 --due-at 2027-01-01T09:00:00-08:00

The date above is illustrative; choose a future deadline. In an independent
terminal run the following (it stays foreground until Ctrl-C):

    python3 -m outlory --db "$DB" watch --interval 5

From the worker terminal, with the same DB path:

    python3 -m outlory --db "$DB" begin nightly-2027-01-01
    (cd examples && python3 make_report.py)
    result=$?
    python3 -m outlory --db "$DB" finish nightly-2027-01-01 --exit-code "$result"

A planner must pre-register each occurrence, independently of the task that is
expected to run. One ID represents one expected occurrence (not an entire
recurring schedule). As of round 3, schedule-create can pre-register a finite
fixed-interval plan and schedule-run can claim/execute the active slot; see
[SCHEDULES.md](SCHEDULES.md). Automatic plan renewal, OS service management
and remote heartbeat monitoring are unavailable. Registering only inside the
worker would defeat missing-start detection.

## Status semantics

| State | Meaning |
|---|---|
| WAITING | Registered, not started, deadline not passed |
| RUNNING | Started, not finished, deadline not passed |
| MISSED_START | Observer sees no start record after deadline |
| OVERDUE_RUNNING | Observer sees no finish record after deadline |
| VERIFIED_ON_TIME | Configured checks passed, exit reported 0, observer finished by deadline |
| VERIFIED_LATE | Configured file checks passed, but observer finished after deadline (exit 1) |
| FAILED / UNKNOWN / EXIT_ERROR | Check failure / inadequate evidence / nonzero exit |
| START_ERROR / TIMED_OUT | Observed scheduled subprocess could not start / exceeded timeout |

Once the observer records a missed deadline, a clock rollback cannot reopen
that window. The dashboard, scan and status keep the miss visible. A new
transition that predates that observation fails. Correct the clock before
retrying. A damaged or incomplete baseline blocks completion. Investigate
before using the stopped-worker recovery process.

The `due` command evaluates completed local receipts for one job. A recent
success qualifies only if the latest recorded receipt and the receipt with
the latest completion timestamp both passed. After a clock adjustment or
delayed write, either order can reveal a later failure. In that case
`latest_verdict` shows the blocking result, preferring the latest write.
Use `scan` to check unfinished occurrences.

The deadline is inclusive. At exactly due_at completion
can still be on time; after due_at it is late. This is a recorded-observation
deadline rather than proof of when an external action happened. Scanner outages
delay detection; no records must not be represented as proven non-execution.
A late pass is not a green result for the earlier deadline. A later retry can
use a new ID; this prototype does not automatically rerun any task.

Expect with the same ID/contract/deadline, begin after an earlier begin, and
finish with the same ID/exit code are idempotent; conflicting values are errors.
Immutable contract snapshot matters: changing the JSON contract on disk does
not change an already registered occurrence. A new expectation cannot be
backdated. The SQLite transaction serializes concurrent local scans.
The independent observer still requires access to the same local files,
a non-hostile filesystem, a reasonably accurate clock, and trustworthy callers.

## Notifications

Each occurrence/kind has one durable alert. DEADLINE_MISSED contains the first
missed-start/overdue observation; OUTCOME_NOT_VERIFIED reports a non-green
completion; LATE_VERIFIED preserves the distinction from on-time delivery.
Watch reads all alert IDs greater than --after, then continues polling. Process
restart can replay events if its caller does not persist a cursor. The database
does not claim receipt by a human, OS push notification, email, or chat delivery.
Scan exits 1 if it currently sees overdue pending occurrences. Watch is an event
stream and exits 0 after its requested cycles even if it emitted alerts. Use
--cycles N for bounded tests and automation; no services installed automatically.

## Trust and data scope

The finish command's external exit code is self-reported; schedule-run observes its child process instead. The file observations
are distinct, neither constitutes a signed attestation. The database stores
a local absolute observation root and configured contract (which may contain
private paths/job labels), file sizes, timestamps, hashes, verdicts and alert
metadata. No raw task output, file values, argv, or model prompts are stored
or transmitted intentionally. Keep the DB private. No authentication or remote
protocol; do not expose this DB or command execution to untrusted users.

## Recovery and local observer management (0.4.0-dev)

Use abandon OCCURRENCE_ID --confirm-stopped only after checking the prior
worker and any detached writers are no longer active. It atomically records
ABANDONED, with no output verification, and OUTCOME_NOT_VERIFIED; overdue
history is retained. An administrative exit code of zero acknowledges the
abandon request, not successful completion of the original task. A later
finish cannot change the terminal receipt. Missed deadlines alone do not
release a scheduled claim.

watch --consumer NAME resumes a durable local stdout checkpoint; watch-health
--consumer NAME --max-age-seconds 30 queries the last completed local poll.
Use one observer per consumer name. Checkpointing is after flush, not human
acknowledgment. Power loss or a crash between flush and checkpoint may lead
to replay or lost downstream delivery. No remote observer is created.
