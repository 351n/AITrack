"""Versioned Standard token rates. Only metadata and counters enter the tracker."""
import argparse
import bisect
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import sqlite3
from . import paths
from .i18n import tr

LEVELS = {"none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra", "persistent", "auto"}


def effort(payload):
    for key in ("reasoning_effort", "reasoningEffort", "effort", "reasoning"):
        value = payload.get(key)
        if isinstance(value, dict):
            value = value.get("level") or value.get("effort")
        if isinstance(value, str) and value in LEVELS:
            return value, "request"
    # This is the thread setting at observation time, not proof of effective request effort.
    try:
        db = paths.codex_home() / "state_5.sqlite"
        conn = sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=.2)
        try:
            row = conn.execute("SELECT reasoning_effort FROM threads WHERE id=? AND model=?",
                               (payload.get("session_id"), payload.get("model"))).fetchone()
            if row and row[0] in LEVELS:
                return row[0], "thread"
        finally:
            conn.close()
    except sqlite3.Error:
        pass
    return None, None


def timestamp(value=None):
    if not value:
        dt = datetime.now(timezone.utc)
    else:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            raise ValueError("Provide date, time and offset, e.g. 2027-01-01T00:00:00+01:00")
    return dt.astimezone(timezone.utc).isoformat(timespec="microseconds")


def rate(value):
    try:
        n = Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueError("Invalid USD rate") from exc
    if not n.is_finite() or n < 0:
        raise ValueError("Use finite, non-negative USD rates")
    return str(n)


def money(amount):
    from .i18n import lang, number
    value=Decimal(amount)
    if 0 < value < Decimal("0.01"):
        return ("<0,01" if lang() == "pl" else "<0.01") + " USD"
    return number(value, 2)+" USD"


def migrate(conn):
    """Create the pricing tables and the request columns they need. Runs inside the schema transaction."""
    conn.execute("""CREATE TABLE IF NOT EXISTS price_versions (
        model TEXT NOT NULL, since TEXT NOT NULL, source TEXT NOT NULL,
        fresh TEXT NOT NULL, cached TEXT NOT NULL, output TEXT NOT NULL,
        threshold INTEGER, long_fresh TEXT, long_cached TEXT, long_output TEXT,
        PRIMARY KEY(model,since))""")
    for table in ("write_rates", "long_write_rates"):
        conn.execute(f"""CREATE TABLE IF NOT EXISTS {table}(
            model TEXT,since TEXT,short TEXT,hour TEXT,PRIMARY KEY(model,since))""")
    have = {r[1] for r in conn.execute("PRAGMA table_info(requests)")}
    for column in ("effort", "effort_source"):
        if column not in have:
            conn.execute(f"ALTER TABLE requests ADD COLUMN {column} TEXT")
    if "cache_1h" not in have:
        conn.execute("ALTER TABLE requests ADD COLUMN cache_1h INTEGER")
    conn.execute("CREATE INDEX IF NOT EXISTS request_model_time ON requests(model,at)")


def catalog():
    from importlib.resources import files
    return json.loads((files("aitrack") / "data" / "prices.json").read_text(encoding="utf-8"))


def sync_catalog(conn, report=False):
    """Add packaged list prices without ever repricing history or touching the user's own versions.

    A catalog row is added only if no request falls inside the interval it would start, unless it
    fills a period that had no price at all. Returns (added, skipped_models)."""
    added, skipped = [], []
    data = catalog()
    for row in data["prices"]:
        model, since = row["model"], row["since"]
        if conn.execute("SELECT 1 FROM price_versions WHERE model=? AND since=?", (model, since)).fetchone():
            continue
        following = conn.execute("SELECT MIN(since) FROM price_versions WHERE model=? AND since>?", (model, since)).fetchone()[0]
        used = conn.execute("SELECT 1 FROM requests WHERE model=? AND at>=? AND at<? LIMIT 1",
                            (model, since, following or "Z")).fetchone()
        if used and Book(conn).lookup(model, since):
            skipped.append(model)
            continue
        long = row.get("long") or [None] * 3
        conn.execute("INSERT INTO price_versions VALUES(?,?,?,?,?,?,?,?,?,?)",
                     (model, since, row["source"], *row["rates"], row.get("above"), *long))
        if row.get("writes"):
            conn.execute("INSERT OR IGNORE INTO write_rates VALUES(?,?,?,?)", (model, since, *row["writes"]))
        if row.get("long_writes"):
            conn.execute("INSERT OR IGNORE INTO long_write_rates VALUES(?,?,?,?)", (model, since, *row["long_writes"]))
        added.append(model)
    conn.commit()
    return added, skipped


