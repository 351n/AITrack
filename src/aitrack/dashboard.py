from pathlib import Path
from datetime import datetime
import json
from types import SimpleNamespace
from . import allocations as alloc, brain, claude as tracker_claude, codex as tracker_codex, config, opencode as tracker_opencode, paths
from . import work
from . import i18n, labels, rates
import re
import sqlite3
import sys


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


_TEXT = re.compile(r'>([^<>]+)<|((?:title|placeholder|aria-label)=")([^"]*)"')


def localise_html(markup: str, catalog: dict) -> str:
    """Translate the static text and attributes of the template (the part before the script)."""
    def one(text):
        core = text.strip()
        out = catalog.get(core)
        return text.replace(core, out) if out and isinstance(out, str) else text
    def sub(m):
        if m.group(1) is not None:
            return ">" + one(m.group(1)) + "<"
        return m.group(2) + one(m.group(3)) + '"'
    return _TEXT.sub(sub, markup)


def render(template: str, replacements: dict) -> str:
    head, sep, script = template.partition("<script>")
    code = i18n.lang()
    catalog = i18n.catalog(code)
    if catalog:
        head = localise_html(head, catalog)
    script = sep + script
    esc = lambda o: json.dumps(o, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    out = head + script
    out = out.replace("__LB__", esc(labels.all_labels())).replace("__LG__", code)
    out = out.replace("__DICT__", esc({k: v for k, v in catalog.items() if isinstance(v, str)}))
    for key, value in replacements.items():
        out = out.replace(key, value)
    return out


def build(db, sync=True):
    db.commit()
    if sync and config.source_enabled('claude'):
        tracker_claude.sync(db)
    if sync and config.source_enabled('codex'):
        try:
            tracker_codex.sync(db)
        except (OSError,ValueError,sqlite3.Error) as err:  # the report matters more than the recovery
            print("Codex sync unavailable:",type(err).__name__,file=sys.stderr)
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
    prices=json.dumps(rates.versions(db),ensure_ascii=False,separators=(",",":")).replace("<","\\u003c")
    stamp=datetime.now().strftime("%d.%m.%Y · %H:%M" if i18n.lang()=="pl" else "%Y-%m-%d · %H:%M")
    html=render(template,{"__CARDS__":links,"__DATE__":stamp,"__KW__":kw,"__PRICES__":prices,"__DATA__":data})
    path=paths.data_dir()/"dashboard.html"
    tmp=path.with_suffix(".tmp")
    tmp.write_text(html,encoding="utf-8")
    tmp.replace(path)
    print(path,len(rows),check)

