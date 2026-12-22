"""Independent milestone and work dimensions for Codex and Claude Code."""
import json
import ntpath
import posixpath
import re
from collections import defaultdict
from datetime import date,datetime,timedelta,timezone
from pathlib import Path
from . import allocations as alloc, brain, config, labels
from .i18n import tr


def parser(sub):
    sub.add_parser("dashboard").add_argument("--open", action="store_true", help="Open the report in the browser")
    p=sub.add_parser("track")
    p.add_argument("--session")
    p.add_argument("--task")
    p.add_argument("--project")
    p.add_argument("--milestone")
    p.add_argument("--work",action="append",required=True)
    p=sub.add_parser("tag",help="Set milestone and/or estimated work mix")
    group=p.add_mutually_exclusive_group(required=True)
    group.add_argument("--task")
    group.add_argument("--session")
    p.add_argument("--turn")
    p.add_argument("--milestone")
    p.add_argument("--work",action="append")
    p.add_argument("--clear",action="store_true")
    p=sub.add_parser("breakdown",help="Token counts by milestone, work and model")
    p.add_argument("--from",dest="start",type=date.fromisoformat)
    p.add_argument("--to",dest="end",type=date.fromisoformat)
    p.add_argument("--milestone")
    p.add_argument("--session")
    p.add_argument("--json",action="store_true")


def setup(db):
    db.execute("""CREATE TABLE IF NOT EXISTS work_tags(
        scope TEXT PRIMARY KEY, milestone TEXT, work TEXT)""")


    db.execute("""CREATE TABLE IF NOT EXISTS tracked_projects(
        session TEXT,turn TEXT,label TEXT,project TEXT,PRIMARY KEY(session,turn,label))""")

def track(db,args):
    import os
    sid=args.session or os.environ.get("CODEX_THREAD_ID")
    if not sid or "$" in sid or sid=="claude:":
        raise ValueError("Missing chat ID")
    if sid.startswith("claude:"):
        from . import claude as tracker_claude
        db.commit()
        tracker_claude.sync(db)
    if sid.startswith("opencode:"):
        from . import opencode as tracker_opencode
        db.commit()
        tracker_opencode.sync(db)
    row=db.execute("SELECT turn_id,at FROM requests WHERE session_id=? ORDER BY at DESC,id DESC LIMIT 1",(sid,)).fetchone()
    if not row or row[0]=="unknown" or (datetime.now(timezone.utc)-datetime.fromisoformat(row[1])).total_seconds()>900:
        raise ValueError("No current turn for this chat")
    tid=row[0]
    if args.task and not alloc.TASK.fullmatch(args.task):
        raise ValueError("Expected task-UUID")
    if args.project and (len(args.project)>100 or not args.project.isprintable()):
        raise ValueError("Invalid project")
    label=args.task or alloc.DEFAULT
    if args.task:
        entries=alloc.get(db,sid,tid)
        if any(s=="manual" and l!=label for l,w,s in entries) and not any(l==label for l,w,s in entries):
            raise ValueError("Manual allocation preserved")
        db.execute("INSERT OR IGNORE INTO allocations VALUES(?,?,?,1,'agent')",(sid,tid,label))
    args.session=sid
    args.turn=tid
    args.clear=False
    args.task=None
    tag(db,args,json.dumps([sid,tid,label]))
    if args.project:
        db.execute("INSERT OR REPLACE INTO tracked_projects VALUES(?,?,?,?)",(sid,tid,label,args.project.strip()))
    print("OK",sid,tid,label,args.work,args.milestone or "Brain")


def tag(db,args,override=None):
    if args.task:
        if args.turn or not alloc.TASK.fullmatch(args.task):
            raise ValueError("Expected task-UUID or --session ID [--turn ID]")
        key=args.task
    else:
        key=scope(args.session,args.turn)
        if not db.execute("SELECT 1 FROM requests WHERE session_id=? AND (? IS NULL OR turn_id=?) LIMIT 1",
                          (args.session,args.turn,args.turn)).fetchone():
            raise ValueError("Unknown session or turn")
    if args.clear:
        if args.milestone or args.work:
            raise ValueError("Use --clear alone")
        db.execute("DELETE FROM work_tags WHERE scope=?",(key,))
        return
    if not (args.milestone or args.work):
        raise ValueError("Specify --milestone or --work")
    mix={}
    for part in args.work or []:
        name,sep,w=part.lower().partition("=")
        value=int(w) if sep else 1
        if not re.fullmatch(r"[\w.-]{1,60}",name) or name in mix or not 1<=value<=100000:
            raise ValueError("Expected distinct work names with positive integer weights")
        mix[name]=value
    milestone=args.milestone
    if milestone is not None and (not milestone.strip() or len(milestone)>160 or not milestone.isprintable()):
        raise ValueError("Invalid milestone")
    db.execute("""INSERT INTO work_tags VALUES(?,?,?) ON CONFLICT(scope) DO UPDATE SET
        milestone=coalesce(excluded.milestone,milestone),work=coalesce(excluded.work,work)""",
        (override or key,milestone.strip() if milestone else None,json.dumps(mix) if mix else None))