def versions(conn):
    """Every price version as plain data for the price table in the app."""
    writes, long_writes = ({(m, s): [a, b] for m, s, a, b in conn.execute(f"SELECT * FROM {table}")}
                           for table in ("write_rates", "long_write_rates"))
    return [{"model": r[0], "since": None if r[1].startswith("0001-") else r[1], "source": r[2], "rates": list(r[3:6]),
             "writes": writes.get(r[:2]), "above": r[6], "long": list(r[7:10]) if r[6] is not None else None,
             "long_writes": long_writes.get(r[:2])}
            for r in conn.execute("SELECT * FROM price_versions ORDER BY model,since")]


class Book:
    def __init__(self, conn):
        self.providers={}
        if conn.execute("SELECT 1 FROM sqlite_master WHERE name='opencode_ids'").fetchone():
            self.providers=dict(conn.execute("SELECT rid,provider FROM opencode_ids"))
        self.by_model = {}
        extended={}
        if conn.execute("SELECT 1 FROM sqlite_master WHERE name='long_write_rates'").fetchone():
            extended={(m,s):(a,b) for m,s,a,b in conn.execute("SELECT * FROM long_write_rates")}
        self.write_rates = {}
        if conn.execute("SELECT 1 FROM sqlite_master WHERE name='write_rates'").fetchone():
            self.write_rates={(m,s):(a,b) for m,s,a,b in conn.execute("SELECT * FROM write_rates")}
        for row in conn.execute("SELECT * FROM price_versions ORDER BY model,since"):
            dates, versions = self.by_model.setdefault(row[0], ([], []))
            dates.append(row[1])
            versions.append(tuple(row)+self.write_rates.get((row[0],row[1]),())+extended.get((row[0],row[1]),()))

    def lookup(self, model, at, rid=None):
        provider=self.providers.get(rid)
        if provider:
            specific=self.lookup(provider+"/"+model,at)
            if specific is not None:
                return specific
        dates, versions = self.by_model.get(model, ([], []))
        i = bisect.bisect_right(dates, timestamp(at)) - 1
        return versions[i] if i >= 0 else None


def quote(version, inp, cached, out, writes, hour=None):
    if None in (inp, cached, out):
        return None, "missing counters"
    if cached > inp or (writes or 0) + cached > inp:
        return None, "inconsistent counters"
    if not version:
        return None, "no price at request time"
    extra=Decimal(0)
    if writes:
        if len(version)<12:
            return None, "no cache write price"
        start=12 if version[6] is not None and inp>version[6] else 10
        if len(version)<start+2:
            return None,"no long cache write price"
        if hour is None and version[start]==version[start+1]:
            # Flat provider price, independent of retention time.
            extra=Decimal(version[start])*writes
        elif hour is None or hour<0 or hour>writes:
            return None, "cache write duration unknown"
        else:
            extra=Decimal(version[start])*(writes-hour)+Decimal(version[start+1])*hour
    rates = version[7:10] if version[6] is not None and inp > version[6] else version[3:6]
    return (extra+sum(Decimal(r)*n for r, n in zip(rates, (inp-cached-(writes or 0), cached, out)))) / Decimal(1_000_000), None


