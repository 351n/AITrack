"""Single entry point: `aitrack <command>`."""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import webbrowser
from contextlib import closing
from pathlib import Path

from . import __version__, config, paths


def _ask(question: str, default: bool = True, assume_yes: bool = False) -> bool:
    if assume_yes:
        return True
    if not sys.stdin.isatty():
        return default
    answer = input(f"{question} [{'T/n' if default else 't/N'}] ").strip().lower()
    return default if not answer else answer in ("t", "tak", "y", "yes")


def _enabled(name: str) -> bool:
    try:
        return config.source_enabled(name)
    except Exception:
        return True


def cmd_setup(args) -> int:
    from . import db, install, opencode, claude
    paths.data_dir().mkdir(parents=True, exist_ok=True)
    created = config.write_default()
    if args.vault:
        text = paths.config_file().read_text(encoding="utf-8")
        text = text.replace('vault = ""', "vault = " + json.dumps(str(Path(args.vault).expanduser())), 1)
        paths.config_file().write_text(text, encoding="utf-8")
    print(f"Dane i konfiguracja: {paths.data_dir()}" + (" (utworzono config.toml)" if created else ""))
    with closing(db.connect()) as conn:
        print(f"Baza gotowa, schemat {db.version(conn)}.")
    found = install.detect()
    chosen = [t for t in (args.only.split(",") if args.only else install.TOOLS) if t in install.TOOLS]
    for tool in chosen:
        if not found[tool]:
            print(f"- {tool}: nie znaleziono, pomijam")
            continue
        if not _ask(f"Podłączyć {tool}?", True, args.yes):
            continue
        for note in install.install(tool, args.dry_run):
            print(f"  {note}")
    if not args.dry_run and not args.no_import:
        with closing(db.connect()) as conn:
            if found["claude"] and "claude" in chosen and _ask("Wczytać dotychczasową historię Claude Code?", True, args.yes):
                added, skipped = claude.sync(conn, full=True) or (0, 0)
            if found["opencode"] and "opencode" in chosen and _ask("Wczytać dotychczasową historię OpenCode?", True, args.yes):
                added, skipped = opencode.sync(conn)
                print(f"  OpenCode: dodano {added}, pominięto niekompletnych {skipped}")
    print("\nGotowe. Sprawdź stan: aitrack doctor. Raport: aitrack dashboard --open. Edytor: aitrack edit.")
    return 0


def cmd_uninstall(args) -> int:
    from . import install
    for tool in install.TOOLS:
        if _ask(f"Usunąć hooki {tool}?", True, args.yes):
            for note in install.uninstall(tool, args.dry_run):
                print(f"  {note}")
    print(f"Dane zostają w {paths.data_dir()}. Usuń ten katalog ręcznie, jeśli nie są potrzebne.")
    return 0


def cmd_demo(args) -> int:
    from . import demo
    page = demo.build()
    print("Przykładowy raport:", page)
    if args.open:
        webbrowser.open(Path(page).as_uri())
    return 0


def cmd_export(args) -> int:
    from . import transfer
    print("Zapisano:", transfer.export(Path(args.path)))
    return 0


def cmd_import(args) -> int:
    from . import transfer
    for note in transfer.import_(Path(args.path), args.replace):
        print(note)
    return 0