def scope(sid,tid=None):
    return json.dumps([sid,tid])


def parents(projects=None):
    _, folder = brain.card_folder()
    result = {}
    if not folder:
        return result
    for f in folder.glob("*.md"):
        uid = f.stem.rpartition(" - ")[2]
        if not alloc.TASK.fullmatch(uid):
            continue
        try:
            with f.open(encoding="utf-8-sig") as src:
                if src.readline().strip() != "---":
                    continue
                reading = False
                for line in src:
                    if line.strip() == "---":
                        break
                    if projects is not None:
                        if line.startswith("projects:"):
                            reading = True
                            vals = line[9:].strip().strip("[]")
                            if vals:
                                projects[uid] = [v.strip().strip("'\"") for v in vals.split(",")]
                        elif reading and line.lstrip().startswith("- "):
                            projects.setdefault(uid, []).append(line.strip()[2:].strip("'\""))
                        elif line.strip():
                            reading = False
                    if line.startswith("parent_id:"):
                        parent = line.split(":", 1)[1].strip().strip("'\"")
                        if alloc.TASK.fullmatch(parent):
                            result[uid] = parent
        except (OSError, UnicodeError):
            continue
    return result


def split(counters,weights):
    return zip(*(alloc.shares(n,weights) for n in counters))


def bound(day):
    return datetime.combine(day,datetime.min.time()).astimezone(timezone.utc).isoformat()


def directory_project(cwd, roots):
    if not cwd or not roots:
        return None
    path = posixpath if cwd.startswith("/") else ntpath
    if not path.isabs(cwd):
        return None
    current = path.normcase(path.normpath(cwd))
    while True:
        if current in roots:
            return roots[current]
        parent = path.dirname(current)
        if parent == current:
            return None
        current = parent


def release(projects,day,phases=None):
    # Release phases come from config.toml [releases]: project -> [[from local date, name], ...].
    if phases is None:
        phases=config.load()["releases"]
    return next((name for p in projects for start,name in reversed(phases.get(p,[])) if start<=day),labels.no_milestone())


