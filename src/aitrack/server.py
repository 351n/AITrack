"""Local editor for the token tracker dashboard.

Serves dashboard.html on 127.0.0.1 with a per-run token and turns editor requests into
existing aitrack commands (prices add, tag, assign, turns). Validation and writes stay in
the CLI. Nothing here reads conversation content.
"""
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs
import hmac
import json
import re
import secrets
import subprocess
import sys
import threading
import webbrowser

from . import paths

TASK = re.compile(r"task-[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}")
ID = re.compile(r"[\w:.-]{1,160}")
MODEL = re.compile(r"[\w:./-]{1,160}")
LABEL = re.compile(r"[\w.-]{1,60}(=\d{1,6})?")
NUMBER = re.compile(r"\d{1,6}(\.\d{1,8})?")
STAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?([+-]\d{2}:\d{2}|Z)")


class Invalid(ValueError):
    pass


def text(value, limit, name, pattern=None):
    if not isinstance(value, str) or not value.strip() or len(value) > limit or not value.isprintable():
        raise Invalid(f"Nieprawidłowe pole: {name}")
    value = value.strip()
    if value.startswith("-") or (pattern and not pattern.fullmatch(value)):
        raise Invalid(f"Nieprawidłowe pole: {name}")
    return value


def optional(body, key, limit, pattern=None):
    value = body.get(key)
    return None if value in (None, "") else text(value, limit, key, pattern)


NAMES = {"rates": "stawki", "writes": "zapis cache", "long": "stawki powyżej progu",
         "long_writes": "zapis cache powyżej progu"}


def numbers(body, key, count, required=False):
    value = body.get(key)
    label = NAMES.get(key, key)
    if value in (None, "", []) or (isinstance(value, list) and all(v in (None, "") for v in value)):
        if required:
            raise Invalid(f"Uzupełnij pole: {label}")
        return None
    if not isinstance(value, list) or len(value) != count or any(v in (None, "") for v in value):
        raise Invalid(f"Pole {label}: podaj wszystkie {count} wartości albo żadnej")
    return [text(str(v).replace(",", "."), 20, label, NUMBER) for v in value]


def labels(body, key, pattern=LABEL):
    value = body.get(key) or []
    if not isinstance(value, list) or len(value) > 30:
        raise Invalid(f"Nieprawidłowe pole: {key}")
    return [text(v, 80, key, pattern) for v in value if v not in (None, "")]


def command(body):
    """Map one editor request to aitrack arguments. Returns (args, writes)."""
    action = body.get("action")
    if action == "prices_list":
        return ["prices", "list"], False
    if action == "prices_missing":
        return ["prices", "missing"], False
    if action == "turns":
        return ["turns", "--session=" + text(body.get("session"), 160, "session", ID)], False
    if action == "prices_add":
        args = ["prices", "add", text(body.get("model"), 120, "model", MODEL),
                "--source=" + text(body.get("source"), 500, "source")]
        since = optional(body, "since", 40, STAMP)
        if since:
            args.append("--from=" + since)
        args += ["--rates", *numbers(body, "rates", 3, True)]
        for key, flag, count in (("writes", "--writes", 2), ("long", "--long", 3), ("long_writes", "--long-writes", 2)):
            values = numbers(body, key, count)
            if values:
                args += [flag, *values]
        above = optional(body, "above", 9, re.compile(r"\d{1,9}"))
        if bool(above) != bool(numbers(body, "long", 3)):
            raise Invalid("Próg i taryfa powyżej progu muszą być podane razem")
        if above:
            args.append("--above=" + above)
        if body.get("fill_missing") is True:
            if not since:
                raise Invalid("Uzupełnianie braków wymaga daty od")
            args.append("--fill-missing")
        return args, True
    if action == "tag":
        if body.get("target") == "task":
            args = ["tag", "--task=" + text(body.get("task"), 60, "task", TASK)]
        else:
            args = ["tag", "--session=" + text(body.get("session"), 160, "session", ID)]
            turn = optional(body, "turn", 160, ID)
            if turn:
                args.append("--turn=" + turn)
        if body.get("clear") is True:
            return args + ["--clear"], True
        milestone = optional(body, "milestone", 160)
        extra = (["--milestone=" + milestone] if milestone else []) + ["--work=" + w for w in labels(body, "work")]
        if not extra:
            raise Invalid("Podaj kategorie lub milestone")
        return args + extra, True
    if action == "assign":
        args = ["assign", "--session=" + text(body.get("session"), 160, "session", ID),
                "--turn=" + text(body.get("turn"), 160, "turn", ID)]
        tasks = labels(body, "tasks", re.compile(TASK.pattern + r"(=\d{1,6})?"))
        categories = labels(body, "categories")
        if not tasks and not categories:
            raise Invalid("Podaj kartę lub kategorię")
        return args + ["--task=" + t for t in tasks] + ["--category=" + c for c in categories], True
    raise Invalid("Nieznana akcja")


