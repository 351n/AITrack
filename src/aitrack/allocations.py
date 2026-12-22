"""Turn-level Brain allocations. Never reads prompts or conversation logs."""
from collections import defaultdict
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
import json
import re
import os

from . import brain, rates
from .i18n import tr, trn

TASK = re.compile(r"task-[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}")
DEFAULT = "category:bez-karty"


def setup(db):
    db.execute("""CREATE TABLE IF NOT EXISTS allocations(
        session TEXT NOT NULL, turn TEXT NOT NULL, label TEXT NOT NULL,
        weight INTEGER NOT NULL CHECK(weight>0), source TEXT NOT NULL,
        PRIMARY KEY(session,turn,label))""")


def task_names():
    # Resolve display names on demand from card filenames. Store only stable IDs.
    _, folder = brain.card_folder()
    names = {}
    if folder:
        for file in folder.glob("*.md"):
            title, _, uid = file.stem.rpartition(" - ")
            if TASK.fullmatch(uid):
                names[uid] = title
    return names


def auto(db, event):
    if event.get("tool_name") != "mcp__brain__task_set_status":
        return
    args = event.get("tool_input") or {}
    response = event.get("tool_response")
    if not isinstance(response, dict) or response.get("isError") or response.get("error"):
        return
    sid, tid, uid = event.get("session_id"), event.get("turn_id"), args.get("id")
    if not sid or not tid or "unknown" in (sid, tid) or not TASK.fullmatch(uid or ""):
        return
    if args.get("status") not in ("doing", "done", "blocked"):
        return
    if uid not in json.dumps(response):
        return
    db.execute("""INSERT OR IGNORE INTO allocations
        SELECT ?,?,?,1,'brain' WHERE NOT EXISTS(
        SELECT 1 FROM allocations WHERE session=? AND turn=? AND source='manual')""",
        (sid, tid, uid, sid, tid))


def get(db, sid, tid, history=True):
    rows = db.execute("""SELECT label,weight,source FROM allocations
                         WHERE session=? AND turn=? ORDER BY label""", (sid,tid)).fetchall()
    if not rows and sid.startswith("opencode:") and db.execute("SELECT 1 FROM sqlite_master WHERE name='opencode_context'").fetchone():
        rows=db.execute("""SELECT label,1,'opencode / tools' FROM opencode_context
                           WHERE session=? AND turn=? AND (? OR label!='category:bez-karty') ORDER BY label""",(sid,tid,history)).fetchall()
    if history and not rows and db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='history_estimates'").fetchone():
        rows=db.execute("""SELECT label,1,'history / '||method FROM history_estimates
                           WHERE session=? AND turn=? AND method!='existing' ORDER BY label""",(sid,tid)).fetchall()
    return rows or [(DEFAULT, 1, "default")]


def assign(db, sid, tid, entries):
    if not sid or not tid or "unknown" in (sid, tid):
        raise ValueError("Provide --session and --turn")
    if not db.execute("SELECT 1 FROM requests WHERE session_id=? AND turn_id=? LIMIT 1",
                      (sid,tid)).fetchone():
        raise ValueError("Unknown session/turn pair")
    if len({k for k, _ in entries}) != len(entries) or not entries:
        raise ValueError("Use distinct task IDs or categories")
    for label, weight in entries:
        if not (TASK.fullmatch(label) or re.fullmatch(r"category:[\w.-]{1,60}", label)):
            raise ValueError("Use full Brain task ID or a short category name")
        if not 1 <= weight <= 100000:
            raise ValueError("Weights must be positive integers up to 100000")
    with db:
        db.execute("DELETE FROM allocations WHERE session=? AND turn=?", (sid,tid))
        db.executemany("INSERT INTO allocations VALUES(?,?,?,?,'manual')",
                       [(sid,tid,label,weight) for label,weight in entries])


