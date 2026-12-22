import io
import json
import os
from contextlib import closing, redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from unittest import TestCase

from aitrack import cli, codex, dashboard, db, paths
from helpers import Sandbox

NOW = datetime(2026, 12, 22, 12, tzinfo=timezone.utc)
SINCE = "2026-12-20T00:00:00+00:00"


def usage(n):
    return {"input_tokens": n, "cached_input_tokens": n // 2, "output_tokens": 7, "cache_write_input_tokens": 0,
            "reasoning_output_tokens": 3, "total_tokens": n + 7}


class CodexLogs(Sandbox, TestCase):
    def log(self, name, *entries, session=None, folder="sessions", source="vscode"):
        """entries: (response, turn, tokens, when[, thread])"""
        home = paths.codex_home() / folder
        home.mkdir(parents=True, exist_ok=True)
        lines = [("session_meta", "2026-12-20T08:00:00Z", {"id": name, "session_id": session or name, "source": source})]
        for turn in dict.fromkeys(e[1] for e in entries):
            lines.append(("turn_context", "2026-12-20T08:00:00Z", {"turn_id": turn, "model": "gpt-6.2-sol", "effort": "high", "cwd": "/p"}))
        for response, turn, tokens, when, *thread in entries:
            lines.append(("token_usage_record", when, {"thread_id": thread[0] if thread else name, "session_id": session or name,
                          "turn_id": turn, "response_id": response, "usage": usage(tokens)}))
        lines.insert(1, ("response_item", "2026-12-20T08:00:00Z", {"content": "SECRET"}))
        path = home / f"rollout-{name}.jsonl"
        path.write_text("".join(json.dumps({"timestamp": t, "type": k, "payload": p}) + "\n" for k, t, p in lines), encoding="utf-8")
        return path

    def hook(self, conn, session, turn, tokens):
        u = usage(tokens)
        conn.execute("""INSERT INTO requests(at,session_id,turn_id,model,status,input_tokens,cached_input_tokens,output_tokens)
            VALUES('2026-12-20T09:00:00+00:00',?,?,'gpt-6.2-sol','completed',?,?,?)""",
            (session, turn, u["input_tokens"], u["cached_input_tokens"], u["output_tokens"]))
        conn.commit()

    def open(self, since=SINCE):
        conn = db.connect()
        self.addCleanup(conn.close)
        if since:
            codex.set_boundary(conn, since)
        return conn

    def rows(self, conn):
        return conn.execute("SELECT session_id,turn_id,input_tokens FROM requests ORDER BY id").fetchall()

    def test_no_boundary_imports_nothing(self):
        self.log("a", ("r1", "t1", 100, "2026-12-20T09:00:00Z"))
        conn = self.open(None)
        self.assertEqual(codex.sync(conn, NOW), (0, 0))
        self.assertEqual(self.rows(conn), [])

    def test_boundary_fields_and_idempotence(self):
        self.log("a", ("r0", "t0", 50, "2026-12-19T23:59:59Z"), ("r1", "t1", 100, "2026-12-20T09:00:00.5Z"))
        self.log("child", ("r2", "t2", 200, "2026-12-20T09:01:00Z"), session="a", folder="archived_sessions")
        conn = self.open()
        self.assertEqual(codex.sync(conn, NOW), (2, 0))
        self.assertEqual(self.rows(conn), [("a", "t2", 200), ("a", "t1", 100)][::-1])  # the hook stores the root session
        self.assertEqual(conn.execute("""SELECT at,model,status,cached_input_tokens,output_tokens,reasoning_output_tokens,cwd,effort,
            effort_source FROM requests WHERE turn_id='t1'""").fetchone(),
            ("2026-12-20T09:00:00.500000+00:00", "gpt-6.2-sol", "completed", 50, 7, 3, "/p", "high", "codex-log"))
        self.assertEqual(codex.sync(conn, NOW), (0, 0))
        codex.set_boundary(conn, SINCE)  # forces every file to be read again
        self.assertEqual(codex.sync(conn, NOW), (0, 0))
        self.assertNotIn("SECRET", "\n".join(conn.iterdump()))

    def test_repeats_and_forks_count_once(self):
        first = ("r1", "t1", 100, "2026-12-20T09:00:00Z")
        self.log("a", first, first)
        self.log("fork", (*first, "a"), ("r1", "t1", 100, "2026-12-20T10:00:00Z"), ("r2", "t2", 100, "2026-12-20T10:00:00Z"))
        self.log("late-fork", ("old", "t0", 9, "2026-12-20T10:00:00Z", "parent-before-boundary"))
        conn = self.open()
        self.assertEqual(codex.sync(conn, NOW)[0], 2)

    def test_cut_turn_gets_only_missing_calls(self):
        self.log("a", *[(f"r{i}", "t1", n, f"2026-12-20T09:0{i}:00Z") for i, n in enumerate((100, 100, 100, 200))])
        conn = self.open()
        self.hook(conn, "a", "t1", 100)
        self.hook(conn, "a", "t1", 100)
        self.hook(conn, "a", "other-turn", 200)
        self.assertEqual(codex.sync(conn, NOW)[0], 2)
        self.assertEqual(sorted(n for _, t, n in self.rows(conn) if t == "t1"), [100, 100, 100, 200])

    def test_fresh_calls_wait_for_the_hook(self):
        self.log("a", ("r1", "t1", 100, (NOW - timedelta(minutes=3)).isoformat()))
        conn = self.open()
        self.assertEqual(codex.sync(conn, NOW)[0], 0)
        self.hook(conn, "a", "t1", 100)
        self.assertEqual(codex.sync(conn, NOW + timedelta(hours=1))[0], 0)
        self.assertEqual(len(self.rows(conn)), 1)

    def test_reviewer_and_damaged_entries_are_skipped(self):
        self.log("g", ("r1", "t1", 100, "2026-12-20T09:00:00Z"), source={"subagent": {"other": "guardian"}})
        path = self.log("a", ("r2", "t1", -5, "2026-12-20T09:00:00Z"))
        with path.open("a", encoding="utf-8") as f:
            f.write('{"type":"token_usage_record","payl')
        self.assertEqual(codex.sync(self.open(), NOW), (0, 1))

    def test_growing_file_is_read_again_whatever_its_mtime(self):
        one = ("r1", "t1", 100, "2026-12-20T09:00:00Z")
        stale = datetime(2026, 12, 19, tzinfo=timezone.utc).timestamp()  # Windows can report an old time for an open log
        os.utime(self.log("a", one), (stale, stale))
        conn = self.open()
        self.assertEqual(codex.sync(conn, NOW)[0], 1)
        os.utime(self.log("a", one, ("r2", "t1", 300, "2026-12-20T09:05:00Z")), (stale, stale))
        self.assertEqual(codex.sync(conn, NOW)[0], 1)

    def test_dashboard_and_command(self):
        self.log("a", ("r1", "t1", 100, "2026-12-20T09:00:00Z"))
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                cli.main(["codex-sync"])
            (paths.data_dir() / "config.toml").write_text("[sources]\ncodex = false\n", encoding="utf-8")
            self.assertEqual(cli.main(["codex-sync", "--from", SINCE]), 0)
            conn = self.open(None)
            self.assertIsNone(codex.boundary(conn))
            codex.set_boundary(conn, SINCE)
            dashboard.build(conn)
            self.assertEqual(self.rows(conn), [])
            os.remove(paths.config_file())
            broken = codex.calls
            self.addCleanup(setattr, codex, "calls", broken)
            codex.calls = lambda path: (_ for _ in ()).throw(OSError("locked"))
            dashboard.build(conn)  # a failing import must not stop the report
            self.assertEqual(self.rows(conn), [])
            codex.calls = broken
            dashboard.build(conn)
            self.assertEqual(len(self.rows(conn)), 1)
            self.assertEqual(cli.main(["codex-sync", "--from", SINCE]), 0)
        self.assertIn("added 0", out.getvalue())


class Migration(Sandbox, TestCase):
    def test_schema_1_keeps_data_and_leaves_a_backup(self):
        with closing(db.connect()) as conn:
            for table in ("codex_ids", "codex_files", "codex_since"):
                conn.execute(f"DROP TABLE {table}")
            conn.execute("INSERT INTO requests(at,session_id,turn_id,model,status) VALUES('2026-12-01T00:00:00+00:00','a','b','m','completed')")
            conn.execute("PRAGMA user_version = 1")
            conn.commit()
        with closing(db.connect()) as conn:
            self.assertEqual(db.version(conn), db.LATEST)
            self.assertEqual(conn.execute("SELECT count(*) FROM requests").fetchone()[0], 1)
            self.assertIsNone(codex.boundary(conn))
        self.assertTrue(list((paths.data_dir() / "backups").glob("usage-v1-*.sqlite3")))
