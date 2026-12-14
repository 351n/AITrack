"""`aitrack doctor`: one screen that says what works and what to fix."""
from __future__ import annotations

import sqlite3
import sys
from contextlib import closing

from . import __version__, brain, config, db, install, paths

OK, WARN, FAIL = "OK  ", "UWAGA", "BŁĄD"
PREFIX = {"codex": None, "claude": "claude:%", "opencode": "opencode:%"}


def checks() -> list[tuple[str, str, str]]:
    out: list[tuple[str, str, str]] = []
    add = lambda level, name, detail="": out.append((level, name, detail))
    add(OK if sys.version_info >= (3, 11) else FAIL, f"Python {sys.version.split()[0]}", "" if sys.version_info >= (3, 11) else "wymagany 3.11+")
    add(OK, f"aitrack {__version__}", f"dane: {paths.data_dir()}")
    try:
        cfg = config.load()
        add(OK if paths.config_file().exists() else WARN, "config.toml",
            str(paths.config_file()) if paths.config_file().exists() else "brak pliku, używam ustawień domyślnych (uruchom aitrack setup)")
    except Exception as exc:  # a broken TOML file must not hide the other checks
        cfg = config.DEFAULTS
        add(FAIL, "config.toml", f"nie da się odczytać: {exc}")
    try:
        with closing(db.connect()) as conn:
            add(OK, f"baza, schemat {db.version(conn)}", f"{conn.execute('SELECT count(*) FROM requests').fetchone()[0]} wywołań modeli")
            missing = conn.execute("""SELECT count(DISTINCT model) FROM requests r WHERE NOT EXISTS(
                SELECT 1 FROM price_versions p WHERE p.model=r.model AND p.since<=r.at)""").fetchone()[0]
            add(OK if not missing else WARN, "ceny",
                "wszystkie modele wycenione" if not missing else f"{missing} modeli bez ceny: aitrack prices missing, potem prices add")
            for tool in install.TOOLS:
                if not cfg["sources"].get(tool, True):
                    add(OK, f"{tool}: wyłączony w config.toml")
                    continue
                st = install.status(tool)
                if not install.detect()[tool]:
                    add(WARN, f"{tool}: nie znaleziono", "pomiń, jeśli z niego nie korzystasz")
                    continue
                if st.get("broken"):
                    add(FAIL, f"{tool}: uszkodzony plik hooków", str(st["file"]))
                    continue
                if st["legacy"]:
                    add(WARN, f"{tool}: stare hooki tracker.py", "usuń je, bo dane liczyłyby się podwójnie")
                prefix = PREFIX[tool]
                if prefix:
                    last = conn.execute("SELECT max(at) FROM requests WHERE session_id LIKE ?", (prefix,)).fetchone()[0]
                else:
                    last = conn.execute("SELECT max(at) FROM requests WHERE session_id NOT LIKE 'claude:%' AND session_id NOT LIKE 'opencode:%'").fetchone()[0]
                if st["installed"]:
                    add(OK, f"{tool}: hooki zainstalowane", f"ostatni zapis: {last[:16].replace('T', ' ') if last else 'jeszcze brak'}")
                else:
                    add(WARN, f"{tool}: brak hooków", "uruchom aitrack setup")
            if install.detect()["codex"] and install.codex_feature_enabled() is not True:
                add(WARN, "codex: wyłączone hooki", "dodaj [features] codex_hooks = true w config.toml Codexa i zatwierdź hooki w Settings → Hooks")
    except (sqlite3.Error, RuntimeError) as exc:
        add(FAIL, "baza", str(exc))
    root, folder = brain.card_folder()
    if folder:
        add(OK, "karty zadań", f"{sum(1 for _ in folder.glob('*.md'))} plików w {folder}")
    else:
        add(OK, "karty zadań", "niewłączone; podział według projektu i kategorii działa bez nich")
    page = paths.data_dir() / "dashboard.html"
    add(OK if page.exists() else WARN, "raport", str(page) if page.exists() else "jeszcze nie zbudowany: aitrack dashboard --open")
    return out


def run() -> int:
    rows = checks()
    for level, name, detail in rows:
        print(f"[{level}] {name}" + (f" — {detail}" if detail else ""))
    bad = sum(1 for r in rows if r[0] == FAIL)
    warn = sum(1 for r in rows if r[0] == WARN)
    print(f"\nPodsumowanie: błędy {bad}, uwagi {warn}")
    return 1 if bad else 0
