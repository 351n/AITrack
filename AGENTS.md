# AITrack: agent instructions

AITrack is a local counter of tokens and API-cost equivalent for Codex, Claude Code and OpenCode. It is a Python package (`src/aitrack`), standard library only, Python 3.11+. The report is a static HTML file and the editor is a local server on `127.0.0.1`. The user-facing description is in `README.md` (Polish: `README.pl.md`).

## How to start

1. Read this file and `README.md`, then only the part of the code the task touches.
2. Keep the change small and covered by a test. Do not rework unrelated modules.
3. Before finishing, run the tests (below) and say what was and was not checked.

## Code map (`src/aitrack/`)

- `cli.py`: the single entry point (`aitrack ...`), command routing.
- `paths.py`, `config.py`, `brain.py`: file locations, `config.toml`, optional task cards. No other layer hardcodes paths.
- `db.py`: connection and migrations (`PRAGMA user_version`, a copy in `backups/` before a migration).
- `core.py`: the Codex hook handler and text reports.
- `codex.py`: recovers calls the Codex hook missed from session logs, only from the date the user set; matches hook rows by session, turn and counters.
- `claude.py`, `opencode.py`: importers from local logs and the OpenCode database (counters only).
- `rates.py` + `data/prices.json`: the price list versioned in time and the catalogue shipped with the package.
- `allocations.py`, `work.py`: splitting turns into cards, categories, projects and milestones (`breakdown`).
- `dashboard.py` + `data/panel.html`: report build. The template is filled in for `__DATA__`, `__CARDS__`, `__DATE__`, `__KW__`, `__LB__`, `__LG__`, `__DICT__`, `__PRICES__`. The app shows the views `report`, `editor`, `cards` and `prices` (`data-view`), the static file only the report.
- `server.py`: the editor. Validates requests and calls the CLI as a subprocess with an argument list.
- `install.py`, `doctor.py`, `transfer.py`, `demo.py`: hook setup, diagnostics, export/import, demo data.
- `i18n.py`, `labels.py` + `data/locales/pl.json`: localisation (see below).

## Rules you must not break

- **Privacy.** Store only counters, model names, dates, identifiers and the project directory. Never the content of conversations, prompts, code or task cards. Do not add networking or telemetry.
- **Price history is immutable.** A new price version applies from its own date and does not reprice older calls (see `rates.sync_catalog` and `prices add`).
- **Changes to user files are reversible.** `install.py` makes an `*.aitrack-backup-*` copy, recognises its own entries by `-m aitrack` and leaves other hooks alone. A hook must never interrupt the user's work: telemetry errors go to stderr.
- **Database schema.** A structural change is a new migration in `db.MIGRATIONS` plus a bump of `db.LATEST`, never an edit of an existing one. Stay compatible with old databases and add a test.
- **The data directory is `~/.aitrack`, not `%LOCALAPPDATA%`.** Apps packaged as MSIX (for example the desktop Claude app) see a virtualised copy of AppData, so hooks from different programs would write to different databases.
- **The editor is local.** `127.0.0.1` only, a token, `Host` and `Origin` checks, no shell. New actions go through `server.command()` with field validation.
- **No personal data in the repository**: no paths, project names, card names or vaults. Tests use synthetic data.
- Dependencies: no new packages unless there is a strong reason.
- The version lives in `pyproject.toml` and `src/aitrack/__init__.py`. Bump both and add an entry to `CHANGELOG.md`.

## Localisation

The interface is English by default and Polish as a second language. The setting is `language` in `config.toml` (`en`, `pl`, `auto`), overridden by the `AITRACK_LANG` environment variable.

- **The English source text is the key.** Python: `tr("Text {name}", name=...)` and `trn("one item", "{n} items", n)` from `aitrack.i18n`. The panel: `_('Text {name}', {name: x})` in `data/panel.html`, and plain text and the `title`/`placeholder`/`aria-label` attributes in the static HTML are translated at build time by `dashboard.render`.
- A translation is an entry in `data/locales/pl.json` (`"English": "Polski"`). A plural entry is a list `[one, few, many]` and its key is the singular text. Keep the same `{placeholders}` in every form.
- Never concatenate sentences from fragments, and do not use f-strings as keys: a key must be a literal so the parity test can find it. Put the whole sentence in one string with placeholders.
- Language-dependent default names (unclassified, "No project", "no-milestone", ...) come from `labels.py`. The stored internal ids (for example `category:bez-karty`) never change, only their display names do. Do not compare display names in code: compare ids, or in the panel use the injected `LB` object.
- Numbers and money go through `i18n.number` / `rates.money` (Python) and `LOC` / `toLocaleString` (panel).
- Agent-facing text, such as the reason a hook gives to the model, stays in English and is not translated.
- `tests/test_i18n.py` fails when a source string has no Polish entry, when a placeholder differs, or when an entry is stale. Run it after any text change.
- To add a language: add `data/locales/<code>.json`, add the code to `i18n.SUPPORTED`, add the keyword defaults in `config.py`, and extend the render test.

