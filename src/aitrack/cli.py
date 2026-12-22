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
from .i18n import tr


def _ask(question: str, default: bool = True, assume_yes: bool = False) -> bool:
    if assume_yes:
        return True
    if not sys.stdin.isatty():
        return default
    answer = input(f"{question} {tr('[Y/n]') if default else tr('[y/N]')} ").strip().lower()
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
    print(tr("Data and configuration: {path}", path=paths.data_dir()) + (tr(" (config.toml created)") if created else ""))
    with closing(db.connect()) as conn:
        print(tr("Database ready, schema {version}.", version=db.version(conn)))
    found = install.detect()
    chosen = [t for t in (args.only.split(",") if args.only else install.TOOLS) if t in install.TOOLS]
    for tool in chosen:
        if not found[tool]:
            print(tr("- {tool}: not found, skipping", tool=tool))
            continue
        if not _ask(tr("Connect {tool}?", tool=tool), True, args.yes):
            continue
        for note in install.install(tool, args.dry_run):
            print(f"  {note}")
    if not args.dry_run and not args.no_import:
        with closing(db.connect()) as conn:
            if found["claude"] and "claude" in chosen and _ask(tr("Import existing Claude Code history?"), True, args.yes):
                added, skipped = claude.sync(conn, full=True) or (0, 0)
            if found["opencode"] and "opencode" in chosen and _ask(tr("Import existing OpenCode history?"), True, args.yes):
                added, skipped = opencode.sync(conn)
                print(tr("  OpenCode: added {added}, skipped incomplete {skipped}", added=added, skipped=skipped))
    print(tr("\nDone. Check the state with: aitrack doctor. Open the app (report and editor): aitrack."))
    return 0


def cmd_uninstall(args) -> int:
    from . import install
    for tool in install.TOOLS:
        if _ask(tr("Remove {tool} hooks?", tool=tool), True, args.yes):
            for note in install.uninstall(tool, args.dry_run):
                print(f"  {note}")
    print(tr("Your data stays in {path}. Delete that folder manually if you do not need it.", path=paths.data_dir()))
    return 0


def cmd_demo(args) -> int:
    from . import demo
    page = demo.build()
    print(tr("Sample report:"), page)
    if args.open:
        webbrowser.open(Path(page).as_uri())
    return 0


def cmd_export(args) -> int:
    from . import transfer
    print(tr("Saved:"), transfer.export(Path(args.path)))
    return 0


def cmd_import(args) -> int:
    from . import transfer
    for note in transfer.import_(Path(args.path), args.replace):
        print(note)
    return 0


def build_parser():
    parser = argparse.ArgumentParser(prog="aitrack", description=tr("Local token usage and API-equivalent cost tracker"))
    parser.add_argument("--version", action="version", version=f"aitrack {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("setup", help=tr("Wizard: configuration, hooks, history import"))
    p.add_argument("--yes", action="store_true", help=tr("No questions"))
    p.add_argument("--dry-run", action="store_true", help=tr("Show changes without writing"))
    p.add_argument("--only", help=tr("Tools to set up, e.g. codex,claude"))
    p.add_argument("--vault", help=tr("Folder with task cards (e.g. an Obsidian vault)"))
    p.add_argument("--no-import", action="store_true", help=tr("Do not import history"))
    p = sub.add_parser("uninstall", help=tr("Remove hooks (data stays)"))
    p.add_argument("--yes", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    sub.add_parser("doctor", help=tr("Check the installation"))
    sub.add_parser("open", aliases=["edit"], help=tr("Open the app: report and editor (also: aitrack with no command)")).add_argument("--no-browser", action="store_true")
    sub.add_parser("demo", help=tr("Sample data and report")).add_argument("--open", action="store_true")
    sub.add_parser("export", help=tr("Back up data to a zip file")).add_argument("path")
    p = sub.add_parser("import", help=tr("Restore data from a zip file"))
    p.add_argument("path")
    p.add_argument("--replace", action="store_true")
    sub.add_parser("hook", help=tr("Codex hook (JSON on stdin)"))
    sub.add_parser("claude-hook", help=tr("Claude Code hook (JSON on stdin)"))
    sub.add_parser("opencode-sync", help=tr("Import new OpenCode data"))
    sub.add_parser("claude-sync", help=tr("Import Claude Code data")).add_argument("--full", action="store_true")
    sub.add_parser("codex-sync", help=tr("Import Codex calls the hook missed from its session logs")).add_argument(
        "--from", dest="start", metavar="ISO", help=tr("Import calls from this date on and remember it for later refreshes"))
    p = sub.add_parser("report", help=tr("Short text report"))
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
    if not argv or argv == ["--no-browser"] or argv[0] in ("open", "edit"):  # one app: the report with its editor
        from . import server
        return server.main(argv if argv[:1] == ["--no-browser"] else argv[1:])
    parser = build_parser()
    if argv[:1] and argv[0] not in QUIET and argv[0] not in ("setup", "uninstall", "doctor", "open", "edit", "demo", "export", "import", "report", "-h", "--help", "--version"):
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

    if args.command == "codex-sync":
        from . import codex
        if not _enabled("codex"):
            print(tr("{tool}: disabled in config.toml", tool="codex"))
            return 0
        try:
            with closing(db.connect()) as conn:
                if args.start:
                    codex.set_boundary(conn, args.start)
                since = codex.boundary(conn)
                if since is None:
                    parser.error(tr("Set the first day to import, for example: aitrack codex-sync --from 2026-01-31"))
                added, skipped = codex.sync(conn)
                print(tr("Codex logs since {since} | added {added} | skipped incomplete entries {skipped}",
                         since=since.isoformat(timespec="minutes"), added=added, skipped=skipped))
        except (OSError, ValueError, sqlite3.Error) as err:
            parser.error(str(err))
        return 0

    if args.command in SYNC_FIRST and not getattr(args, "last", False) and _enabled("opencode"):
        from . import opencode
        try:
            with closing(db.connect()) as conn, conn:
                conn.commit()
                added, skipped = opencode.sync(conn)
                if args.command == "opencode-sync":
                    print(tr("OpenCode | added {added} | without complete counters {skipped}", added=added, skipped=skipped))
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
                from . import server
                return server.main(["--built"])
    except (ValueError, sqlite3.Error, RuntimeError) as exc:
        parser.error(str(exc))
    return 0
