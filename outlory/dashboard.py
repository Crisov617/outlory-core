"""Read-only, loopback-only local observation dashboard; no dependencies."""
from __future__ import annotations

import html
import math
import os
import sqlite3
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from . import __version__

LIMIT = 20


def snapshot(path, now=None, max_age=30):
    """A single read-only SQLite snapshot. Never create or alter the database."""
    current = time.time() if now is None else now
    if type(max_age) not in (int, float) or not math.isfinite(max_age) or max_age <= 0:
        raise ValueError("observer age must be positive and finite")
    if type(current) not in (int, float) or not math.isfinite(current):
        raise ValueError("invalid observation time")
    result = {"observed_at": current, "state": "NO_DATABASE", "counts": {
        "registered": 0, "open_overdue": 0, "verified": 0, "alerts": 0},
        "schedules": [], "occurrences": [], "runs": [], "alerts": [], "consumers": [],
        "observer_max_age": max_age}
    path = Path(path).resolve()
    if not path.is_file():
        return result
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=2)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not tables.intersection({"runs", "expectations"}):
            result["state"] = "UNRECOGNIZED_DATABASE"
            return result
        result["state"] = "READ_ONLY"
        def rows(sql, args=()):
            return [dict(r) for r in db.execute(sql, args)]
        counts = result["counts"]
        if "runs" in tables:
            counts["verified"] = db.execute("SELECT COUNT(*) FROM runs WHERE verdict='VERIFIED'").fetchone()[0]
            result["runs"] = rows("""SELECT job,finished_at,verdict FROM runs
                                     ORDER BY finished_at DESC,rowid DESC LIMIT ?""", (LIMIT,))
        if "expectations" in tables:
            # A backward clock step must not undo an observed deadline miss.
            # Legacy databases may have expectations but no alert table.
            missed = """EXISTS (SELECT 1 FROM alerts a WHERE a.occurrence_id=e.occurrence_id
                         AND a.kind='DEADLINE_MISSED')""" if "alerts" in tables else "0"
            observed = f"""WITH observed AS (
                SELECT e.occurrence_id,e.job,e.due_at,e.started_at,e.finished_at,
                    (e.due_at < ? OR {missed}) AS overdue
                FROM expectations e) """
            counts["registered"] = db.execute("SELECT COUNT(*) FROM expectations").fetchone()[0]
            counts["open_overdue"] = db.execute(observed + """SELECT COUNT(*) FROM observed
                WHERE finished_at IS NULL AND overdue""", (current,)).fetchone()[0]
            result["occurrences"] = rows(observed + """SELECT occurrence_id,job,due_at,started_at,
                CASE WHEN overdue AND started_at IS NULL THEN 'MISSED_START'
                     WHEN overdue THEN 'OVERDUE_RUNNING'
                     WHEN started_at IS NULL THEN 'WAITING' ELSE 'RUNNING' END AS status
                FROM observed WHERE finished_at IS NULL
                ORDER BY due_at, occurrence_id LIMIT ?""", (current, LIMIT))
        if {"schedules", "schedule_slots", "expectations"}.issubset(tables):
            result["schedules"] = rows(observed + """SELECT s.schedule_id,s.job,s.count,
                  SUM(CASE WHEN e.finished_at IS NOT NULL THEN 1 ELSE 0 END) AS closed,
                  SUM(CASE WHEN e.finished_at IS NULL AND e.overdue THEN 1 ELSE 0 END) AS overdue,
                  MIN(CASE WHEN e.finished_at IS NULL AND NOT e.overdue THEN e.due_at END) AS next_due
                FROM schedules s JOIN schedule_slots sl ON sl.schedule_id=s.schedule_id
                JOIN observed e ON e.occurrence_id=sl.occurrence_id
                GROUP BY s.schedule_id ORDER BY s.registered_at DESC,s.schedule_id LIMIT ?""",
                (current, LIMIT))
        if {"alerts", "expectations"}.issubset(tables):
            counts["alerts"] = db.execute("SELECT COUNT(*) FROM alerts").fetchone()[0]
            result["alerts"] = rows("""SELECT a.alert_id,a.occurrence_id,e.job,a.kind,a.created_at,a.detail
                FROM alerts a JOIN expectations e USING(occurrence_id)
                ORDER BY a.alert_id DESC LIMIT ?""", (LIMIT,))
        if "alert_consumers" in tables:
            result["consumers"] = rows("""SELECT consumer,last_alert_id,last_poll_at
                FROM alert_consumers ORDER BY consumer LIMIT ?""", (LIMIT,))
            for row in result["consumers"]:
                last = row["last_poll_at"]
                age = None if last is None else current - last
                row["status"] = ("NEVER_SEEN" if age is None else "CLOCK_SKEW" if age < 0
                                 else "RECENT" if age <= max_age else "STALE")
        return result
    finally:
        db.close()