def assign_card(db, sid, uid, turns=None):
    """Give every turn of a chat that has no card the same card. Turns with a card are never touched."""
    if not TASK.fullmatch(uid):
        raise ValueError("Use full Brain task ID")
    known = [r[0] for r in db.execute("""SELECT turn_id FROM requests WHERE session_id=? AND turn_id!='unknown'
                                         GROUP BY turn_id ORDER BY min(at)""", (sid,))]
    if turns and set(turns) - set(known):
        raise ValueError("Unknown session/turn pair")
    changed = 0
    with db:
        for tid in known:
            entries = get(db, sid, tid)
            if (turns and tid not in turns) or any(TASK.fullmatch(label) for label, _, _ in entries):
                continue
            # A category set by hand moves to a turn tag, so adding the card does not erase it.
            mix = {label[9:]: weight for label, weight, _ in entries if label != DEFAULT}
            if mix:
                db.execute("""INSERT INTO work_tags VALUES(?,NULL,?) ON CONFLICT(scope) DO UPDATE SET
                    work=coalesce(work,excluded.work)""", (json.dumps([sid, tid]), json.dumps(mix)))
            db.execute("DELETE FROM allocations WHERE session=? AND turn=?", (sid, tid))
            db.execute("INSERT INTO allocations VALUES(?,?,?,1,'manual')", (sid, tid, uid))
            changed += 1
    if not changed:
        raise ValueError(tr("This chat has no turns without a card"))
    return changed


def unassign_card(db, sid, uid):
    """Undo a manual assignment of one card in a chat. Automatic assignments stay."""
    with db:
        changed = db.execute("DELETE FROM allocations WHERE session=? AND label=? AND source='manual'", (sid, uid)).rowcount
    if not changed:
        raise ValueError(tr("This card was not assigned to this chat by hand"))
    return changed


def shares(number, weights):
    # Largest remainders preserve exact totals even for indivisible odd counts.
    pairs = [divmod(number*w, sum(weights)) for w in weights]
    whole = [p[0] for p in pairs]
    order = sorted(range(len(weights)), key=lambda i: -pairs[i][1])
    for i in order[:number-sum(whole)]:
        whole[i] += 1
    return whole


def totals(db, session=None, days=7):
    book = rates.Book(db)
    by_turn = defaultdict(lambda: [0,0,0,Fraction(),0,0])
    where, arg = ("session_id=?",session) if session else (
        "at>=?", (datetime.now(timezone.utc)-timedelta(days=days)).isoformat())
    tier="cache_1h" if any(r[1]=="cache_1h" for r in db.execute("PRAGMA table_info(requests)")) else "NULL"
    for sid,tid,model,at,inp,cache,out,writes,hour,rid in db.execute(
            """SELECT session_id,turn_id,model,at,input_tokens,cached_input_tokens,
            output_tokens,cache_write_input_tokens,"""+tier+",rowid FROM requests WHERE " + where,(arg,)):
        turn = by_turn[sid,tid]
        turn[0] += inp or 0
        turn[1] += cache or 0
        turn[2] += out or 0
        amount, issue = rates.quote(book.lookup(model,at,rid),inp,cache,out,writes,hour)
        if issue:
            turn[4] += 1
        else:
            turn[3] += Fraction(amount)
            turn[5] += 1
    buckets = defaultdict(lambda: [0,0,0,Fraction(),0,0])
    for (sid,tid),(inp,cache,out,cost,missing,priced) in by_turn.items():
        labels = get(db,sid,tid)
        weights = [r[1] for r in labels]
        fresh = shares(inp-cache,weights) if inp >= cache else shares(inp,weights)
        cached, output = shares(cache,weights), shares(out,weights)
        for i,(label,w,_) in enumerate(labels):
            row = buckets[label]
            row[0] += fresh[i] + (cached[i] if inp >= cache else 0)
            row[1] += cached[i]
            row[2] += output[i]
            row[3] += cost * w / sum(weights)
            row[4] += missing
            row[5] += priced
    return buckets


