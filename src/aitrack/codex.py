"""Recover Codex calls the hook missed from local session logs. Counters and identifiers only.

Codex writes one `token_usage_record` per model call with a unique response id, so nothing has to be
derived from cumulative totals. Import starts at a boundary the user sets once with `codex-sync --from`;
without it nothing is read, so older history never slips in."""
import hashlib
import json
from datetime import datetime, timedelta, timezone

from . import paths, rates

SETTLE = timedelta(minutes=10)  # leave fresh calls to the hook, which has no response id to match on
COUNTERS = ("input_tokens", "cached_input_tokens", "output_tokens", "cache_write_input_tokens", "reasoning_output_tokens")
MARKS = (b'"token_usage_record"', b'"turn_context"', b'"session_meta"')


def setup(db):
    """Schema 2."""
    db.execute("CREATE TABLE IF NOT EXISTS codex_ids(response TEXT PRIMARY KEY, rid INTEGER UNIQUE)")
    db.execute("CREATE TABLE IF NOT EXISTS codex_files(path TEXT PRIMARY KEY, size INTEGER)")
    db.execute("CREATE TABLE IF NOT EXISTS codex_since(one INTEGER PRIMARY KEY CHECK(one=1), at TEXT NOT NULL)")


def boundary(db):
    row = db.execute("SELECT at FROM codex_since").fetchone()
    return datetime.fromisoformat(row[0]) if row else None


def set_boundary(db, value):
    since = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if since.tzinfo is None:
        since = since.astimezone()  # a bare date means local time
    with db:
        db.execute("INSERT OR REPLACE INTO codex_since VALUES(1,?)", (since.astimezone(timezone.utc).isoformat(),))
        db.execute("DELETE FROM codex_files")  # files settled under the old boundary must be read again


def is_review(meta):
    # Codex's automatic approval reviewer. The hook never sees these calls, so counting them only for
    # recovered days would make those days incomparable with the rest.
    source = meta.get("source")
    sub = source.get("subagent") if isinstance(source, dict) else None
    return isinstance(sub, dict) and sub.get("other") == "guardian"


def calls(path):
    """Yield one plain dict per model call that belongs to this file's own thread."""
    own = None
    turns = {}
    with path.open("rb") as src:
        for raw in src:
            if not any(mark in raw[:200] for mark in MARKS):
                continue  # conversation content is never parsed
            try:
                r = json.loads(raw)
                p = r["payload"]
                kind = r.get("type")
                if kind == "session_meta":
                    if own is None:
                        own = p["id"]
                        if is_review(p):
                            return
                elif kind == "turn_context":
                    turns[p["turn_id"]] = (p.get("model"), p.get("effort"), p.get("cwd"))
                elif kind == "token_usage_record" and p["thread_id"] == own:  # a fork may carry its parent's records
                    model, effort, cwd = turns.get(p["turn_id"], (None, None, None))
                    usage = [p["usage"].get(k) for k in COUNTERS]
                    model = p.get("model") or model
                    at = datetime.fromisoformat(r["timestamp"].replace("Z", "+00:00"))
                    if not at.tzinfo or not model or not p["response_id"] or any(type(n) != int or n < 0 for n in usage[:3]):
                        raise ValueError
                    yield {"id": p["response_id"], "at": at.astimezone(timezone.utc), "session": p["session_id"], "turn": p["turn_id"],
                           "model": model, "usage": usage, "cwd": cwd or "", "effort": effort if effort in rates.LEVELS else None}
            except (ValueError, KeyError, TypeError, AttributeError):
                if raw.endswith(b"\n"):
                    yield None  # damaged entry; an unfinished last line is simply read next time


def sync(db, now=None):
    """Import calls since the boundary that the hook did not store. Returns (added, skipped)."""
    since = boundary(db)
    if since is None:
        return 0, 0
    limit = (now or datetime.now(timezone.utc)) - SETTLE
    added = skipped = 0
    files = [f for folder in ("sessions", "archived_sessions") for f in (paths.codex_home() / folder).rglob("*.jsonl")]
    with db:
        db.execute("BEGIN IMMEDIATE")
        known = {r[0] for r in db.execute("SELECT response FROM codex_ids")}
        for path in sorted(files, key=lambda f: f.name):
            # Size only: Codex keeps logs open and on Windows their modification time can lag by many hours.
            size = path.stat().st_size
            key = hashlib.sha256(str(path).casefold().encode()).hexdigest()
            if db.execute("SELECT size FROM codex_files WHERE path=?", (key,)).fetchone() == (size,):
                continue
            settled = True
            for call in calls(path):
                if call is None:
                    skipped += 1
                    continue
                if call["at"] < since or call["id"] in known:
                    continue
                if call["at"] > limit:
                    settled = False
                    continue
                # One stored hook row pays for one log entry, so equal calls in a turn keep their count.
                row = db.execute("""SELECT id FROM requests WHERE session_id=? AND turn_id=? AND input_tokens=?
                    AND cached_input_tokens=? AND output_tokens=? AND id NOT IN (SELECT rid FROM codex_ids)
                    ORDER BY id LIMIT 1""", (call["session"], call["turn"], *call["usage"][:3])).fetchone()
                if row:
                    rid = row[0]
                else:
                    rid = db.execute(f"""INSERT INTO requests(at,session_id,turn_id,model,status,{','.join(COUNTERS)},
                        cwd,effort,effort_source) VALUES(?,?,?,?,'completed',?,?,?,?,?,?,?,?)""",
                        (call["at"].isoformat(), call["session"], call["turn"], call["model"], *call["usage"], call["cwd"],
                         call["effort"], "codex-log" if call["effort"] else None)).lastrowid
                    added += 1
                db.execute("INSERT INTO codex_ids VALUES(?,?)", (call["id"], rid))
                known.add(call["id"])
            if settled:
                db.execute("INSERT OR REPLACE INTO codex_files VALUES(?,?)", (key, size))
    return added, skipped
