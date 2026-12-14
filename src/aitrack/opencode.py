"""Read only finalized local OpenCode v2 counters. No prompt, response or tool contents."""
from pathlib import Path
from contextlib import closing
from datetime import datetime,timezone
import sqlite3
from . import paths

QUERY="""
SELECT m.session_id,m.id,m.type,m.time_created,
json_extract(m.data,'$.model.id'),json_extract(m.data,'$.model.providerID'),
json_extract(m.data,'$.tokens.input'),json_extract(m.data,'$.tokens.output'),
json_extract(m.data,'$.tokens.reasoning'),json_extract(m.data,'$.tokens.cache.read'),
json_extract(m.data,'$.tokens.cache.write'),s.directory,
json_extract(m.data,'$.time.completed')
FROM session_message m JOIN session_v2 s ON s.id=m.session_id
WHERE m.type IN ('user','assistant') AND s.fork_session_id IS NULL
ORDER BY m.session_id,m.seq
"""



import json
import re
from collections import defaultdict, Counter

def context(src,records):
    """Use only project fields, successful tool types and file paths from tool inputs."""
    projects={}
    if src.execute("SELECT 1 FROM sqlite_master WHERE name='project'").fetchone():
        for sid,name,repo in src.execute("""SELECT s.id,p.name,p.worktree FROM session_v2 s
                JOIN project p ON s.project_id=p.id WHERE s.fork_session_id IS NULL"""):
            if name and name.strip():
                projects[sid]=name.strip()
            elif repo and Path(repo).name and Path(repo)!=Path.home():
                projects[sid]=Path(repo).name
    turns={}
    keys={}
    signals=defaultdict(Counter)
    tasks=defaultdict(set)
    variants={}
    for sid,mid,kind,*rest in records:
        if kind=="user":
            turns[sid]=mid
        elif rest[-1] is not None:
            keys[sid,mid]=(sid,turns.get(sid,mid))
    for sid,mid,level in src.execute("""SELECT session_id,id,json_extract(data,'$.model.variant')
            FROM session_message WHERE type='assistant'"""):
        if level in ("minimal","low","medium","high","xhigh","max","ultra"):
            variants[sid,mid]=level
    for sid,mid,name,patch,path,action in src.execute("""
        SELECT m.session_id,m.id,json_extract(c.value,'$.name'),
               CASE WHEN json_extract(c.value,'$.name')='patch'
                    THEN json_extract(c.value,'$.state.input.patchText') END,
               json_extract(c.value,'$.state.input.path'),json_extract(c.value,'$.state.input.action')
        FROM session_message m,json_each(m.data,'$.content') c
        WHERE m.type='assistant' AND c.type='object' AND json_extract(c.value,'$.type')='tool'
          AND json_extract(c.value,'$.state.status')='completed'"""):
        k=keys.get((sid,mid))
        if not k:continue
        score=signals[k]
        if name=='obsidian_brain' and action=='write':
            score['dokumentacja']+=2
        if name in ('read','grep','shell','execute'):
            score['analiza']+=1
        files=re.findall(r'(?m)^\*\*\* (?:Add|Update|Delete) File: (.+)$',patch or '') if name=='patch' else []
        if name in ('edit','write') and path:
            files.append(path)
        for f in files:
            f=f.strip().lower().replace('\\','/')
            match=re.search(r'(task-[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12})\.md$',f)
            if match:
                tasks[k].add(match[1])
                continue
            ext=Path(f).suffix
            if re.search(r'qa[-_.]|test[s.-]|/tests?/',f):
                score['testy']+=1
            if ext in ('.md','.rst','.txt'):
                score['dokumentacja']+=1
            elif ext in ('.ps1','.sh','.bat','.cmd'):
                score['narzedzia']+=1
            elif ext in ('.blend','.fbx','.obj'):
                score['3d']+=1
            elif ext in ('.anim','.controller'):
                score['animacje']+=1
            elif ext in ('.png','.svg','.webp'):
                score['2d']+=1
            elif ext:
                score['kod']+=1
    result=[]
    for k in sorted(set(keys.values())):
        sid,tid=k
        score=signals[k]
        analysis=score.pop('analiza',0)
        if not score:
            score['analiza' if analysis else 'konsultacja']=1
        mix=dict(score.most_common(3))
        for label in sorted(tasks[k]) or ['category:bez-karty']:
            result.append(('opencode:'+sid,tid,label,projects.get(sid),json.dumps(mix,sort_keys=True)))
    return result,variants

def sync(db,path=None):
    path=path or paths.opencode_db()
    if not path.is_file():
        return 0,0
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True,timeout=3)) as src:
        src.execute("PRAGMA query_only=ON")
        records=src.execute(QUERY).fetchall()
        info,variants=context(src,records)
    db.execute("""CREATE TABLE IF NOT EXISTS opencode_context(
        session TEXT,turn TEXT,label TEXT,project TEXT,work TEXT,PRIMARY KEY(session,turn,label))""")
    db.execute("""CREATE TABLE IF NOT EXISTS opencode_ids(
        sid TEXT,mid TEXT,rid INTEGER UNIQUE,provider TEXT,PRIMARY KEY(sid,mid))""")
    turns={}
    added=skipped=0
    with db:
        db.execute("BEGIN IMMEDIATE")
        old=set(db.execute("SELECT session,turn,label,project,work FROM opencode_context"))
        current=set(info)
        touched={(s,t) for s,t,l,p,w in current}
        db.executemany("DELETE FROM opencode_context WHERE session=? AND turn=? AND label=?",
            [(s,t,l) for s,t,l,p,w in old-current if (s,t) in touched])
        db.executemany("INSERT INTO opencode_context VALUES(?,?,?,?,?)",current-old)
        seen=set(db.execute("SELECT sid,mid FROM opencode_ids"))
        for sid,mid,kind,ts,model,provider,fresh,out,reason,read,write,cwd,end in records:
            if kind=="user":
                turns[sid]=mid
                continue
            if (sid,mid) in seen or end is None:
                continue
            if not model or any(type(n)!=int or n<0 for n in (fresh,out,reason,read,write,ts)):
                skipped+=1
                continue
            at=datetime.fromtimestamp(ts/1000,timezone.utc).isoformat()
            row=db.execute("""INSERT INTO requests(at,session_id,turn_id,model,status,input_tokens,
                cached_input_tokens,cache_write_input_tokens,output_tokens,reasoning_output_tokens,
                cwd,effort,effort_source) VALUES(?,?,?,?,'completed',?,?,?,?,?,?,'unknown','unknown')""",
                (at,'opencode:'+sid,turns.get(sid,mid),model,fresh+read+write,read,write,out+reason,reason,cwd))
            db.execute("INSERT INTO opencode_ids VALUES(?,?,?,?)",(sid,mid,row.lastrowid,provider))
            added+=1
        if variants:
            db.executemany("""UPDATE requests SET effort=?,effort_source='opencode-variant'
                WHERE id=(SELECT rid FROM opencode_ids WHERE sid=? AND mid=?)
                AND (effort IS NULL OR effort='unknown')""",[(v,s,m) for (s,m),v in variants.items()])
    return added,skipped
