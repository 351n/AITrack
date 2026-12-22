from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from aitrack import dashboard as dash
from helpers import Sandbox

UID = "task-aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"


class Panel(TestCase):
    def test_placeholders(self):
        html = (Path(dash.__file__).parent / "data" / "panel.html").read_text(encoding="utf-8-sig")
        for token in ("__DATA__", "__CARDS__", "__DATE__", "__KW__", "__PRICES__", 'id="metric"', 'id="cacheBy"', "loadState()"):
            self.assertIn(token, html)

    def test_cards(self):
        import os, json
        with TemporaryDirectory() as tmp:
            vault = Path(tmp, "Vault")
            tasks = vault/"Brain"/"Tasks"
            tasks.mkdir(parents=True)
            (tasks/f"Karta - {UID}.md").write_text("---\nid: x\nstatus: done\n---\nstatus: todo\n", encoding="utf-8")
            (tasks/"Notatka.md").write_text("---\nstatus: done\n---\n", encoding="utf-8")
            home = Path(tmp, "home")
            home.mkdir()
            (home/"config.toml").write_text(f'[tasks]\nvault = {json.dumps(str(vault))}\n', encoding="utf-8")
            with patch.dict(os.environ, {"AITRACK_HOME": str(home)}):
                result = dash.cards()
        self.assertEqual(result, {UID: {"status": "done", "vault": "Vault", "file": f"Brain/Tasks/Karta - {UID}"}})

    def test_no_vault_means_no_cards(self):
        import os, json
        with TemporaryDirectory() as tmp, patch.dict(os.environ, {"AITRACK_HOME": tmp, "AITRACK_NO_CARDS": "1"}):
            self.assertEqual(dash.cards(), {})


class Server(TestCase):
    def setUp(self):
        from aitrack import server as srv
        self.srv = srv

    def test_commands(self):
        args, writes = self.srv.command({"action": "prices_add", "model": "opencode-go/gpt-x", "source": "https://x",
                                         "rates": ["1", "0,1", "5"], "writes": ["", ""]})
        self.assertEqual((args, writes), (["prices", "add", "opencode-go/gpt-x", "--source=https://x", "--rates", "1", "0.1", "5"], True))
        args, _ = self.srv.command({"action": "tag", "target": "session", "session": "claude:abc", "turn": "t1", "work": ["kod=70"]})
        self.assertEqual(args, ["tag", "--session=claude:abc", "--turn=t1", "--work=kod=70"])
        args, _ = self.srv.command({"action": "assign", "session": "abc", "turn": "t", "tasks": [UID + "=70"], "categories": ["testy"]})
        self.assertEqual(args, ["assign", "--session=abc", "--turn=t", f"--task={UID}=70", "--category=testy"])
        self.assertEqual(self.srv.command({"action": "turns", "session": "abc"}), (["turns", "--session=abc", "--json"], False))

    def test_card_for_a_chat(self):
        body = {"action": "assign_card", "session": "claude:abc", "task": UID}
        base = ["assign", "--session=claude:abc", f"--task={UID}"]
        self.assertEqual(self.srv.command(body), (base + ["--missing"], True))
        self.assertEqual(self.srv.command({**body, "turns": ["t1", "t2"]}), (base + ["--turn=t1", "--turn=t2", "--missing"], True))
        self.assertEqual(self.srv.command({**body, "action": "unassign_card"}), (base + ["--clear"], True))
        for bad in ({"task": "task-x"}, {"turns": "t1"}, {"turns": ["-x"]}, {"turns": ["t"] * 301}):
            with self.assertRaises(self.srv.Invalid, msg=bad):
                self.srv.command({**body, **bad})

    def test_rejects(self):
        bad = [{"action": "prices_add", "model": "--x", "source": "s", "rates": [1, 2, 3]},
               {"action": "prices_add", "model": "m", "source": "s", "rates": [1, 2, 3], "writes": ["1", ""]},
               {"action": "prices_add", "model": "m", "source": "s", "rates": [1, 2, 3], "above": "1000"},
               {"action": "prices_add", "model": "m", "source": "s", "rates": [1, 2, 3], "fill_missing": True},
               {"action": "tag", "target": "task", "task": "task-x", "work": ["kod"]},
               {"action": "tag", "target": "session", "session": "a"},
               {"action": "tag", "target": "session", "session": "a b", "work": ["kod"]},
               {"action": "assign", "session": "a", "turn": "t"},
               {"action": "shell"}]
        for body in bad:
            with self.assertRaises(self.srv.Invalid, msg=body):
                self.srv.command(body)

    def test_access(self):
        import http.client, threading
        from http.server import HTTPServer, BaseHTTPRequestHandler
        server = HTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
        port = server.server_address[1]
        server.RequestHandlerClass = self.srv.handler("secret", port, lambda: None)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        def call(method, path, headers=None, body=None):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            c.request(method, path, body=body, headers=headers or {})
            r = c.getresponse(); r.read(); c.close()
            return r.status
        json_headers = {"Content-Type": "application/json", "X-Token": "secret"}
        self.assertEqual(call("GET", "/"), 403)
        self.assertEqual(call("GET", "/?t=secret", {"Host": "evil.test"}), 403)
        self.assertEqual(call("POST", "/api", {"Content-Type": "application/json"}, '{"action":"prices_list"}'), 403)
        self.assertEqual(call("POST", "/api", {**json_headers, "Origin": "http://evil.test"}, '{"action":"prices_list"}'), 403)
        self.assertEqual(call("POST", "/api", json_headers, '{"action":"shell"}'), 400)
        with patch.object(self.srv, "run", return_value=(True, "ok", "")) as run:
            self.assertEqual(call("POST", "/api", json_headers, '{"action":"prices_list"}'), 200)
        run.assert_called_once_with(["prices", "list"])
        body = '{"action":"tag","target":"task","task":"%s","work":["kod=100"]%s}'
        with patch.object(self.srv, "run", return_value=(True, "", "")) as run:
            self.assertEqual(call("POST", "/api", json_headers, body % (UID, ',"defer":true')), 200)
        self.assertEqual([c.args[0][0] for c in run.call_args_list], ["tag"])  # batch item: no rebuild
        with patch.object(self.srv, "run", return_value=(True, "", "")) as run:
            self.assertEqual(call("POST", "/api", json_headers, body % (UID, "")), 200)
        self.assertEqual([c.args[0][0] for c in run.call_args_list], ["tag", "dashboard"])


