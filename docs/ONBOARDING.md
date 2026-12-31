# Start using the local prototype

## A five-minute installation target (not a measured median)

1. Unpack the reviewed source archive or clone the eventual approved public
   repository. Python 3.11 or 3.13 is recommended for pilot use; no pip install required.
2. From that project directory, run:

       python3 -m outlory demo

   Run this from the source root. It executes a synthetic local task and two
   intentional faults, creating a new directory with an offline dashboard.
   For a deeper project regression pilot, run python3 scripts/quickstart.py.
3. Open the HTML file in your browser. It is an offline snapshot; check the
   displayed observation time. Run the dashboard command to read a live DB
   if the platform permits listening sockets.

The source archive must be trusted. This prototype runs user-owned commands
without a sandbox. It never sends the report body to a hosted service by default.

## First-use static check

    python3 /absolute/outlory.pyz check-file "/absolute/output/report.md"

Select the real cadence with --max-age-seconds. This command is read-only,
emits minimal verdict/reason metadata, and never creates a contract or
verified task receipt. It cannot show that a workflow ran, or that a report
was delivered. JSON uses embedded generated_at; generic and Markdown
checks use file mtime.

## Connect your own recurring file-producing task

Use a separate folder owned by you that contains the report output and contract,
and a DB whose absolute path is shared by both worker and observer. Build the
offline archive once:

    python3 scripts/build_zipapp.py

From your task folder (replace the /absolute/... paths with trusted local paths):

    python3 /absolute/outlory.pyz --db /absolute/monitor.sqlite3 init task.json --job daily-report --artifact report.json --preset report-json --minimum-items 1
    python3 /absolute/outlory.pyz --db /absolute/monitor.sqlite3 schedule-create task.json --id daily --first-due-at 2027-01-02T09:00:00-08:00 --every-seconds 86400 --count 7

Use an actual future deadline. The cadence is fixed elapsed seconds; account
for the timezone and DST. Have your existing scheduler run the following
trusted command in the active window:

    python3 /absolute/outlory.pyz --db /absolute/monitor.sqlite3 schedule-run daily -- python3 /absolute/make_report.py

In a separate terminal:

    python3 /absolute/outlory.pyz --db /absolute/monitor.sqlite3 watch --consumer local --interval 5

A plan must be registered before a worker is launched. Do not register inside
the worker. See SCHEDULES.md for detailed setup, renewal and recovery. If using
an external Agent, identify a safe file-producing step and wrap its existing
noninteractive entrypoint; do not share credentials or change a live workflow
without permission. No provider-specific n8n/OpenClaw connector is implemented.

## Dashboard

    python3 /absolute/outlory.pyz --db /absolute/monitor.sqlite3 dashboard
    python3 /absolute/outlory.pyz --db /absolute/monitor.sqlite3 dashboard --export monitor.html

The CLI validates local artifacts, the observer scans for deadlines, and the
dashboard reads evidence only. These three roles are separate. A dashboard or
recent poll is not a notification or proof of task delivery. The dashboard uses
a read-only DB connection, no remote assets, no credentials and no mutations;
it binds to loopback and rejects other Host values. It is not authenticated.
Never expose it on a public interface or reverse proxy.

## Troubleshooting

- No DB: run a task or register a plan.
- Open overdue and no inbox entry: the observer may not have scanned yet.
  Start/inspect watch independently; the dashboard never writes alerts.
- Failed task with exit code zero: inspect receipt using history or status.
- PREVIOUS_UNFINISHED: check the original command and detached descendants;
  only abandon after confirming they stopped.
- Local bind denied: export offline HTML, or run the CLI in your own terminal
  where loopback is permitted. Do not bypass an organization policy.
- No external notification: it is not implemented. The inbox/stdout are local.

## Reproduce the bounded workflow and live HTTP checks

    python3 scripts/ci_observer_pilot.py
    python3 scripts/http_smoke.py

The first runs the repository regression suite in two prospective slots and
checks independent alerts for intentional missing/stale tasks. The second
uses real loopback HTTP requests and requires a host permitting local sockets.
A denied socket fails the environment check. Use normal Python mode for
the optional pilot scripts. They refuse to run with assertions disabled.
The HTTP check runs in both normal and optimized mode.