def run(args):
    paths.data_dir().mkdir(parents=True, exist_ok=True)
    proc = subprocess.run([sys.executable, "-X", "utf8", "-m", "aitrack", *args], cwd=paths.data_dir(), capture_output=True,
                          text=True, encoding="utf-8", errors="replace", timeout=300)
    return proc.returncode == 0, proc.stdout.strip(), proc.stderr.strip()


def turns(out):
    result = []
    for line in out.splitlines():
        parts = line.split(" ", 4)
        if len(parts) >= 4:
            result.append({"at": parts[0], "session": parts[1], "turn": parts[2], "source": parts[3],
                           "now": parts[4] if len(parts) > 4 else ""})
    return result


def page(token):
    html = (paths.data_dir() / "dashboard.html").read_text(encoding="utf-8")
    html = html.replace("default-src 'none';", "default-src 'none'; connect-src 'self';", 1)
    return html.replace("const EDITOR=null", "const EDITOR=" + json.dumps({"token": token}), 1)


def handler(token, port, stop):
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    class Handler(BaseHTTPRequestHandler):
        def send(self, code, body, kind="application/json; charset=utf-8"):
            data = body.encode("utf-8") if isinstance(body, str) else body
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(data)

        def trusted(self):
            return self.headers.get("Host") in hosts

        def do_GET(self):
            url = urlparse(self.path)
            given = parse_qs(url.query).get("t", [""])[0]
            if not self.trusted() or url.path != "/" or not hmac.compare_digest(given, token):
                return self.send(403, "Brak dostępu", "text/plain; charset=utf-8")
            self.send(200, page(token), "text/html; charset=utf-8")

        def do_POST(self):
            # Read the body first so a rejected request still gets a clean response.
            try:
                size = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                size = -1
            if not 0 < size <= 20000:
                self.close_connection = True
                return self.send(413, json.dumps({"ok": False, "err": "Nieprawidłowe żądanie"}, ensure_ascii=False))
            raw = self.rfile.read(size)
            origin = self.headers.get("Origin")
            if (not self.trusted() or self.path != "/api" or not hmac.compare_digest(self.headers.get("X-Token", ""), token)
                    or (origin and origin.removeprefix("http://") not in hosts)
                    or not self.headers.get("Content-Type", "").startswith("application/json")):
                return self.send(403, json.dumps({"ok": False, "err": "Brak dostępu"}, ensure_ascii=False))
            try:
                body = json.loads(raw)
                if not isinstance(body, dict):
                    raise Invalid("Nieprawidłowe żądanie")
                if body.get("action") == "stop":
                    self.send(200, json.dumps({"ok": True, "out": "Edytor zamknięty."}))
                    return stop()
                if body.get("action") == "rebuild":
                    ok, out, err = run(["dashboard"])
                    return self.send(200, json.dumps({"ok": ok, "out": out, "err": err, "reload": ok}, ensure_ascii=False))
                args, writes = command(body)
                ok, out, err = run(args)
                reply = {"ok": ok, "out": out, "err": err}
                if ok and body.get("action") == "turns":
                    reply["turns"] = turns(out)
                if ok and writes and body.get("defer") is not True:  # batch saves rebuild once at the end
                    built, _, berr = run(["dashboard"])
                    reply["reload"] = built
                    if not built:
                        reply["err"] = "Zapisano, ale nie udało się przebudować raportu: " + berr
                self.send(200, json.dumps(reply, ensure_ascii=False))
            except (Invalid, ValueError, json.JSONDecodeError) as exc:
                self.send(400, json.dumps({"ok": False, "err": str(exc)}, ensure_ascii=False))
            except subprocess.TimeoutExpired:
                self.send(504, json.dumps({"ok": False, "err": "Przekroczono czas polecenia"}, ensure_ascii=False))

        def log_message(self, fmt, *args):
            pass

    return Handler


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    ok, out, err = run(["dashboard"])
    if not ok:
        print("Nie udało się zbudować raportu:", err)
        return 1
    token = secrets.token_urlsafe(24)
    server = HTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
    port = server.server_address[1]
    server.RequestHandlerClass = handler(token, port, lambda: threading.Thread(target=server.shutdown).start())
    url = f"http://127.0.0.1:{port}/?t={token}"
    print("Edytor AI działa pod adresem lokalnym (tylko ten komputer). Zamknij to okno albo użyj przycisku Zakończ edycję.", flush=True)
    if "--no-browser" in argv:
        print(url, flush=True)
    else:
        webbrowser.open(url)
    server.serve_forever()
    server.server_close()
    return 0