def esc(value):
    return html.escape(str(value if value is not None else "—"), quote=True)


def stamp(value):
    if value is None:
        return "—"
    try:
        return datetime.fromtimestamp(value, timezone.utc).strftime("%b %d, %H:%M:%S")
    except (ValueError, OSError, OverflowError, TypeError):
        return "Invalid time"


LABELS = {"VERIFIED": "Verified", "VERIFIED_LATE": "Verified late", "WAITING": "Waiting",
          "RUNNING": "Running", "MISSED_START": "Missed start", "OVERDUE_RUNNING": "Overdue",
          "FAILED": "Failed", "UNKNOWN": "Unknown", "ABANDONED": "Abandoned",
          "EXIT_ERROR": "Exit error", "TIMED_OUT": "Timed out", "START_ERROR": "Start error",
          "RECENT": "Recent poll", "STALE": "Stale poll", "NEVER_SEEN": "No poll",
          "CLOCK_SKEW": "Clock skew", "DEADLINE_MISSED": "Deadline missed",
          "OUTCOME_NOT_VERIFIED": "Outcome not verified", "LATE_VERIFIED": "Late verification"}


def pill(value):
    color = ("good" if value in ("VERIFIED", "RECENT") else "neutral" if value == "WAITING"
             else "running" if value == "RUNNING" else "warn" if value in (
                 "UNKNOWN", "VERIFIED_LATE", "NEVER_SEEN", "CLOCK_SKEW", "STALE") else "bad")
    return f'<span class="pill {color}">{esc(LABELS.get(value, value))}</span>'


CSS = """
:root{color-scheme:light;--bg:#f5f6f8;--paper:#fff;--text:#202731;--muted:#687380;--line:#e1e5e9;--accent:#146f62}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}
header{background:#fff;border-bottom:1px solid var(--line)}.header-inner{max-width:1280px;margin:auto;padding:17px 32px;display:flex;align-items:center;justify-content:space-between;gap:18px}
.brand{display:flex;align-items:center;gap:10px;font-weight:700;font-size:16px;letter-spacing:-.4px}.mark{display:inline-block;width:24px;height:24px;background:#146f62;border-radius:7px;position:relative}.mark:after{content:"";position:absolute;left:7px;top:5px;width:7px;height:10px;border:solid white;border-width:0 2px 2px 0;transform:rotate(40deg)}
nav{display:flex;gap:24px;flex-wrap:wrap}nav a{color:var(--muted);text-decoration:none;font-size:13px;font-weight:550}nav a:hover{color:var(--accent)}
.local{font-size:12px;color:var(--accent);white-space:nowrap;display:flex;align-items:center;gap:6px}.local:before{content:"";width:7px;height:7px;background:var(--accent);border-radius:50%}
main{max-width:1280px;margin:0 auto;padding:32px}.hero{display:flex;align-items:end;justify-content:space-between;gap:18px;margin-bottom:22px}h1{font-size:28px;line-height:1.2;letter-spacing:-.85px;margin:0 0 5px;font-weight:680}p{margin:0;color:var(--muted)}.meta{font-size:12px;color:var(--muted)}.actions{display:flex;align-items:center;gap:14px;flex-wrap:wrap}.button{display:inline-block;border:1px solid #d4dbe0;background:white;color:var(--text);padding:8px 13px;border-radius:7px;text-decoration:none;font-weight:600;white-space:nowrap}.button:hover{border-color:var(--accent)}
.metrics{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin-bottom:18px}.metric,.panel{background:var(--paper);border:1px solid var(--line);border-radius:10px}.metric{padding:17px 18px}.metric-label{color:var(--muted);font-size:13px;font-weight:550}.metric-value{font-size:29px;font-weight:665;letter-spacing:-1px;font-variant-numeric:tabular-nums;margin-top:3px}.negative{color:#b33a35}
.notice{padding:12px 16px;background:#fff8e9;border:1px solid #eddbab;border-radius:8px;margin-bottom:16px;color:#735c22}
.layout{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,360px);gap:16px;align-items:start}.stack{display:grid;gap:16px;min-width:0}.panel{min-width:0;padding:0;overflow:hidden}
.panel-head{padding:15px 17px 13px;display:flex;align-items:center;justify-content:space-between;gap:12px;border-bottom:1px solid var(--line)}h2{font-size:15px;font-weight:675;letter-spacing:-.15px;margin:0}.table-wrap{overflow-x:auto}table{width:100%;border-collapse:collapse;text-align:left;white-space:nowrap}th{font-size:11px;letter-spacing:.025em;text-transform:uppercase;color:#78818d;background:#fafbfc;font-weight:650}td,th{padding:11px 15px;border-bottom:1px solid #eef0f2;vertical-align:middle}tr:last-child td{border-bottom:none}td{font-variant-numeric:tabular-nums;font-size:12.5px}.name{font-weight:620;color:var(--text);max-width:250px;overflow:hidden;text-overflow:ellipsis}.sub{font-size:11px;color:var(--muted);font-weight:400;max-width:250px;overflow:hidden;text-overflow:ellipsis}
.pill{display:inline-flex;font-size:11px;font-weight:620;line-height:1.4;padding:4px 7px;border-radius:5px;white-space:nowrap}.good{background:#e5f3e9;color:#23643e}.warn{background:#fdf0d2;color:#845c14}.bad{background:#fbe7e5;color:#a53430}.neutral{background:#edf0f3;color:#667181}.running{background:#e8effc;color:#345da7}
.empty{padding:20px 17px;color:var(--muted);font-size:13px}.alerts{list-style:none;margin:0;padding:0}.alerts li{padding:13px 17px;border-bottom:1px solid #eef0f2}.alerts li:last-child{border-bottom:none}.alert-head{display:flex;align-items:center;justify-content:space-between;gap:8px}.alert-job{font-size:13px;font-weight:650;overflow-wrap:anywhere}.alert-desc{font-size:12px;color:var(--muted);margin-top:4px;overflow-wrap:anywhere}.observer{padding:13px 17px;border-bottom:1px solid #eef0f2}.observer:last-child{border-bottom:none}.observer .meta{margin-top:4px}.foot{margin-top:22px;color:var(--muted);font-size:12px}
@media(max-width:900px){.layout{grid-template-columns:1fr}.metrics{grid-template-columns:repeat(2,minmax(0,1fr))}.header-inner{padding:15px 20px}main{padding:23px 20px}nav{display:none}}@media(max-width:520px){.hero{align-items:start;flex-direction:column}.metric{padding:12px}.metric-value{font-size:25px}.header-inner{padding:12px 16px}main{padding:18px 14px}.local{font-size:11px}}
"""


