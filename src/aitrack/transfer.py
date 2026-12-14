"""Export and import everything the user owns as one zip: database and configuration."""
from __future__ import annotations

import json
import shutil
import sqlite3
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

from . import __version__, db, paths
from .i18n import tr


def export(target: Path) -> Path:
    target = Path(target)
    if target.is_dir():
        target = target / f"aitrack-{datetime.now():%Y%m%d-%H%M%S}.zip"
    with db.connect() as conn, tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "usage.sqlite3"
        out = sqlite3.connect(copy)
        try:
            conn.backup(out)
        finally:
            out.close()
        schema = db.version(conn)
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(copy, "usage.sqlite3")
            if paths.config_file().exists():
                z.write(paths.config_file(), "config.toml")
            z.writestr("manifest.json", json.dumps({"aitrack": __version__, "schema": schema,
                                                     "exported": datetime.now().isoformat(timespec="seconds")}))
    conn.close()
    return target


def import_(source: Path, replace: bool = False) -> list[str]:
    source = Path(source)
    notes = []
    with zipfile.ZipFile(source) as z:
        names = set(z.namelist())
        if "usage.sqlite3" not in names or "manifest.json" not in names:
            raise ValueError(tr("This is not an aitrack archive."))
        manifest = json.loads(z.read("manifest.json"))
        if manifest.get("schema", 0) > db.LATEST:
            raise ValueError(tr("The archive comes from a newer aitrack. Update the program."))
        home = paths.data_dir()
        home.mkdir(parents=True, exist_ok=True)
        live = home / "usage.sqlite3"
        if live.exists():
            if not replace:
                raise ValueError(tr("A database already exists. Use --replace to overwrite it (a backup is made)."))
            kept = home / "backups"
            kept.mkdir(exist_ok=True)
            shutil.copy2(live, kept / f"usage-before-import-{datetime.now():%Y%m%d-%H%M%S}.sqlite3")
            notes.append(tr("previous database backed up in backups/"))
        for suffix in ("-wal", "-shm"):
            (home / f"usage.sqlite3{suffix}").unlink(missing_ok=True)
        live.write_bytes(z.read("usage.sqlite3"))
        if "config.toml" in names and not paths.config_file().exists():
            paths.config_file().write_bytes(z.read("config.toml"))
            notes.append(tr("restored config.toml"))
    db.connect().close()  # migrate to the current schema
    notes.append(tr("database imported"))
    return notes