def describe(db, sid, tid, names):
    rows = get(db,sid,tid)
    total = sum(w for _,w,_ in rows)
    return " + ".join(f"{names.get(k,k)} {w/total:.1%}" for k,w,_ in rows)


def parser(sub):
    for name in ("tasks", "turns", "assign"):
        p = sub.add_parser(name)
        p.add_argument("--session", default=os.environ.get("CODEX_THREAD_ID") if name=="assign" else None)
        if name == "assign":
            p.add_argument("--turn", action="append", default=[], help="Turn UUID or latest in this session")
            p.add_argument("--missing", action="store_true",
                           help="Give one --task to all turns of the chat without a card (or only to the given --turn)")
            p.add_argument("--clear", action="store_true", help="Undo the manual assignment of one --task in the chat")
            p.add_argument("--task", action="append", default=[], help="task-UUID[=weight]")
            p.add_argument("--category", action="append", default=[], help="category[=weight]")
        else:
            p.add_argument("--days", type=int, default=7)
            if name == "turns":
                p.add_argument("--json", action="store_true")


def run(db, args):
    names = task_names()
    if args.command == "assign":
        if args.missing or args.clear:
            if args.missing == args.clear or not args.session or len(args.task) != 1 or args.category or (args.clear and args.turn):
                raise ValueError("Use --missing or --clear with --session and exactly one --task")
            if args.missing:
                print(tr("Turns assigned to the card: {n}", n=assign_card(db, args.session, args.task[0], args.turn)))
            else:
                print(tr("Turns detached from the card: {n}", n=unassign_card(db, args.session, args.task[0])))
            return
        if len(args.turn) != 1:
            raise ValueError("Provide exactly one --turn")
        tid = args.turn[0]
        if tid == "latest":
            row = db.execute("SELECT turn_id FROM requests WHERE session_id=? ORDER BY id DESC LIMIT 1",
                             (args.session,)).fetchone()
            tid = row[0] if row else None
        entries = []
        for prefix, vals in (("",args.task),("category:",args.category)):
            for val in vals:
                key,sep,n = val.partition("=")
                entries.append((prefix+key,int(n) if sep else 1))
        assign(db,args.session,tid,entries)
        print(tid,describe(db,args.session,tid,names))
        return
    if args.command == "turns":
        where, arg = ("session_id=?",args.session) if args.session else (
            "at>=?",(datetime.now(timezone.utc)-timedelta(days=args.days)).isoformat())
        rows = db.execute("""SELECT session_id,turn_id,min(at),sum(coalesce(input_tokens,0)+coalesce(output_tokens,0))
            FROM requests WHERE """+where+" GROUP BY session_id,turn_id ORDER BY min(at)",(arg,)).fetchall()
        if args.json:
            result = []
            for sid,tid,at,total in rows:
                entries = get(db,sid,tid)
                result.append({"at":at,"session":sid,"turn":tid,"source":entries[0][2],"total":total,
                               "card":any(TASK.fullmatch(e[0]) for e in entries),"now":describe(db,sid,tid,names)})
            print(json.dumps(result,ensure_ascii=False))
            return
        for sid,tid,at,_ in rows:
            print(at,sid,tid,get(db,sid,tid)[0][2],describe(db,sid,tid,names))
        return
    result = totals(db,args.session,args.days)
    print(tr("Estimated split by turn · cache included in input · USD API Standard"))
    for k,(inp,cache,out,cost,missing,priced) in sorted(result.items(),key=lambda x: -x[1][0]-x[1][2]):
        usd = rates.money(Decimal(cost.numerator)/Decimal(cost.denominator)) if priced else "?"
        if missing:
            usd += tr(" (incomplete pricing or counters)")
        print(tr("{name}  I={inp} cache={cache} O={out} total={total}  {usd}", name=names.get(k,k), inp=f"{inp:,}", cache=f"{cache:,}", out=f"{out:,}", total=f"{inp+out:,}", usd=usd))
        if k in names:
            print("  "+k)
    print(tr("Known tokens in total:"),format(sum(r[0]+r[2] for r in result.values()),","))

