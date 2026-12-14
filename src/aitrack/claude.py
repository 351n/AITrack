"""Claude Code local usage importer. No message bodies written to disk."""
import hashlib
import json
import re
import sys
from pathlib import Path
from datetime import datetime, timezone

from . import allocations as alloc, paths
from .i18n import tr


def setup(db):
    db.execute("CREATE TABLE IF NOT EXISTS claude_ids(mid TEXT PRIMARY KEY, rid INTEGER UNIQUE)")
    db.execute("""CREATE TABLE IF NOT EXISTS claude_files(
        path TEXT PRIMARY KEY, pos INTEGER, signature TEXT, turn TEXT, pending TEXT)""")


def signature(f, pos):
    f.seek(max(0,pos-256))
    return hashlib.sha256(f.read(min(256,pos))).hexdigest()


def ingest(db, path, full=False):
    key = hashlib.sha256(str(path).casefold().encode()).hexdigest()
    added = skipped = 0
    with path.open("rb") as f, db:
        db.execute("BEGIN IMMEDIATE")
        state = db.execute("SELECT pos,signature,turn,pending FROM claude_files WHERE path=?", (key,)).fetchone()
        pos, turn, pending = 0, "start-"+key[:12], {}
        if state and not full and signature(f,state[0]) == state[1]:
            pos,turn,pending = state[0],state[2],json.loads(state[3])
        f.seek(pos)
        for raw in f:
            try:
                r=json.loads(raw)
            except (ValueError,UnicodeError):
                if not raw.endswith(b"\n"):
                    f.seek(-len(raw),1)
                    break
                skipped+=1
                continue
            if not isinstance(r,dict) or not r.get("sessionId"):
                continue
            sid="claude:"+str(r["sessionId"])
            m=r.get("message") or {}
            if not isinstance(m,dict):
                continue
            content=m.get("content")
            blocks=[c for c in content if isinstance(c,dict)] if isinstance(content,list) else []
            if r.get("type")=="user":
                results=[c for c in blocks if c.get("type")=="tool_result"]
                for c in results:
                    event=pending.pop(c.get("tool_use_id"),None)
                    if event and not c.get("is_error"):
                        event["tool_response"]={"result":c.get("content")}
                        alloc.auto(db,event)
                if not results and not r.get("isMeta") and r.get("uuid"):
                    turn=str(r["uuid"])
                continue
            if r.get("type")!="assistant" or m.get("model")=="<synthetic>":
                continue
            for c in blocks:
                if c.get("type")=="tool_use" and c.get("name")=="mcp__brain__task_set_status" and c.get("id"):
                    data=c.get("input") or {}
                    if alloc.TASK.fullmatch(str(data.get("id"))) and data.get("status") in ("doing","done","blocked"):
                        pending[c["id"]]=dict(session_id=sid,turn_id=turn,tool_name=c["name"],
                            tool_input={"id":data["id"],"status":data["status"]})
            u=m.get("usage")
            mid=m.get("id") or r.get("requestId")
            try:
                at=datetime.fromisoformat(r["timestamp"].replace("Z","+00:00"))
                if not at.tzinfo or not mid or not m.get("model") or not isinstance(u,dict):
                    raise ValueError
                fresh,read,write,out=[u[k] for k in ("input_tokens","cache_read_input_tokens",
                    "cache_creation_input_tokens","output_tokens")]
                if any(type(n)!=int or n<0 for n in (fresh,read,write,out)):
                    raise ValueError
            except (ValueError,KeyError,TypeError):
                skipped+=1
                continue
            tiers=u.get("cache_creation") or {}
            hour=tiers.get("ephemeral_1h_input_tokens")
            short=tiers.get("ephemeral_5m_input_tokens")
            if not (type(hour)==type(short)==int and hour>=0 and short>=0 and hour+short==write):
                hour=None
            existing=db.execute("SELECT rid FROM claude_ids WHERE mid=?",(mid,)).fetchone()
            if existing:
                # Streaming fragments repeat cumulative usage. Keep the most complete snapshot.
                db.execute("""UPDATE requests SET input_tokens=?,cached_input_tokens=?,
                    cache_write_input_tokens=?,output_tokens=?,cache_1h=? WHERE id=? AND
                    (output_tokens<? OR (output_tokens=? AND input_tokens<?))""",
                    (fresh+read+write,read,write,out,hour,existing[0],out,out,fresh+read+write))
                if hour is not None:
                    db.execute("UPDATE requests SET cache_1h=? WHERE id=? AND cache_1h IS NULL AND cache_write_input_tokens=?",(hour,existing[0],write))
                continue
            effort=r.get("effort")
            if isinstance(effort,dict):
                effort=effort.get("level")
            if not isinstance(effort,str) or not re.fullmatch(r"[\w-]{1,32}",effort):
                effort="unknown"
            row=db.execute("""INSERT INTO requests(at,session_id,turn_id,model,status,input_tokens,
                cached_input_tokens,cache_write_input_tokens,output_tokens,cwd,effort,effort_source,cache_1h)
                VALUES(?,?,?,?,'completed',?,?,?,?,?,?,?,?)""",
                (at.astimezone(timezone.utc).isoformat(),sid,turn,m["model"],fresh+read+write,
                read,write,out,r.get("cwd"),effort,"claude-log" if effort!="unknown" else "unknown",hour))
            db.execute("INSERT INTO claude_ids VALUES(?,?)",(mid,row.lastrowid))
            added+=1
        pos=f.tell()
        db.execute("INSERT OR REPLACE INTO claude_files VALUES(?,?,?,?,?)",
                   (key,pos,signature(f,pos),turn,json.dumps(pending)))
    return added, skipped


def sync(db, event=None, full=False):
    setup(db)
    root=(paths.claude_home()/"projects").resolve()
    if event is None:
        files=sorted(root.rglob("*.jsonl"))
    else:
        files=[Path(event[k]).expanduser().resolve() for k in ("transcript_path","agent_transcript_path")
               if event.get(k)]
    added=skipped=seen=0
    for path in dict.fromkeys(files):
        if not path.resolve().is_relative_to(root) or path.suffix!=".jsonl" or not path.is_file():
            continue
        a,s=ingest(db,path,full)
        added+=a
        skipped+=s
        seen+=1
    if event is None:
        print(tr("Claude Code | files {seen} | added {added} | skipped incomplete entries {skipped}", seen=seen, added=added, skipped=skipped))

