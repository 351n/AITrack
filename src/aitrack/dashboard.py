from pathlib import Path
from datetime import datetime
import json
from types import SimpleNamespace
from . import allocations as alloc, brain, claude as tracker_claude, config, opencode as tracker_opencode, paths
from . import work


def cards():
    # Card status and vault path for Obsidian links. Store no card content.
    root, folder = brain.card_folder()
    result = {}
    if not folder:
        return result
    for f in folder.glob("*.md"):
        uid = f.stem.rpartition(" - ")[2]
        if not alloc.TASK.fullmatch(uid):
            continue
        status = ""
        try:
            with f.open(encoding="utf-8-sig") as src:
                if src.readline().strip() == "---":
                    for line in src:
                        line = line.strip()
                        if line == "---":
                            break
                        if line.startswith("status:"):
                            status = line[7:].strip().strip("'\"")
                            break
        except OSError:
            pass
        result[uid] = {"status": status, "vault": root.name, "file": f.relative_to(root).with_suffix("").as_posix()}
    return result


def build(db, sync=True):
    db.commit()
    if sync and config.source_enabled('claude'):
        tracker_claude.sync(db)
    db.execute("BEGIN")
    rows=work.breakdown(db,SimpleNamespace(start=None,end=None,milestone=None,session=None),True)
    original=work.breakdown(db,SimpleNamespace(start=None,end=None,milestone=None,session=None),True,False)
    check=db.execute("SELECT sum(coalesce(input_tokens,0)+coalesce(output_tokens,0)) FROM requests").fetchone()[0] or 0
    if any(check!=sum(r["total"] for r in group) for group in (original,rows)):
        raise ValueError("Token totals differ")
    db.commit()
    template=(Path(__file__).parent/"data"/"panel.html").read_text(encoding="utf-8-sig")
    data=json.dumps([rows,original],ensure_ascii=False,separators=(",",":")).replace("<","\\u003c")
    kw=json.dumps([[p,c] for c,p in config.load()["keywords"].items()],ensure_ascii=False,separators=(",",":")).replace("<","\\u003c")
    links=json.dumps(cards(),ensure_ascii=False,separators=(",",":")).replace("<","\\u003c")
    html=template.replace("__CARDS__",links).replace("__DATE__",datetime.now().strftime("%d.%m.%Y · %H:%M")).replace("__KW__",kw).replace("__DATA__",data)
    path=paths.data_dir()/"dashboard.html"
    tmp=path.with_suffix(".tmp")
    tmp.write_text(html,encoding="utf-8")
    tmp.replace(path)
    print(path,len(rows),check)

