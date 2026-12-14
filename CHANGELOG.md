# Changelog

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
