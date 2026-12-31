# Seven-day stability trial (opt-in, foreground)

Goal: determine whether the local prototype reliably detects planned faults
and stays usable across a week. It is not a hosted uptime guarantee or external
user validation. A real long trial has now been started on the development host; completion is pending.

## Quick smoke test

    python3 scripts/recovery_pilot.py
    python3 scripts/soak_test.py --slots 6 --interval 3 --poll .15

The first exercises real SIGINT and operator-confirmed recovery. The second
exercises a shortened version of the planned trial. Requires POSIX, Python,
Git, Make and a local Git checkout. Both use real read-only Git metrics.
No model API, external server, scheduling configuration or paid resource.

## Seven-day execution (foreground option)

Only start on a consenting, reliable host with enough disk space and a terminal
that remains open. Sleep, reboot, OS updates or terminal closure may disrupt
the run. Do not silently change power settings or install an OS service.

    python3 scripts/soak_test.py --slots 168 --interval 3600 --poll 5 --confirm-long-run

The command pre-registers 168 hourly expectations, builds the standalone
archive, launches an independent local observer and calls the Make report
target on prospective slots. Fault injection is limited to the isolated
trial directory. Slot 2 intentionally skips the worker; slot 4 exits zero
without producing new output; slot 5 deliberately stops the observer and
skips the worker, then restarts the observer at the next slot. Other slots
run the real Git report. The recovery pilot separately exercises process
interruption and release. The script does not attempt to auto-restart itself.
Ctrl-C stops the test, and the partial result is marked incomplete.

The printed local directory is under .outlory/soak-* and excluded from
Git. It retains the SQLite database, observer output, stderr, producer events,
temporary report, and summary.json. Keep this data private; it is not part
of the release archive. An interrupted trial does not resume automatically;
its saved data may be reviewed rather than assumed green.

## Acceptance targets

- All 165 non-fault hourly slots must be VERIFIED_ON_TIME.
- Slots 2 and 5 must be MISSED_START; slot 4 must be FAILED.
- Exactly 3 persisted alerts, with the same ordered IDs in the local observer
  output. Normal planned restart must not replay committed alerts.
- Missed/stale detection latency <= 2 poll intervals + 2 seconds during
  observation. For the offline slot measure from observer restart, not from
  the earlier missed deadline. No claim of notification while offline.
- Summary completed=true and passed=true; otherwise investigate false positives,
  timing misses, observer errors or local resource failures.
- Inspect observer stderr, resource use, database size, any actual sleep/host
  outages, and manually confirm that outputs are accurate. Recorded verdicts
  certify configured local evidence only.
- Additional real external user trial remains separate: at least 3 authorized
  real workflows and consented feedback after 7 days (see FEEDBACK_TEMPLATE.md).

A successful accelerated run establishes basic behavior, not week-long
durability. Storage uses SQLite and local output; OS power loss, disk failure,
remote heartbeat, hostile writers and actual notification delivery remain
untested. The test duration, counts and success thresholds are trial design
choices, not measured long-term performance or user demand.

## Bounded detached trial controller (0.5.0-dev)

With explicit consent, start a single seven-day local child process that is
detached from the launching terminal. No OS service, auto-restart, login item,
or wake/power configuration is installed.

    python3 scripts/soak_control.py start --confirm-long-run
    python3 scripts/soak_control.py status
    python3 scripts/soak_control.py stop

The controller refuses a second trial while the previous trial is unfinished
or its outcome is uncertain. It reports recent runner activity, not proof of
liveness; its status becomes stale if activity is no longer recorded. Stop
writes a STOP marker; the worker checks it during sleep and between calls,
then exits with an incomplete summary. A running task may take time to return.
It does not signal an arbitrary PID. If the OS/tool environment kills the
process, evidence is retained and the outcome must be reviewed; no automatic
restart is attempted. Normal completion is determined only from summary.json.
Do not treat a recent runner heartbeat as a successful seven-day result.

The actual long run was observed to register 168 slots and verify its first
real Make/Git report, with an independent observer recording completed polls.
The machine may sleep, lose power, or terminate detached work; verify status
later. No result for slots 2–168 is claimed at start.