class App(Sandbox, TestCase):
    """One app: the report and the editor start together, and only once."""

    def setUp(self):
        super().setUp()
        from aitrack import server as srv
        self.srv = srv

    def test_no_command_and_aliases_open_the_app(self):
        from aitrack import cli
        for argv, passed in (([], []), (["open"], []), (["edit"], []), (["open", "--no-browser"], ["--no-browser"]),
                             (["--no-browser"], ["--no-browser"])):
            with patch.object(self.srv, "main", return_value=0) as main:
                self.assertEqual(cli.main(argv), 0)
            main.assert_called_once_with(passed)

    def test_second_start_reuses_running_app(self):
        import http.client, json, threading
        from http.server import HTTPServer, BaseHTTPRequestHandler
        server = HTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
        port = server.server_address[1]
        server.RequestHandlerClass = self.srv.handler("secret", port, lambda: None)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        c.request("GET", "/ping")
        self.assertEqual(c.getresponse().status, 403)  # no token, no answer
        c.close()
        self.assertIsNone(self.srv.running())  # no marker yet
        self.srv.app_file().parent.mkdir(parents=True, exist_ok=True)
        self.srv.app_file().write_text(json.dumps({"port": port, "token": "wrong"}), encoding="utf-8")
        self.assertIsNone(self.srv.running())
        self.srv.app_file().write_text(json.dumps({"port": port, "token": "secret"}), encoding="utf-8")
        self.assertEqual(self.srv.running(), f"http://127.0.0.1:{port}/?t=secret")
        with patch.object(self.srv, "run") as run, patch.object(self.srv.webbrowser, "open") as browser:
            self.assertEqual(self.srv.main([]), 0)
        run.assert_not_called()  # no rebuild, no second server
        browser.assert_called_once_with(f"http://127.0.0.1:{port}/?t=secret")

    def test_stale_marker_is_replaced_and_removed(self):
        import json
        self.srv.app_file().parent.mkdir(parents=True, exist_ok=True)
        self.srv.app_file().write_text(json.dumps({"port": 1, "token": "old"}), encoding="utf-8")
        seen = {}

        def serve(server):
            seen.update(json.loads(self.srv.app_file().read_text(encoding="utf-8")))

        with patch.object(self.srv, "run", return_value=(True, "", "")), \
                patch.object(self.srv.HTTPServer, "serve_forever", serve), \
                patch.object(self.srv.webbrowser, "open"):
            self.assertEqual(self.srv.main([]), 0)
        self.assertNotEqual(seen.get("token"), "old")
        self.assertFalse(self.srv.app_file().exists())
