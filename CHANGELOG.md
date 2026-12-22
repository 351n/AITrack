# Changelog

## 0.1.2

- One app: `aitrack` with no command (or `aitrack open`) starts the report together with the editor. `edit` stays as an alias and `dashboard --open` opens the app. A second start brings up the running app instead of a new server (`app.json` in the data directory).
- Optional `[project_paths]` maps working directories to projects for historical and new calls with no project assigned. The closest configured parent wins.
- The app has four tabs: Report, Editor, Assign cards and API prices. The editor is no longer a folding panel inside the report.
- Assign cards: chats with card-less turns, largest first, with suggested cards. One card can cover all card-less turns of a chat, several chats or chosen turns, and a manual assignment can be undone. Category and project stay as they were. CLI: `aitrack assign --session ID --task task-UUID --missing | --clear`, `aitrack turns --json`.
- API prices: a sortable table of all models with current, long-context and older rates, and the cost of your own token mix at each model's rates. Rates can be copied from another model, and a model without a price gets a start date that covers its earlier usage.
- `aitrack codex-sync --from DATE` recovers Codex calls the hook missed from the local session logs. Calls already stored by the hook, repeats and forks count once. The date is remembered, and every refresh then fills later gaps by itself; without it nothing is imported. Database schema 2 (a backup is made before the upgrade).
- Every save and refresh reports its progress and result in a snackbar, and errors stay visible until dismissed.

## 0.1.1

- Localisation: English is the default interface language, Polish is the second. Set `language = "en" | "pl" | "auto"` in `config.toml` (or `AITRACK_LANG`). Covers the CLI, `doctor`, `setup`, the editor server and the HTML report (text, numbers and money follow the language).
- Default category keywords follow the language unless you define `[keywords]`.
- Default display names (unclassified, no project, no milestone, no card) are localised. Stored ids are unchanged, so existing databases keep working.
- The report chart has a vertical axis with tick labels.
- README is now English with a Polish version (`README.pl.md`); `AGENTS.md` is English.

## 0.1.0

- Pierwsze wydanie jako samodzielny pakiet: `aitrack setup`, `doctor`, `uninstall`, `edit`, `demo`, `export`, `import`.
- Dane i konfiguracja poza kodem, domyślnie w `~/.aitrack` (nie w AppData, które aplikacje MSIX wirtualizują), plik `config.toml`, wersjonowany schemat bazy z kopią przed migracją.
- Cennik w pakiecie (`aitrack prices update`), który nie zmienia wyceny istniejącej historii.
- Karty zadań (np. Obsidian) są opcjonalne.