def render(data, live=False):
    counts = data["counts"]
    stats = []
    for label, key in (("Registered occurrences", "registered"), ("Overdue open", "open_overdue"),
                       ("Verified receipts", "verified"), ("Persisted alerts", "alerts")):
        neg = " negative" if key == "open_overdue" and counts[key] else ""
        stats.append(f'<div class="metric"><div class="metric-label">{esc(label)}</div>'
                     f'<div class="metric-value{neg}">{counts[key]:,}</div></div>')

    def table(title, anchor, headers, body, empty):
        content = ('<div class="table-wrap"><table><thead><tr>' +
                   "".join(f"<th>{esc(h)}</th>" for h in headers) +
                   "</tr></thead><tbody>" + "".join(body) + "</tbody></table></div>"
                   if body else f'<div class="empty">{esc(empty)}</div>')
        return f'<section class="panel" id="{anchor}"><div class="panel-head"><h2>{esc(title)}</h2></div>{content}</section>'

    plans = []
    for r in data["schedules"]:
        plans.append(f'<tr><td><div class="name">{esc(r["job"])}</div><div class="sub">{esc(r["schedule_id"])}</div></td>'
                     f'<td>{esc(r["closed"])} / {esc(r["count"])}</td><td>{esc(r["overdue"])}</td>'
                     f'<td>{esc(stamp(r["next_due"]))}</td></tr>')
    open_rows = [f'<tr><td><div class="name">{esc(r["job"])}</div><div class="sub">{esc(r["occurrence_id"])}</div></td>'
                 f'<td>{pill(r["status"])}</td><td>{esc(stamp(r["due_at"]))}</td></tr>'
                 for r in data["occurrences"]]
    runs = [f'<tr><td class="name">{esc(r["job"])}</td><td>{pill(r["verdict"])}</td>'
            f'<td>{esc(stamp(r["finished_at"]))}</td></tr>' for r in data["runs"]]
    alerts = []
    for r in data["alerts"]:
        alerts.append(f'<li><div class="alert-head"><div class="alert-job">{esc(r["job"])}</div>'
                      f'{pill(r["kind"])}</div><div class="alert-desc">{esc(LABELS.get(r["detail"], r["detail"]))}'
                      f' · {esc(stamp(r["created_at"]))} UTC</div><div class="sub">{esc(r["occurrence_id"])}</div></li>')
    consumers = []
    for r in data["consumers"]:
        consumers.append(f'<div class="observer"><div class="alert-head"><div class="alert-job">{esc(r["consumer"])}</div>'
                         f'{pill(r["status"])}</div><div class="meta">Last completed poll: {esc(stamp(r["last_poll_at"]))} UTC'
                         f' · cursor #{esc(r["last_alert_id"])}</div></div>')
    alert_body = ('<ul class="alerts">' + "".join(alerts) + "</ul>" if alerts
                  else '<div class="empty">No persisted alerts.</div>')
    consumer_body = ("".join(consumers) if consumers else
                     '<div class="empty">No named observer has completed a poll.</div>')
    notice = {"NO_DATABASE": "No database exists yet. Run a task or register a plan to create local evidence.",
              "UNRECOGNIZED_DATABASE": "The selected database does not contain Outlory tables."}.get(data["state"])
    warning = f'<div class="notice">{esc(notice)}</div>' if notice else ""
    refresh = '<a class="button" href="/">Refresh</a>' if live else '<span class="meta">Saved snapshot</span>'
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<meta name="referrer" content="no-referrer"><title>Outlory · Task monitor</title>'
            f'<style>{CSS}</style></head><body><header><div class="header-inner">'
            '<div class="brand"><span class="mark" aria-hidden="true"></span>Outlory</div>'
            '<nav aria-label="Sections"><a href="#plans">Plans</a><a href="#open">Open tasks</a>'
            '<a href="#runs">Receipts</a><a href="#alerts">Alerts</a></nav>'
            '<div class="local">Local · Read only</div></div></header><main>'
            f'<div class="hero"><div><h1>Task monitor</h1><p>Local execution evidence and deadline status.</p></div>'
            f'<div class="actions"><span class="meta">As of {esc(stamp(data["observed_at"]))} UTC</span>{refresh}</div></div>'
            f'{warning}<div class="metrics">{"".join(stats)}</div><div class="layout"><div class="stack">'
            + table("Recurring plans", "plans", ["Plan", "Closed", "Overdue", "Next deadline (UTC)"], plans, "No recurring plans registered.")
            + table("Open occurrences", "open", ["Task", "State", "Deadline (UTC)"], open_rows, "No unfinished occurrences.")
            + table("Recent receipts", "runs", ["Task", "Verdict", "Finished (UTC)"], runs, "No local receipts yet.")
            + f'</div><aside class="stack"><section class="panel" id="alerts"><div class="panel-head"><h2>Alert inbox</h2>'
              f'<span class="meta">Latest {LIMIT}</span></div>{alert_body}</section>'
              f'<section class="panel"><div class="panel-head"><h2>Observers</h2><span class="meta">{data["observer_max_age"]:g}s threshold</span></div>'
              f'{consumer_body}</section></aside></div>'
              f'<div class="foot">Outlory {esc(__version__)} · Up to {LIMIT} records per section. Closed does not mean verified. '
              'Recent poll is not proof of liveness or delivery. This dashboard does not run scans or send alerts.</div></main></body></html>')