def breakdown(db,args,detail=False,include_history=True):
    if args.start and args.end and args.end<args.start:
        raise ValueError("Date range reversed")
    cfg=config.load()
    roots={}
    for folder,name in cfg.get("project_paths",{}).items():
        path=posixpath if folder.startswith("/") else ntpath
        if path.isabs(folder) and isinstance(name,str) and name.strip():
            roots[path.normcase(path.normpath(folder))]=name.strip()
    projects={}
    tree=parents(projects)
    history={}
    if include_history and db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='history_estimates'").fetchone():
        history={(s,t,l):(p,json.loads(w) if w else None) for s,t,l,p,w in
                 db.execute("SELECT session,turn,label,project,work FROM history_estimates")}
    oc_projects={}
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='opencode_context'").fetchone():
        for s,t,l,p,w in db.execute("SELECT * FROM opencode_context"):
            if p:oc_projects[s,t]=p
            if include_history:history[s,t,l]=(p,json.loads(w))
    if detail:
        from . import rates
        book=rates.Book(db)
    overrides={(s,t,l):p for s,t,l,p in db.execute("SELECT * FROM tracked_projects")}
    epic_roots=set(tree.values())
    tags={k:(ms,json.loads(w) if w else None) for k,ms,w in db.execute("SELECT * FROM work_tags")}
    names=alloc.task_names()
    where,params=[],[]
    for cond,value in (("at>=?",bound(args.start) if args.start else None),
                       ("at<?",bound(args.end+timedelta(days=1)) if args.end else None),
                       ("session_id=?",args.session)):
        if value is not None:
            where.append(cond)
            params.append(value)
    columns={r[1] for r in db.execute("PRAGMA table_info(requests)")}
    tier="cache_1h" if "cache_1h" in columns else "NULL"
    directory="cwd" if "cwd" in columns else "NULL"
    sql="""SELECT session_id,turn_id,model,effort,input_tokens,cached_input_tokens,
        cache_write_input_tokens,output_tokens,at,"""+tier+",rowid,"+directory+" FROM requests"
    if where:
        sql+=" WHERE "+" AND ".join(where)
    groups=defaultdict(lambda:[0]*7)
    cache={}
    for sid,tid,model,eff,inp,read,write,out,at,hour,rid,cwd in db.execute(sql,params):
        if (sid,tid) not in cache:
            cache[sid,tid]=alloc.get(db,sid,tid,history=include_history)
        entries=cache[sid,tid]
        provider="Claude Code" if sid.startswith("claude:") else "OpenCode" if sid.startswith("opencode:") else "Codex"
        missing=int(None in (inp,read,write,out) or (read or 0)+(write or 0)>(inp or 0))
        values=[max(0,(inp or 0)-(read or 0)-(write or 0)),read or 0,write or 0,out or 0]
        if (read or 0)+(write or 0)>(inp or 0):
            values=[inp or 0,0,0,out or 0]
        if detail:
            price,_=rates.quote(book.lookup(model,at,rid),inp,read,out,write,hour)
        day=datetime.fromisoformat(at).astimezone().date().isoformat()
        for (label,weight,source),part in zip(entries,split(values,[e[1] for e in entries])):
            chain=[label]
            while chain[-1] in tree and tree[chain[-1]] not in chain:
                chain.append(tree[chain[-1]])
            # A card added by hand keeps the category and project the turn had while it was card-less.
            bare=(sid,tid,alloc.DEFAULT) if source=="manual" and alloc.TASK.fullmatch(label) else None
            rules=[tags.get(k,(None,None)) for k in [scope(sid,tid),json.dumps([sid,tid,label]),
                   *([json.dumps(bare)] if bare else []),*chain,scope(sid)]]
            epic=chain[-1] if chain[-1] in epic_roots else labels.no_epic()
            default=label[9:] if label.startswith("category:") and label!=alloc.DEFAULT else labels.unclassified()
            guessed_project,guessed_work=history.get((sid,tid,label)) or history.get(bare,(None,None))
            if bare in overrides:
                guessed_project=overrides[bare]
            if source=="manual" and not alloc.TASK.fullmatch(label):
                guessed_project=guessed_work=None
            pr=next((projects[k] for k in chain if projects.get(k)),[guessed_project or oc_projects.get((sid,tid)) or directory_project(cwd,roots) or labels.no_project()])
            if (sid,tid,label) in overrides:
                pr=[overrides[sid,tid,label]]
            ms=next((m for m,w in rules if m),release(pr,day,cfg["releases"]))
            if args.milestone and args.milestone.casefold() not in (ms.casefold(),names.get(ms,"").casefold()):
                continue
            mix=next((w for m,w in rules if w),None)
            if not mix and guessed_work:
                mix=guessed_work
                if not source.startswith("history"):
                    source+=" / category history"
            mix=mix or {default:1}
            for work,counts in zip(mix,split(part,list(mix.values()))):
                extra=()
                if detail:
                    extra=(day,sid,tuple(pr))
                row=groups[ms,epic,provider,model,eff or "unknown",work,label,source,extra]
                if detail and price is not None:
                    row[5]+=float(price)*weight/sum(e[1] for e in entries)*mix[work]/sum(mix.values())
                    row[6]+=1
                elif detail:
                    row[4]|=2 if missing else 6
                for i,n in enumerate(counts):
                    row[i]+=n
                row[4]|=missing
    result=[]
    for (ms,epic,provider,model,eff,work,label,src,extra),counts in sorted(groups.items()):
        result.append(dict(epic=epic,epic_name=names.get(epic,epic),milestone=ms,milestone_name=names.get(ms,ms),provider=provider,model=model,
            effort=eff,work=work,task=label,task_name=labels.no_card() if label==alloc.DEFAULT else names.get(label,label),source=src,
            fresh=counts[0],cache_read=counts[1],cache_write=counts[2],output=counts[3],
            total=sum(counts[:4]),incomplete=bool(counts[4]&1)))
        if detail:
            result[-1].update(day=extra[0],chat=extra[1],project=extra[2],
                              usd=counts[5] if counts[6] else None,partial=bool(counts[4]&2),unpriced=bool(counts[4]&4))
    return result


def run(db,args):
    setup(db)
    if args.command=="track":
        return track(db,args)
    if args.command=="dashboard":
        from . import dashboard as tracker_dashboard
        return tracker_dashboard.build(db)
    if args.command=="tag":
        return tag(db,args)
    rows=breakdown(db,args)
    if args.json:
        print(json.dumps(rows,ensure_ascii=False,indent=2))
        return
    print(tr("Estimated split | local dates inclusive | cache counted once"))
    if not rows:
        print(tr("No matching data"))
        return
    for keys in [("milestone_name","milestone"),("epic_name","epic"),("provider","model","effort"),("work",),
                 ("provider","model","work"),()]:
        print(" / ".join(keys) or tr("Total"))
        totals=defaultdict(lambda:[0]*5)
        for row in rows:
            key=" / ".join(dict.fromkeys(row[k] for k in keys)) or tr("Sum")
            for i,k in enumerate(("fresh","cache_read","cache_write","output","total")):
                totals[key][i]+=row[k]
        for key,(f,r,w,o,t) in sorted(totals.items(),key=lambda x:-x[1][-1]):
            print(tr("  {key} | {total} | new {fresh} read {read} write {write} output {out}", key=key, total=f"{t:,}", fresh=f"{f:,}", read=f"{r:,}", write=f"{w:,}", out=f"{o:,}"))
    if any(row["incomplete"] for row in rows):
        print(tr("Note: some calls have incomplete counters. The sum covers known tokens."))

