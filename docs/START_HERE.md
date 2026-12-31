# Outlory — public beta

Know what actually got done. Local evidence checks and deadline alerts for
automated tasks. This experimental beta is licensed under Apache-2.0. See LICENSE and NOTICE.

## Start in one minute

1. Extract this ZIP to a private folder you own. Use Python 3.11 or 3.13
   on Linux or macOS for the beta. Check the version before starting.
2. Open a terminal in the extracted folder and run:

       python3 outlory.pyz --version
       python3 outlory.pyz demo --directory outlory-demo

   On Windows with Python 3.11, use py -3.11 instead of python3
   (or python if it invokes Python 3.11). Targeted demo, Unicode path,
   redirected JSON and static file checks have Windows coverage. Full
   Windows process supervision, scheduling and permissions are not verified.
   No pip, Git, account or network is required for the portable demo.
3. Open outlory-demo/dashboard.html in your browser. This is a saved
   snapshot based on a synthetic report fixture, not a live external Agent.
   It includes a valid local artifact, a stale artifact, and a missed task.
   Existing directories are never overwritten.

## Read an existing workflow without changing it

Check an existing file in one command, without creating a contract or DB:

    python3 outlory.pyz check-file "/absolute/output-directory/report.md"

The suffix selects Markdown, JSON or generic file by default. The age limit
is 24 hours unless changed with --max-age-seconds. JSON requires generated_at
and an items array, while Markdown uses file mtime and at least two headings;
generic files use mtime and nonempty content. Override using --preset file,
--preset report-json or --preset report-markdown. The result omits path,
filename, file content, digest and exact modification time by default.
If a JSON report fails, check for duplicate fields, non-finite numbers and
invalid time zone offsets. Only share verdicts and reason codes voluntarily.

For a reusable scheduled workflow, create a contract in your own writable directory:

    python3 outlory.pyz init report.json --job my-report --artifact report.md --preset report-markdown --minimum-headings 2 --max-age-seconds 86400

Replace report.md with the exact filename, and choose appropriate heading and
age rules for the report. Then check the actual output directory:

    python3 outlory.pyz audit report.json --root /absolute/output-directory

OBSERVED_PASS means the configured static checks passed. It does not confirm
a task ran, an output changed from a baseline, or a message reached anyone.
The command does not start anything, create a history DB, or change the report.

## Local monitoring and dashboard

The public beta uses a new default local database directory, `.outlory/`.
Existing private prototype histories are not migrated automatically. Use explicit
new database paths for new beta trials and keep earlier data intact.

After configuring a real schedule and independent observer as shown in the
source repository's onboarding guide, the read-only live dashboard is:

    python3 outlory.pyz --db /absolute/monitor.sqlite3 dashboard

Open http://127.0.0.1:8765/ only on the same machine. A restricted environment
might not permit local sockets; export to HTML instead:

    python3 outlory.pyz --db /absolute/monitor.sqlite3 dashboard --export monitor.html

The dashboard does not run scans or send alerts. No cloud account or external
notification service is included. Keep local evidence private. No OS scheduler
or login item is installed. Do not expose the unauthenticated UI remotely.

## File integrity

SHA256SUMS.txt records the SHA-256 hashes of the bundled app, this guide,
the example contract, the optional feedback template, LICENSE and NOTICE. To detect an accidental change on macOS/Linux:

    shasum -a 256 -c SHA256SUMS.txt

If you want to share optional beta feedback, fill in FEEDBACK_TEMPLATE.md;
never send actual report text or private paths. It is not uploaded automatically.

A checksum is not a publisher signature. Only execute an archive you trust.