def create_server(path, port=8765, max_age=30):
    if type(port) is not int or not 0 <= port <= 65535:
        raise ValueError("port must be 0–65535")
    if type(max_age) not in (int, float) or not math.isfinite(max_age) or max_age <= 0:
        raise ValueError("observer age must be positive and finite")

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(3)

        def log_message(self, fmt, *args):
            # No request paths, metadata or query strings in logs.
            pass

        def _response(self, code, body, content_type="text/plain; charset=utf-8"):
            raw = body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(raw)

        def do_GET(self):
            port = self.server.server_port
            if self.headers.get_all("Host") != [f"127.0.0.1:{port}"]:
                self._response(403, "Loopback Host required.")
                return
            if self.path != "/":
                self._response(404, "Not found.")
                return
            try:
                body = render(snapshot(path, max_age=max_age), live=True)
            except (OSError, ValueError, sqlite3.Error, RuntimeError, TypeError, OverflowError):
                self._response(503, "The local database could not be read. Try again later.")
                return
            self._response(200, body, "text/html; charset=utf-8")

        do_HEAD = do_GET

    return HTTPServer(("127.0.0.1", port), Handler)


def serve(path, port=8765, max_age=30):
    with create_server(path, port, max_age) as server:
        print(f"Read-only local dashboard: http://127.0.0.1:{server.server_port}/", flush=True)
        server.serve_forever(poll_interval=.25)


def export(path, destination, max_age=30):
    """Explicit snapshot; never overwrite an existing file."""
    body = render(snapshot(path, max_age=max_age))
    # The page contains job names, occurrence IDs and schedule metadata.
    with open(Path(destination), "x", encoding="utf-8",
              opener=lambda name, flags: os.open(name, flags, 0o600)) as file:
        file.write(body)
    return destination
