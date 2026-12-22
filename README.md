# AITrack

**English** · [Polski](README.pl.md)

A local counter of token usage and API-cost equivalent for **Codex**, **Claude Code** and **OpenCode**, with a browser report and an editor for assigning work to projects, categories and task cards.

Everything happens on your computer. AITrack stores only token counters, model names, dates, session IDs and the project directory. **It does not store the content of conversations or code.** The report is a plain HTML file, and the editor listens only on `127.0.0.1` with a one-time token. Amounts are the equivalent of API list prices, not your subscription bill.

## Installation

You need Python 3.11 or newer. The easiest way is [uv](https://docs.astral.sh/uv/) or pipx:

```powershell
uv tool install git+https://github.com/351n/AITracker
# or: pipx install git+https://github.com/351n/AITracker
```

From a local copy: `pip install .`

## First run

```powershell
aitrack demo --open      # look at the report on sample data, nothing gets connected
aitrack setup            # wizard
aitrack doctor           # checks that everything works
```

`aitrack setup` detects the installed tools and asks for consent for each:

| Tool | What changes | Backup |
|---|---|---|
| Codex | entries in `~/.codex/hooks.json`, the `codex_hooks = true` flag in `config.toml` | yes |
| Claude Code | `Stop`, `SubagentStop`, `SessionEnd` hooks in `~/.claude/settings.json` | yes |
| OpenCode | the plugin `~/.config/opencode/plugins/aitrack` | not applicable |

Every file is copied as `*.aitrack-backup-<date>` before it is changed. AITrack recognises its entries by `-m aitrack`, so your own hooks stay untouched. `--dry-run` shows what would change and `--yes` skips the questions.

In Codex, open **Settings → Hooks** after installing and approve the new AITrack entries. This step cannot be automated.

Setup also imports your existing Claude Code and OpenCode history from their local files (for Codex, see `aitrack codex-sync` below).

## Daily use

```powershell
aitrack                    # open the app: the report with the editor (queue, API prices, cards)
aitrack report --days 7    # short text report
aitrack prices missing     # models without a price
aitrack prices update      # newer list prices from the package
```

The app is one local page: the report and the editor together, refreshed with **Refresh data**. Running `aitrack` again while it is open brings up the same window instead of a second copy.

In the report you filter by project, category, tool, model, chat and date range, compare periods, switch between tokens and USD, and look at cross tables and cache efficiency. The app has four tabs: **Report**, **Editor**, **Assign cards** and **API prices**. In the editor the **Queue** walks you through unclassified items, starting with the ones that matter most, with a suggested split of the work. **Assign cards** lists chats with turns that have no card and gives one card to a whole chat, several chats or chosen turns. **API prices** compares the rates of all models in one sortable table.

## Commands

| Command | Purpose |
|---|---|
| `aitrack setup [--yes] [--dry-run] [--only codex,claude] [--vault DIR] [--no-import]` | wizard: configuration, hooks, history import |
| `aitrack doctor` | installation state, the last record from each tool, models without prices |
| `aitrack [open] [--no-browser]` | open the app: report and editor on a local server (`edit` is an alias) |
| `aitrack dashboard [--open]` | build the static HTML report (`--open` opens it in the app) |
| `aitrack report [--last \| --days N \| --session ID]` | short text report |
| `aitrack prices list \| missing \| update \| add` | price list |
| `aitrack tag`, `aitrack assign`, `aitrack track` | assigning work (see below) |
| `aitrack assign --session ID --task task-UUID --missing \| --clear` | give a card to all card-less turns of a chat, or undo it |
| `aitrack tasks`, `aitrack turns`, `aitrack breakdown` | text summaries by card, turn and milestone |
| `aitrack claude-sync [--full]`, `aitrack opencode-sync` | manual data import |
| `aitrack codex-sync [--from DATE]` | recover Codex calls the hook missed; the date is remembered for later refreshes |
| `aitrack export FILE \| import FILE [--replace]` | backup and restore |
| `aitrack demo [--open]` | sample report |
| `aitrack uninstall [--dry-run]` | remove the hooks |

The hooks call the hidden commands `hook` (Codex) and `claude-hook` (Claude Code). Every command has `--help`.

## How it works

**Where the numbers come from.** Each model call is one row in a local SQLite database: time, model, tokens (new input, cache read, cache write, output), effort, project directory and the session and turn identifiers. The data comes from these sources:

| Tool | From | When |
|---|---|---|
| Codex | the `PostModelRequest` hook | live, only since the hooks were installed |
| Codex, gaps | local logs `~/.codex/sessions` and `archived_sessions` | on `aitrack dashboard`, only from the date set with `aitrack codex-sync --from` |
| Claude Code | local logs `~/.claude/projects/*.jsonl` | after every turn and on `aitrack dashboard`, history included |
| OpenCode | its `opencode.db` database, opened read-only | the plugin after each request, history included |

The price of each call is computed from the price list in force at the time of that call. A new price version never changes the valuation of older data.

**Where categories and the rest of the split come from.** The counters are a measurement, while the split into kinds of work is an estimate. The tools do not know what you are working on, so the split is built from several layers. For each axis the first source on the list wins:

1. **A manual tag** on a turn, a card or a whole chat (the editor, `aitrack tag`, `aitrack assign`). This is the only source you count as certain.
2. **A record from the agent** (`aitrack track`) and the link to a task card when its status was changed in the turn.
3. **An estimate from context** (OpenCode): the project name, the kinds of tools used and the extensions of edited files.
4. **Defaults**: category `unclassified`, project `No project`, milestone `no-milestone` (in Polish `nieokreślone`, `Bez projektu`, `bez-milestone`).

Terms:
- A **category** is any label for a kind of work (`code`, `tests`, `docs` and so on). You invent them yourself, and the editor suggests the ones you already use. An entry can carry weights (`code=70 tests=30`) by which tokens and cost are divided, keeping the total.
- A **task card** is an optional markdown file (for example from Obsidian). The card provides the status, the project (`projects:`), the parent card (`parent_id:`) and the name. The topmost parent is the **epic**. Only file names and frontmatter are read, never the content of cards.
- The **project** comes from a card, from `--project`, from the OpenCode project name or from the repository directory.
- A **milestone** is a major version of a project, determined by the dates in `[releases]` in `config.toml`.
- **Coverage** is the share of tokens with an assigned category. The editor has a queue that walks you through unclassified items, starting with the ones that matter most, with a suggested split (from the already classified turns of that chat, from words in the card name and from `[keywords]`).

**What is stored.** Counters, model names, dates, identifiers and the project directory. Category and card labels are yours, so do not put private data in them. The content of conversations, code and prompts is neither read nor stored.

## Using it with agents

An AI agent can record what it is working on, so you do not have to assign it by hand afterwards. The call applies to the last turn of the current chat (active within 15 minutes):

```powershell
aitrack track --session claude:<session-id> --project MyGame --work code=70 --work tests=30
aitrack track --session claude:<session-id> --task task-<uuid> --work code        # with a task card
```

In Codex the session ID comes from the `CODEX_THREAD_ID` variable, in Claude Code it has the form `claude:<uuid>`. You can put this in the agent's instructions (`AGENTS.md`, `CLAUDE.md`, a skill). Manual assignments take precedence over the agent's record.

## Configuration

`aitrack setup` creates `config.toml` in the data directory `~/.aitrack` (on Windows `C:\Users\<you>\.aitrack`; change it with the `AITRACK_HOME` variable). It is deliberately not `%LOCALAPPDATA%`, because apps packaged as MSIX see a private, virtualised copy there and hooks from different programs would write to different databases.

```toml
language = "en"      # "en" (default), "pl" or "auto" (system language); the AITRACK_LANG variable wins

[sources]            # which tools to import from
codex = true
claude = true
opencode = true

[tasks]              # optional: task cards as markdown files (for example an Obsidian vault)
vault = "C:/Users/me/Notes"
folder = "Brain/Tasks"   # files: "<title> - task-<uuid>.md" with status/parent_id/projects frontmatter

[project_paths]      # Optional fallback for past and new calls without a project. The closest matching directory wins.
"C:/dev/game" = "MyGame"

[releases]           # optional: project milestones by date
MyGame = [["2026-01-01", "MyGame Alpha"], ["2026-06-01", "MyGame Beta"]]

[keywords]           # words that steer the queue suggestions (regular expressions)
code = "code|refactor|implement"   # without this table the defaults for your language are used
```

Without task cards everything works on projects and categories. Cards add epics, statuses, cost per completed card and links to notes.

## Prices

The package ships a Standard API price catalogue (USD per million tokens) with a date and a source. `aitrack prices update` adds new versions but **never changes the valuation of existing data**. You can add a missing model in the editor (the API prices tab) or with `aitrack prices add`. Prices are list prices and may change, so check them with the provider.

## What is in the data directory

| File | Content |
|---|---|
| `usage.sqlite3` | all the data (the only file you must not lose) |
| `config.toml` | your settings |
| `dashboard.html` | the most recently built report (safe to delete, it is rebuilt) |
| `app.json` | address of the running app, removed when it closes (safe to delete) |
| `last-report.txt` | the report of the last Codex task |
| `backups/` | copies of the database before a schema migration or an import |

Dates in the database are UTC. The report and its date filters use local time, while `aitrack doctor` shows the latest records in UTC.

## Troubleshooting

Start with `aitrack doctor`.

- **No Codex data.** Approve the hooks in Codex Settings → Hooks (after every change to the entries they need approving again) and make sure `~/.codex/config.toml` has `codex_hooks = true`. The hook only counts from the moment it works. `aitrack codex-sync --from 2026-01-31` fills the gap from Codex's session logs. Calls younger than 10 minutes and Codex's automatic approval reviews, which the hook does not see either, are left out.
- **Data is counted twice.** You still have old hooks from another tracker. `doctor` warns about old `tracker.py` entries. Remove them by hand.
- **Two different databases.** Do not point the data directory into `%LOCALAPPDATA%`. Apps packaged as MSIX (for example the desktop Claude app) see their own copy there. The default `~/.aitrack` is safe. Check that different windows do not have different `AITRACK_HOME` values.
- **A model without a price.** `aitrack prices missing`, then `aitrack prices add` or the API prices tab in the editor. A missing price means no valuation, not a cost of zero.
- **Python or the environment changed.** The hooks store the full path to the interpreter. After reinstalling Python or the tool, run `aitrack setup` again and the entries are refreshed without duplicates.
- **The app does not open.** `aitrack --no-browser` prints the address. It works only on this computer and only with the token from that address.

## Limitations

- The interface is available in English and Polish. Categories you have already saved stay in the language you typed them in.
- Amounts are the equivalent of API list prices (Standard), without tools, taxes and credits. They do not reflect a subscription or plan limits.
- Claude Code is counted from local logs, so conversations from an app that leaves no Claude Code logs are not visible.
- The split into categories is an estimate unless you assigned it by hand.

## Backup and moving

```powershell
aitrack export D:\Backups            # a zip with the database and configuration
aitrack import file.zip --replace    # restore (a copy of the previous database goes to backups/)
```

The database has a schema version. A copy is made in `backups/` before a migration, and a database from a newer version is rejected.

## Uninstalling

`aitrack uninstall` removes the hooks and the plugin. The data stays in the data directory; delete it by hand if you do not need it. Then `uv tool uninstall aitrack`.

## Development

```powershell
python -m pip install -e .
$env:PYTHONPATH = "src"; python -X utf8 -m unittest discover -s tests
```

Tests use temporary directories and do not touch your files. User-facing text is localised: see `AGENTS.md` for how to add a string or a language. License: MIT.
