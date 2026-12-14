from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from aitrack import dashboard as dash

UID = "task-aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"


class Panel(TestCase):
    def test_placeholders(self):
        html = (Path(dash.__file__).parent / "data" / "panel.html").read_text(encoding="utf-8-sig")
        for token in ("__DATA__", "__CARDS__", "__DATE__", "__KW__", 'id="metric"', 'id="cacheBy"', "loadState()"):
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
        self.assertEqual(self.srv.command({"action": "turns", "session": "abc"}), (["turns", "--session=abc"], False))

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
