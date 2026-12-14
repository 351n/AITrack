# AITrack

Lokalny licznik zużycia tokenów i ekwiwalentu kosztu API dla **Codex**, **Claude Code** i **OpenCode**, z raportem w przeglądarce i edytorem do przypisywania pracy do projektów, kategorii i kart zadań.

Wszystko dzieje się na Twoim komputerze. AITrack zapisuje wyłącznie liczniki tokenów, nazwy modeli, daty, identyfikatory sesji i katalog projektu. **Nie zapisuje treści rozmów ani kodu.** Raport jest zwykłym plikiem HTML, a edytor nasłuchuje tylko na `127.0.0.1` z jednorazowym tokenem. Kwoty to ekwiwalent cen katalogowych API, nie rachunek za abonament.

## Instalacja

Potrzebny jest Python 3.11 lub nowszy. Najwygodniej przez [uv](https://docs.astral.sh/uv/) lub pipx:

```powershell
uv tool install git+https://github.com/351n/AITracker
# albo: pipx install git+https://github.com/351n/AITracker
```

Z lokalnej kopii: `pip install .`

## Pierwsze uruchomienie

```powershell
aitrack demo --open      # obejrzyj raport na przykładowych danych, bez podłączania czegokolwiek
aitrack setup            # kreator
aitrack doctor           # sprawdza, czy wszystko działa
```

`aitrack setup` wykrywa zainstalowane narzędzia i dla każdego pyta o zgodę:

| Narzędzie | Co się zmienia | Kopia |
|---|---|---|
| Codex | wpisy w `~/.codex/hooks.json`, flaga `codex_hooks = true` w `config.toml` | tak |
| Claude Code | hooki `Stop`, `SubagentStop`, `SessionEnd` w `~/.claude/settings.json` | tak |
| OpenCode | wtyczka `~/.config/opencode/plugins/aitrack` | nie dotyczy |

Każdy plik jest przed zmianą kopiowany jako `*.aitrack-backup-<data>`. Wpisy AITrack rozpoznaje się po `-m aitrack`, więc Twoje własne hooki zostają nietknięte. `--dry-run` pokazuje, co zostanie zmienione, a `--yes` pomija pytania.

W Codexie po instalacji otwórz **Settings → Hooks** i zatwierdź nowe wpisy AITrack. Tego kroku nie da się zautomatyzować.

Setup wczytuje też dotychczasową historię Claude Code i OpenCode z ich lokalnych plików (Codex rejestruje dane dopiero od instalacji hooków).

## Codzienne użycie

```powershell
aitrack dashboard --open   # zbuduj i otwórz raport
aitrack edit               # raport z edytorem: kolejka do przypisania, ceny API, karty
aitrack report --days 7    # krótki raport tekstowy
aitrack prices missing     # modele bez ceny
aitrack prices update      # nowsze ceny katalogowe z pakietu
```

W raporcie filtrujesz po projekcie, kategorii, narzędziu, modelu, czacie i zakresie dat, porównujesz okresy, przełączasz tokeny i USD i oglądasz zestawienia krzyżowe oraz efektywność cache. W edytorze zakładka **Kolejka** prowadzi przez niesklasyfikowane pozycje od tych o największym wpływie, z podpowiedzią podziału pracy.

## Konfiguracja

`aitrack setup` tworzy `config.toml` w katalogu danych (Windows: `%LOCALAPPDATA%\aitrack`, macOS: `~/Library/Application Support/aitrack`, Linux: `~/.local/share/aitrack`; zmienisz go zmienną `AITRACK_HOME`).

```toml
[sources]            # z których narzędzi importować
codex = true
claude = true
opencode = true

[tasks]              # opcjonalnie: karty zadań jako pliki markdown (np. vault Obsidiana)
vault = "C:/Users/ja/Notatki"
folder = "Brain/Tasks"   # pliki: "<tytuł> - task-<uuid>.md" z frontmatterem status/parent_id/projects

[releases]           # opcjonalnie: etapy projektu według dat
MojaGra = [["2026-01-01", "MojaGra Alpha"], ["2026-06-01", "MojaGra Beta"]]

[keywords]           # słowa naprowadzające podpowiedzi w kolejce (wyrażenia regularne)
kod = "kod|refactor|implement"
```

Bez kart zadań wszystko działa na projektach i kategoriach. Karty dodają epiki, statusy, koszt na ukończoną kartę i linki do notatek.

## Ceny

Pakiet zawiera katalog cen Standard API (USD za milion tokenów) z datą i źródłem. `aitrack prices update` dodaje nowe wersje, ale **nigdy nie zmienia wyceny istniejących danych**. Brakujący model dopiszesz w edytorze (zakładka Ceny API) albo poleceniem `aitrack prices add`. Ceny są katalogowe i mogą się zmienić, sprawdź je u dostawcy.

## Kopie i przenoszenie

```powershell
aitrack export D:\Kopie            # zip z bazą i konfiguracją
aitrack import plik.zip --replace  # przywrócenie (kopia poprzedniej bazy trafia do backups/)
```

Baza ma wersję schematu. Przed migracją tworzona jest kopia w `backups/`, a baza z nowszej wersji jest odrzucana.

## Przejście ze starego trackera

Skopiuj `usage.sqlite3` do katalogu danych AITrack, uruchom `aitrack doctor` i usuń stare hooki wskazujące na `tracker.py` (doctor je wskaże, bo inaczej dane liczyłyby się podwójnie), a potem `aitrack setup`.

## Odinstalowanie

`aitrack uninstall` zdejmuje hooki i wtyczkę. Dane zostają w katalogu danych, usuń go ręcznie, jeśli nie są potrzebne. Potem `uv tool uninstall aitrack`.

## Rozwój

```powershell
python -m pip install -e .
$env:PYTHONPATH = "src"; python -X utf8 -m unittest discover -s tests
```

Testy używają tymczasowych katalogów i nie dotykają Twoich plików. Licencja: MIT.
