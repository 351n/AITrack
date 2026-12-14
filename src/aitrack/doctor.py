"""`aitrack doctor`: one screen that says what works and what to fix."""
from __future__ import annotations

import sqlite3
import sys
from contextlib import closing

from . import __version__, brain, config, db, install, paths
from .i18n import tr

OK, WARN, FAIL = "ok", "warn", "fail"
PREFIX = {"codex": None, "claude": "claude:%", "opencode": "opencode:%"}


def checks() -> list[tuple[str, str, str]]:
    out: list[tuple[str, str, str]] = []
    add = lambda level, name, detail="": out.append((level, name, detail))
    add(OK if sys.version_info >= (3, 11) else FAIL, f"Python {sys.version.split()[0]}", "" if sys.version_info >= (3, 11) else tr("3.11+ required"))
    add(OK, f"aitrack {__version__}", tr("data: {path}", path=paths.data_dir()))
    try:
        cfg = config.load()
        add(OK if paths.config_file().exists() else WARN, "config.toml",
            str(paths.config_file()) if paths.config_file().exists() else tr("no file, using defaults (run aitrack setup)"))
    except Exception as exc:  # a broken TOML file must not hide the other checks
        cfg = config.DEFAULTS
        add(FAIL, "config.toml", tr("cannot be read: {error}", error=exc))
    try:
        with closing(db.connect()) as conn:
            add(OK, tr("database, schema {version}", version=db.version(conn)), tr("{n} model calls", n=conn.execute('SELECT count(*) FROM requests').fetchone()[0]))
            missing = conn.execute("""SELECT count(DISTINCT model) FROM requests r WHERE NOT EXISTS(
                SELECT 1 FROM price_versions p WHERE p.model=r.model AND p.since<=r.at)""").fetchone()[0]
            add(OK if not missing else WARN, tr("prices"),
                tr("all models priced") if not missing else tr("{n} models without a price: aitrack prices missing, then prices add", n=missing))
            for tool in install.TOOLS:
                if not cfg["sources"].get(tool, True):
                    add(OK, tr("{tool}: disabled in config.toml", tool=tool))
                    continue
                st = install.status(tool)
                if not install.detect()[tool]:
                    add(WARN, tr("{tool}: not found", tool=tool), tr("ignore this if you do not use it"))
                    continue
                if st.get("broken"):
                    add(FAIL, tr("{tool}: hooks file is damaged", tool=tool), str(st["file"]))
                    continue
                if st["legacy"]:
                    add(WARN, tr("{tool}: old tracker.py hooks", tool=tool), tr("remove them, or data would be counted twice"))
                prefix = PREFIX[tool]
                if prefix:
                    last = conn.execute("SELECT max(at) FROM requests WHERE session_id LIKE ?", (prefix,)).fetchone()[0]
                else:
                    last = conn.execute("SELECT max(at) FROM requests WHERE session_id NOT LIKE 'claude:%' AND session_id NOT LIKE 'opencode:%'").fetchone()[0]
                if st["installed"]:
                    add(OK, tr("{tool}: hooks installed", tool=tool), tr("last record: {when}", when=last[:16].replace('T', ' ') + " UTC" if last else tr("none yet")))
                else:
                    add(WARN, tr("{tool}: no hooks", tool=tool), tr("run aitrack setup"))
            if install.detect()["codex"] and install.codex_feature_enabled() is not True:
                add(WARN, tr("codex: hooks feature is off"), tr("add [features] codex_hooks = true to Codex config.toml and approve the hooks in Settings → Hooks"))
    except (sqlite3.Error, RuntimeError) as exc:
        add(FAIL, "baza", str(exc))
    root, folder = brain.card_folder()
    if folder:
        add(OK, tr("task cards"), tr("{n} files in {folder}", n=sum(1 for _ in folder.glob('*.md')), folder=folder))
    else:
        add(OK, tr("task cards"), tr("not enabled; grouping by project and category works without them"))
    page = paths.data_dir() / "dashboard.html"
    add(OK if page.exists() else WARN, tr("report"), str(page) if page.exists() else tr("not built yet: aitrack dashboard --open"))
    return out


def run() -> int:
    LABEL = {OK: tr("OK") + "  ", WARN: tr("WARN"), FAIL: tr("FAIL")}
    rows = checks()
    for level, name, detail in rows:
        print(f"[{LABEL[level]}] {name}" + (f" — {detail}" if detail else ""))
    bad = sum(1 for r in rows if r[0] == FAIL)
    warn = sum(1 for r in rows if r[0] == WARN)
    print(tr("\nSummary: errors {bad}, warnings {warn}", bad=bad, warn=warn))
    return 1 if bad else 0
