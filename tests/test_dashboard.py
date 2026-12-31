"""Read-only dashboard, status accuracy, escaping and HTTP handler checks."""
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from outlory import dashboard, protocol, schedules
from scripts.http_smoke import check_http


class DashboardTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = self.root / "monitor.sqlite3"
        self.spec = {"job": "hourly", "checks": [{"path": "report", "fresh": True}]}

    def test_missing_database_does_not_create_file(self):
        data = dashboard.snapshot(self.db, now=100)
        self.assertEqual(data["state"], "NO_DATABASE")
        self.assertFalse(self.db.exists())
        self.assertIn("No database exists yet", dashboard.render(data))

    def test_read_only_legacy_history(self):
        with sqlite3.connect(self.db) as db:
            db.execute("CREATE TABLE runs (run_id TEXT,job TEXT,finished_at REAL,verdict TEXT,report TEXT)")
            db.execute("INSERT INTO runs VALUES(?,?,?,?,?)", ("a", "legacy", 10, "VERIFIED", "{}"))
        before = self.db.read_bytes()
        data = dashboard.snapshot(self.db, now=100)
        self.assertEqual(data["counts"]["verified"], 1)
        self.assertEqual(data["runs"][0]["job"], "legacy")
        self.assertEqual(self.db.read_bytes(), before)

    def test_unrecognized_database(self):
        with sqlite3.connect(self.db) as db:
            db.execute("CREATE TABLE foreign_data(secret TEXT)")
            db.execute("INSERT INTO foreign_data VALUES ('private-value')")
        data = dashboard.snapshot(self.db, now=100)
        self.assertEqual(data["state"], "UNRECOGNIZED_DATABASE")
        self.assertNotIn("private-value", dashboard.render(data))

    def test_open_deadline_counts_without_scanning_or_mutation(self):
        schedules.create(self.db, "hourly", self.spec, self.root, 110, 10, 3, now=100)
        schedules.claim(self.db, "hourly", now=101)
        (self.root / "report").write_text("new")
        protocol.finish(self.db, "hourly:slot:0001", 0, now=105)
        # Second is missed but not yet scanned; third is still waiting.
        before = self.db.read_bytes()
        data = dashboard.snapshot(self.db, now=121)
        self.assertEqual(data["counts"], {"registered": 3, "open_overdue": 1, "verified": 1, "alerts": 0})
        self.assertEqual([r["status"] for r in data["occurrences"]], ["MISSED_START", "WAITING"])
        self.assertEqual(data["schedules"][0]["closed"], 1)
        self.assertEqual(data["schedules"][0]["next_due"], 130)
        self.assertEqual(self.db.read_bytes(), before)
        self.assertEqual(protocol.alerts(self.db), [])

    def test_failed_receipt_not_verified(self):
        schedules.create(self.db, "hourly", self.spec, self.root, 110, 10, 1, now=100)
        schedules.claim(self.db, "hourly", now=101)
        protocol.finish(self.db, "hourly:slot:0001", 0, now=105)
        data = dashboard.snapshot(self.db, now=106)
        self.assertEqual(data["counts"]["verified"], 0)
        self.assertEqual(data["runs"][0]["verdict"], "FAILED")
        self.assertEqual(data["schedules"][0]["closed"], 1)
        self.assertEqual(data["counts"]["alerts"], 1)

    def test_observed_miss_survives_clock_rollback_in_all_panels(self):
        schedules.create(self.db, "hourly", self.spec, self.root, 110, 10, 3, now=100)
        schedules.claim(self.db, "hourly", now=101)
        protocol.scan(self.db, now=121)
        before = self.db.read_bytes()
        data = dashboard.snapshot(self.db, now=105)
        self.assertEqual(data["counts"]["open_overdue"], 2)
        self.assertEqual([r["status"] for r in data["occurrences"]],
                         ["OVERDUE_RUNNING", "MISSED_START", "WAITING"])
        self.assertEqual(data["schedules"][0]["overdue"], 2)
        self.assertEqual(data["schedules"][0]["next_due"], 130)
        self.assertEqual(self.db.read_bytes(), before)

    def test_legacy_expectations_without_alert_inbox(self):
        with sqlite3.connect(self.db) as db:
            db.execute("CREATE TABLE expectations (occurrence_id TEXT, job TEXT,"
                       "due_at REAL, started_at REAL, finished_at REAL)")
            db.execute("INSERT INTO expectations VALUES ('one', 'hourly', 100, NULL, NULL)")
        self.assertEqual(dashboard.snapshot(self.db, now=100)["counts"]["open_overdue"], 0)
        self.assertEqual(dashboard.snapshot(self.db, now=101)["counts"]["open_overdue"], 1)

    def test_stale_observer_unknown_and_recent(self):
        protocol.heartbeat(self.db, "recent", now=110)
        protocol.heartbeat(self.db, "stale", now=80)
        protocol.heartbeat(self.db, "future", now=130)
        data = dashboard.snapshot(self.db, now=120, max_age=30)
        self.assertEqual({r["consumer"]: r["status"] for r in data["consumers"]},
                         {"recent": "RECENT", "stale": "STALE", "future": "CLOCK_SKEW"})

    def test_escape_untrusted_labels_and_omit_artifact_contents(self):
        # The engine may accept markup in a job name. The dashboard still escapes it.
        spec = {**self.spec, "job": "<script>alert(1)</script>"}
        protocol.expect(self.db, spec, self.root, 110, "one", now=100)
        protocol.begin(self.db, "one", now=101)
        (self.root / "report").write_text("TOP_SECRET_FILE_CONTENT")
        protocol.finish(self.db, "one", 0, now=105)
        markup = dashboard.render(dashboard.snapshot(self.db, now=106))
        self.assertNotIn("<script>", markup)
        self.assertIn("&lt;script&gt;", markup)
        self.assertNotIn("TOP_SECRET_FILE_CONTENT", markup)
        self.assertNotIn(str(self.root), markup)

    def test_export_new_only_and_offline(self):
        target = self.root / "view.html"
        dashboard.export(self.db, target)
        content = target.read_text()
        self.assertIn("Saved snapshot", content)
        self.assertNotIn('src="http', content)
        with self.assertRaises(FileExistsError):
            dashboard.export(self.db, target)
        self.assertEqual(target.read_text(), content)

    def test_export_and_live_differ(self):
        data = dashboard.snapshot(self.db, now=100)
        self.assertIn('href="/">Refresh</a>', dashboard.render(data, live=True))
        self.assertNotIn('href="/">Refresh</a>', dashboard.render(data, live=False))

    @unittest.skipUnless(os.name == "posix", "POSIX file modes")
    def test_export_is_private_by_default_and_rejects_symlinks(self):
        target = self.root / "private.html"
        previous_mask = os.umask(0)
        try:
            dashboard.export(self.db, target)
        finally:
            os.umask(previous_mask)
        self.assertEqual(target.stat().st_mode & 0o777, 0o600)
        link = self.root / "other.html"
        link.symlink_to(self.root / "missing")
        with self.assertRaises(FileExistsError):
            dashboard.export(self.db, link)
        self.assertFalse((self.root / "missing").exists())

    def test_invalid_age_and_port(self):
        for age in (0, -1, True, float("inf")):
            with self.assertRaises(ValueError):
                dashboard.snapshot(self.db, max_age=age)
        for port in (-1, 65536, True):
            with self.assertRaises(ValueError):
                dashboard.create_server(self.db, port)

    def test_handler_host_path_and_errors_without_binding_socket(self):
        # The development sandbox disallows listening sockets. Test the exact
        # handler separately, then use the local OS for full socket smoke tests.
        with patch.object(dashboard, "HTTPServer") as server:
            dashboard.create_server(self.db, 8765)
            args = server.call_args[0]
            self.assertEqual(args[0], ("127.0.0.1", 8765))
            Handler = args[1]
            handler = object.__new__(Handler)
            handler.server = type("Server", (), {"server_port": 8765})()
            handler.path = "/"
            class Headers:
                def __init__(self, values):
                    self.values = values
                def get_all(self, name):
                    return self.values
            outputs = []
            handler._response = lambda *args: outputs.append(args)
            for host in (None, ["evil.test"], ["127.0.0.1:8765", "evil.test"]):
                handler.headers = Headers(host)
                handler.do_GET()
                self.assertEqual(outputs[-1][0], 403)
            handler.headers = Headers(["127.0.0.1:8765"])
            handler.path = "/private"
            handler.do_GET()
            self.assertEqual(outputs[-1][0], 404)
            handler.path = "/"
            handler.do_GET()
            self.assertEqual(outputs[-1][0], 200)
            self.assertIn("No database exists yet", outputs[-1][1])
            for error in (sqlite3.Error, RuntimeError, TypeError, OverflowError):
                with patch.object(dashboard, "snapshot", side_effect=error("secret path")):
                    handler.do_GET()
                self.assertEqual(outputs[-1][0], 503)
                self.assertNotIn("secret path", outputs[-1][1])

    def test_http_security_headers(self):
        with patch.object(dashboard, "HTTPServer") as server:
            dashboard.create_server(self.db)
            Handler = server.call_args[0][1]
            handler = object.__new__(Handler)
            handler.command = "HEAD"
            headers = {}
            handler.send_response = lambda code: None
            handler.send_header = lambda name, val: headers.update({name: val})
            handler.end_headers = lambda: None
            handler._response(200, "hello")
            self.assertEqual(headers["Cache-Control"], "no-store")
            self.assertEqual(headers["X-Frame-Options"], "DENY")
            self.assertIn("default-src 'none'", headers["Content-Security-Policy"])

    def test_smoke_rejects_header_and_response_regressions(self):
        headers = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                   "X-Frame-Options": "DENY", "Content-Security-Policy": "default-src 'none'"}
        replies = [(200, headers, b"Deadline missed"), (403, {}, b""), (404, {}, b""),
                   (200, {}, b""), (501, {}, b"")]

        def run(sequence):
            stream = iter(sequence)
            check_http(lambda *args: next(stream), "127.0.0.1:8765")
            self.assertEqual(list(stream), [])

        run(replies)
        for i, broken in enumerate([(200, {}, b"Deadline missed"), (200, {}, b""),
                                    (200, {}, b""), (403, {}, b""), (200, {}, b"")]):
            with self.subTest(index=i), self.assertRaises(RuntimeError):
                run(replies[:i] + [broken] + replies[i+1:])


if __name__ == "__main__":
    unittest.main()
