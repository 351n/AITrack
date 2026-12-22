import json
import sqlite3
import zipfile
from contextlib import closing
from unittest import TestCase

from aitrack import core, dashboard, db, paths, rates, transfer
from helpers import Sandbox


def add_request(conn, model="claude-sonnet-5-5", at="2026-12-14T10:00:00+00:00", sid="s1", tid="t1"):
    conn.execute("""INSERT INTO requests(at,session_id,turn_id,model,status,input_tokens,cached_input_tokens,
        output_tokens,cache_write_input_tokens,reasoning_output_tokens,cwd,effort,effort_source)
        VALUES(?,?,?,?, 'completed',1000,200,50,0,0,'/p','low','test')""", (at, sid, tid, model))


class Schema(Sandbox, TestCase):
    def test_fresh_database_is_current_and_priced(self):
        with closing(db.connect()) as conn:
            self.assertEqual(db.version(conn), db.LATEST)
            self.assertGreater(conn.execute("SELECT count(*) FROM price_versions").fetchone()[0], 10)

    def test_legacy_database_is_upgraded_with_backup(self):
        (self.root / "data").mkdir()
        old = sqlite3.connect(self.root / "data" / "usage.sqlite3")
        old.execute("CREATE TABLE requests(id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT, session_id TEXT, turn_id TEXT, model TEXT,"
                    "status TEXT, input_tokens INTEGER, cached_input_tokens INTEGER, output_tokens INTEGER,"
                    "cache_write_input_tokens INTEGER, reasoning_output_tokens INTEGER, cwd TEXT)")
        old.execute("INSERT INTO requests(at,session_id,turn_id,model,status,input_tokens,cached_input_tokens,output_tokens) "
                    "VALUES('2026-12-01T00:00:00+00:00','a','b','gpt-6.2-sol','completed',10,0,5)")
        old.commit()
        old.close()
        with closing(db.connect()) as conn:
            self.assertEqual(db.version(conn), db.LATEST)
            self.assertEqual(conn.execute("SELECT count(*) FROM requests").fetchone()[0], 1)
        self.assertTrue(list((self.root / "data" / "backups").glob("usage-v0-*.sqlite3")))

    def test_newer_schema_is_refused(self):
        (self.root / "data").mkdir()
        conn = sqlite3.connect(self.root / "data" / "usage.sqlite3")
        conn.execute(f"PRAGMA user_version = {db.LATEST + 1}")
        conn.close()
        with self.assertRaises(RuntimeError):
            db.connect()


class Catalog(Sandbox, TestCase):
    def test_price_table_data(self):
        with closing(db.connect()) as conn:
            conn.execute("INSERT INTO price_versions VALUES('m','0001-01-01','mine','1','0.1','5',100,'2','0.2','9')")
            conn.execute("INSERT INTO write_rates VALUES('m','0001-01-01','1.25','2')")
            row, = [r for r in rates.versions(conn) if r["model"] == "m"]
        self.assertEqual(row, {"model": "m", "since": None, "source": "mine", "rates": ["1", "0.1", "5"], "writes": ["1.25", "2"],
                               "above": 100, "long": ["2", "0.2", "9"], "long_writes": None})

    def test_update_never_reprices_history(self):
        with closing(db.connect()) as conn:
            for table in ("price_versions", "write_rates", "long_write_rates"):
                conn.execute(f"DELETE FROM {table} WHERE model='claude-sonnet-5-5'")
            conn.execute("INSERT INTO price_versions VALUES('claude-sonnet-5-5','2026-09-01T00:00:00+00:00','mine','9','9','9',NULL,NULL,NULL,NULL)")
            add_request(conn, at="2026-10-01T00:00:00+00:00")
            conn.commit()
            before = rates.Book(conn).lookup("claude-sonnet-5-5", "2026-10-01T00:00:00+00:00")
            added, skipped = rates.sync_catalog(conn)
            after = rates.Book(conn).lookup("claude-sonnet-5-5", "2026-10-01T00:00:00+00:00")
        self.assertEqual(before, after)
        self.assertIn("claude-sonnet-5-5", skipped)


class Flow(Sandbox, TestCase):
    def test_hook_to_dashboard(self):
        payload = {"hook_event_name": "PostModelRequest", "session_id": "sess", "turn_id": "turn", "model": "gpt-6.2-sol",
                   "status": "completed", "cwd": "/p", "token_usage": {"input_tokens": 1000, "cached_input_tokens": 400, "output_tokens": 100}}
        import io, sys
        from unittest.mock import patch
        with patch.object(sys, "stdin", io.StringIO(json.dumps(payload))):
            core.run_hook()
        with closing(db.connect()) as conn:
            dashboard.build(conn, sync=False)
        html = (paths.data_dir() / "dashboard.html").read_text(encoding="utf-8")
        self.assertIn("gpt-6.2-sol", html)
        self.assertNotIn("__DATA__", html)
        self.assertNotIn("__KW__", html)

    def test_export_import_roundtrip(self):
        with closing(db.connect()) as conn:
            add_request(conn)
            conn.commit()
        archive = transfer.export(self.root)
        with zipfile.ZipFile(archive) as z:
            self.assertEqual(set(z.namelist()), {"usage.sqlite3", "manifest.json"})
        (paths.data_dir() / "usage.sqlite3").unlink()
        transfer.import_(archive)
        with closing(db.connect()) as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM requests").fetchone()[0], 1)
        with self.assertRaises(ValueError):
            transfer.import_(archive)  # refuses to overwrite without --replace

    def test_demo_and_doctor(self):
        from aitrack import demo, doctor
        page = demo.build(days=10)
        self.assertTrue(page.endswith("dashboard.html"))
        self.assertEqual(doctor.run(), 0)