## Tests

```powershell
$env:PYTHONPATH = "src"; python -X utf8 -m unittest discover -s tests
```

- Tests inherit from `tests/helpers.py::Sandbox`, which points every path at a temporary directory (`AITRACK_HOME`, `CODEX_HOME`, `CLAUDE_CONFIG_DIR`, `OPENCODE_CONFIG_DIR`, `OPENCODE_DB`) and pins the language to English. Do not write tests that touch the real `~/.codex` or `~/.claude`.
- After changing the report, also run `aitrack demo` for both languages (`AITRACK_LANG=en` and `pl`) and open the result in a browser (a clean console).
- Keep test results, database copies and virtual environments in `TestResults/` (ignored by git), not in `%TEMP%`.
- Check pricing or allocation logic changes on a copy of a real database, never on the original.

## Conventions

- Comments are short and say *why*. Python in the style of the existing code, types where they help.
- Files use `\n` (the repository normalises line endings).
- Do not add `Co-Authored-By` lines to commits.

## Common tasks

- **A new database migration.** Add a function `_vN(conn)` in `db.py`, list it in `MIGRATIONS`, bump `LATEST`. A migration runs in one transaction and must not assume tables from earlier versions are empty. Test: an old database (built by hand) opens, the data stays, a copy appears in `backups/`.
- **A new model in the price catalogue.** Add a row to `data/prices.json` (`model`, `since`, `source`, `rates` [input, cache read, output], optionally `above`/`long`, `writes`, `long_writes`). `since` is the effective date, not the date added. Do not edit existing rows, add a new version. The test in `tests/test_db.py::Catalog` guards against repricing history.
- **A new data source (another AI tool).** A module in the style of `claude.py`: reads counters only, writes to `requests` with a prefix in `session_id` (`claude:`, `opencode:`), is idempotent (unique message ID). Add it to `[sources]` in `config.py`, to `install.py` (hooks or plugin, `status`, `uninstall`), to `doctor.py`, and add tests with `Sandbox`.
- **A new editor action.** `command()` in `server.py` maps the request to CLI arguments, and field validation is on both the server and the CLI. Add a case to `tests/test_panel.py` (accepted and rejected).
- **A report change (`data/panel.html`).** One file with JS and CSS, no external resources (CSP `default-src 'none'`). Tabs and windows must not jump when switched. Messages about running work go through `snack()`, saves through `save()`. After a change build `aitrack demo`, open it in a browser and check the console. Wrap every visible string in `_()` or keep it as translatable static HTML.

## Hooks and environment

- Codex runs hooks through PowerShell (`& "python" ...`), Claude Code through a bash-style shell (paths with `/`). `install.command()` builds both forms.
- The `hook` command reads JSON from stdin (`PostModelRequest`, `Stop`, `PostToolUse`), `claude-hook` an event with `transcript_path`. Every error must be swallowed so the user's work is never interrupted.
- After changing entries in `hooks.json`, Codex requires approval again in Settings → Hooks. The installer cannot do that for the user.
- MSIX-packaged apps see a virtualised `%LOCALAPPDATA%` and `%APPDATA%`, so nothing that must be shared can live there. When writing helper scripts, do not assume a directory created from an agent is visible to the user.
- Windows: test with `python -X utf8`, and write TOML paths through `json.dumps` (doubled backslashes).

## Release

1. Tests green on three systems (the `tests` workflow).
2. Bump the version in `pyproject.toml` and `src/aitrack/__init__.py`, add a section to `CHANGELOG.md`.
3. Commit, tag `vX.Y.Z`. A database schema change needs a migration and a test before release.

## Status and plans

- Documentation for users is `README.md` and `README.pl.md`. If you change a command, an option, a file in the data directory or the format of `config.toml`, update both READMEs in the same commit.