def build_parser():
    parser = argparse.ArgumentParser(prog="aitrack", description="Lokalny licznik zużycia tokenów i ekwiwalentu API")
    parser.add_argument("--version", action="version", version=f"aitrack {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("setup", help="Kreator: konfiguracja, hooki, import historii")
    p.add_argument("--yes", action="store_true", help="Bez pytań")
    p.add_argument("--dry-run", action="store_true", help="Pokaż zmiany bez zapisu")
    p.add_argument("--only", help="Lista narzędzi, np. codex,claude")
    p.add_argument("--vault", help="Folder z kartami zadań (np. vault Obsidiana)")
    p.add_argument("--no-import", action="store_true", help="Nie wczytuj historii")
    p = sub.add_parser("uninstall", help="Zdejmij hooki (dane zostają)")
    p.add_argument("--yes", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    sub.add_parser("doctor", help="Sprawdź instalację")
    sub.add_parser("edit", help="Raport z edytorem (lokalny serwer)").add_argument("--no-browser", action="store_true")
    sub.add_parser("demo", help="Przykładowe dane i raport").add_argument("--open", action="store_true")
    sub.add_parser("export", help="Kopia danych do pliku zip").add_argument("path")
    p = sub.add_parser("import", help="Przywróć dane z pliku zip")
    p.add_argument("path")
    p.add_argument("--replace", action="store_true")
    sub.add_parser("hook", help="Hook Codexa (JSON ze stdin)")
    sub.add_parser("claude-hook", help="Hook Claude Code (JSON ze stdin)")
    sub.add_parser("opencode-sync", help="Wczytaj nowe dane OpenCode")
    sub.add_parser("claude-sync", help="Wczytaj dane Claude Code").add_argument("--full", action="store_true")
    p = sub.add_parser("report", help="Krótki raport tekstowy")
    p.add_argument("--last", action="store_true")
    p.add_argument("--days", type=int, default=7)
    p.add_argument("--session")
    return parser


QUIET = ("hook", "claude-hook", "claude-sync")
SYNC_FIRST = ("opencode-sync", "dashboard", "breakdown", "tasks", "turns", "report")


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    if argv[:1] == ["edit"]:
        from . import server
        return server.main(argv[1:])
    parser = build_parser()
    if argv[:1] and argv[0] not in QUIET and argv[0] not in ("setup", "uninstall", "doctor", "edit", "demo", "export", "import", "report", "-h", "--help", "--version"):
        from . import allocations as alloc, rates, work
        sub = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
        work.parser(sub)
        alloc.parser(sub)
        rates.parser(sub)
    args = parser.parse_args(argv)
    simple = {"setup": cmd_setup, "uninstall": cmd_uninstall, "demo": cmd_demo, "export": cmd_export, "import": cmd_import}
    if args.command in simple:
        return simple[args.command](args) or 0
    if args.command == "doctor":
        from . import doctor
        return doctor.run()

    from . import core, db
    if args.command == "hook":
        if _enabled("codex"):
            core.run_hook()
        return 0
    if args.command in ("claude-hook", "claude-sync"):
        from . import claude
        try:
            with closing(db.connect()) as conn, conn:
                conn.commit()
                if args.command == "claude-hook":
                    if _enabled("claude"):
                        claude.sync(conn, json.load(sys.stdin))
                else:
                    claude.sync(conn, full=args.full)
        except Exception as exc:
            if args.command == "claude-hook":
                print("AITrack:", type(exc).__name__, file=sys.stderr)  # never break the user's session
                return 0
            parser.error(str(exc))
        return 0

    if args.command in SYNC_FIRST and not getattr(args, "last", False) and _enabled("opencode"):
        from . import opencode
        try:
            with closing(db.connect()) as conn, conn:
                conn.commit()
                added, skipped = opencode.sync(conn)
                if args.command == "opencode-sync":
                    print(f"OpenCode | dodano {added} | bez kompletnych liczników {skipped}")
                    return 0
        except (OSError, ValueError, sqlite3.Error) as err:
            if args.command == "opencode-sync":
                parser.error(str(err))
            print("OpenCode sync unavailable:", type(err).__name__, file=sys.stderr)
    elif args.command == "opencode-sync":
        return 0
    try:
        if args.command == "report":
            core.run_report(args)
        elif args.command in ("prices", "tasks", "turns", "assign"):
            from . import allocations as alloc, rates
            with closing(db.connect()) as conn, conn:
                (rates if args.command == "prices" else alloc).run(conn, args)
        else:
            from . import work
            with closing(db.connect()) as conn, conn:
                work.run(conn, args)
            if args.command == "dashboard" and args.open:
                webbrowser.open((paths.data_dir() / "dashboard.html").as_uri())
    except (ValueError, sqlite3.Error, RuntimeError) as exc:
        parser.error(str(exc))
    return 0