def parser(sub):
    p = sub.add_parser("prices", help="Standard USD per million tokens")
    cmd = p.add_subparsers(dest="action", required=True)
    cmd.add_parser("list", help="All versions, including scheduled prices")
    cmd.add_parser("missing", help="Intervals with no recorded price")
    cmd.add_parser("update", help="Add list prices from the packaged catalog (never changes history)")
    add = cmd.add_parser("add", help="Add an immutable price version")
    add.add_argument("model")
    add.add_argument("--from", dest="since", help="ISO timestamp with offset, default now")
    add.add_argument("--source", required=True, help="Pricing URL or dated evidence")
    add.add_argument("--rates", nargs=3, required=True, metavar=("INPUT", "CACHED", "OUTPUT"))
    add.add_argument("--long-writes",nargs=2,metavar=("SHORT_TTL","LONG_TTL"))
    add.add_argument("--writes",nargs=2,metavar=("SHORT_TTL","LONG_TTL"))
    add.add_argument("--above", type=int, help="Long-context threshold (strictly greater)")
    add.add_argument("--long", nargs=3, metavar=("INPUT", "CACHED", "OUTPUT"))
    add.add_argument("--fill-missing", action="store_true", help="Allow dated historical rates only for previously unpriced rows")


def run(conn, args):
    if args.action == "list":
        for row in conn.execute("SELECT * FROM price_versions ORDER BY model,since"):
            date = "legacy" if row[1].startswith("0001-") else row[1]
            extra = f"  >{row[6]}: {' / '.join(row[7:])}" if row[6] else ""
            tier=conn.execute("SELECT short,hour FROM write_rates WHERE model=? AND since=?",row[:2]).fetchone()
            if tier:
                ttl="flat" if tier[0]==tier[1] else ("30m/12h" if row[0].startswith("gpt-") else "5m/1h")
                extra+=f" writes {ttl} {tier[0]}/{tier[1]}"
                high=conn.execute("SELECT short,hour FROM long_write_rates WHERE model=? AND since=?",row[:2]).fetchone()
                if high:extra+=f" long writes {high[0]}/{high[1]}"
            print(f"{row[0]}  {date}  {' / '.join(row[3:6])}{extra}  {row[2]}")
        return
    if args.action == "update":
        added, skipped = sync_catalog(conn)
        print(tr("Price versions added: {n}", n=len(added)) + (f" ({', '.join(sorted(set(added)))})" if added else ""))
        if skipped:
            print(tr("Skipped because they would reprice existing data:"), ", ".join(sorted(set(skipped))))
        return
    if args.action == "missing":
        rows = conn.execute("""SELECT model,MIN(at),MAX(at),COUNT(*) FROM requests r
             WHERE NOT EXISTS(SELECT 1 FROM price_versions p WHERE p.model=r.model AND p.since<=r.at)
             GROUP BY model""")
        for model, start, end, count in rows:
            print(model, start, end, count)
        return
    if not args.model.strip() or args.model != args.model.strip() or not args.source.strip():
        raise ValueError("Provide the exact model and a source")
    if (args.above is None) != (args.long is None) or (args.above is not None and args.above <= 0):
        raise ValueError("Use --above and --long together, with a positive threshold")
    if args.fill_missing and not args.since:
        raise ValueError("--fill-missing requires a dated --from")
    if getattr(args,"long_writes",None) and not (args.writes and args.long):
        raise ValueError("Use --long-writes with --writes and --long")
    short = list(map(rate, args.rates))
    long = list(map(rate, args.long)) if args.long else [None]*3
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        since = timestamp(args.since)
        if conn.execute("SELECT 1 FROM price_versions WHERE model=? AND since=?", (args.model, since)).fetchone():
            raise ValueError("A version already exists for that timestamp")
        following = conn.execute("SELECT MIN(since) FROM price_versions WHERE model=? AND since>?",
                                 (args.model, since)).fetchone()[0]
        used = conn.execute("SELECT 1 FROM requests WHERE model=? AND at>=? AND at<? LIMIT 1",
                            (args.model, since, following or "Z")).fetchone()
        if used and (not args.fill_missing or Book(conn).lookup(args.model, since)):
            raise ValueError("Would reprice history. Only unpriced intervals allow --fill-missing.")
        conn.execute("INSERT INTO price_versions VALUES(?,?,?,?,?,?,?,?,?,?)",
                     (args.model, since, args.source, *short, args.above, *long))
        if getattr(args,"writes",None):
            conn.execute("INSERT INTO write_rates VALUES(?,?,?,?)",(args.model,since,*map(rate,args.writes)))
        if getattr(args,"long_writes",None):
            conn.execute("INSERT INTO long_write_rates VALUES(?,?,?,?)",(args.model,since,*map(rate,args.long_writes)))
    print("Saved", args.model, since)

