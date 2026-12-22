# AITrack

[English](README.md) · **Polski**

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

Setup wczytuje też dotychczasową historię Claude Code i OpenCode z ich lokalnych plików (dla Codexa zobacz niżej `aitrack codex-sync`).

## Codzienne użycie

```powershell
aitrack                    # otwórz aplikację: raport z edytorem (kolejka, ceny API, karty)
aitrack report --days 7    # krótki raport tekstowy
aitrack prices missing     # modele bez ceny
aitrack prices update      # nowsze ceny katalogowe z pakietu
```

Aplikacja to jedna lokalna strona: raport i edytor razem, odświeżane przyciskiem **Odśwież dane**. Ponowne `aitrack`, gdy aplikacja jest otwarta, pokazuje to samo okno zamiast drugiej kopii.

W raporcie filtrujesz po projekcie, kategorii, narzędziu, modelu, czacie i zakresie dat, porównujesz okresy, przełączasz tokeny i USD i oglądasz zestawienia krzyżowe oraz efektywność cache. Aplikacja ma cztery zakładki: **Raport**, **Edytor**, **Przypisywanie kart** i **Ceny API**. W edytorze **Kolejka** prowadzi przez niesklasyfikowane pozycje od tych o największym wpływie, z podpowiedzią podziału pracy. **Przypisywanie kart** pokazuje czaty z turami bez karty i nadaje jedną kartę całemu czatowi, kilku czatom albo wybranym turom. **Ceny API** porównują stawki wszystkich modeli w jednej sortowalnej tabeli.

## Polecenia

| Polecenie | Do czego |
|---|---|
| `aitrack setup [--yes] [--dry-run] [--only codex,claude] [--vault DIR] [--no-import]` | kreator: konfiguracja, hooki, import historii |
| `aitrack doctor` | stan instalacji, ostatni zapis z każdego narzędzia, modele bez cen |
| `aitrack [open] [--no-browser]` | otwórz aplikację: raport i edytor na lokalnym serwerze (`edit` to alias) |
| `aitrack dashboard [--open]` | zbuduj statyczny raport HTML (`--open` otwiera go w aplikacji) |
| `aitrack report [--last \| --days N \| --session ID]` | krótki raport tekstowy |
| `aitrack prices list \| missing \| update \| add` | cennik |
| `aitrack tag`, `aitrack assign`, `aitrack track` | przypisywanie pracy (patrz niżej) |
| `aitrack assign --session ID --task task-UUID --missing \| --clear` | nadaj kartę wszystkim turom czatu bez karty albo to cofnij |
| `aitrack tasks`, `aitrack turns`, `aitrack breakdown` | zestawienia tekstowe po kartach, turach i etapach |
| `aitrack claude-sync [--full]`, `aitrack opencode-sync` | ręczny import danych |
| `aitrack codex-sync [--from DATA]` | uzupełnia wywołania Codexa, których nie zapisał hook; data jest zapamiętywana na kolejne odświeżenia |
| `aitrack export PLIK \| import PLIK [--replace]` | kopia i przywracanie |
| `aitrack demo [--open]` | przykładowy raport |
| `aitrack uninstall [--dry-run]` | zdjęcie hooków |

Hooki wywołują ukryte polecenia `hook` (Codex) i `claude-hook` (Claude Code). Wszystkie polecenia mają `--help`.

## Jak to działa

**Skąd są liczby.** Każde wywołanie modelu to jeden wiersz w lokalnej bazie SQLite: czas, model, tokeny (nowe wejście, odczyt cache, zapis cache, wyjście), effort, katalog projektu i identyfikatory sesji i tury. Dane pochodzą z tych źródeł:

| Narzędzie | Skąd | Kiedy |
|---|---|---|
| Codex | hook `PostModelRequest` | na bieżąco, tylko od instalacji hooków |
| Codex, luki | lokalne logi `~/.codex/sessions` i `archived_sessions` | przy `aitrack dashboard`, tylko od daty podanej w `aitrack codex-sync --from` |
| Claude Code | lokalne logi `~/.claude/projects/*.jsonl` | po każdej turze i przy `aitrack dashboard`, razem z historią |
| OpenCode | jego baza `opencode.db`, otwierana tylko do odczytu | wtyczka po każdym zapytaniu, razem z historią |

Cena każdego wywołania liczona jest z cennika obowiązującego w chwili tego wywołania. Nowa wersja ceny nigdy nie zmienia wyceny starszych danych.

**Skąd są kategorie i reszta podziału.** Liczniki są pomiarem, a podział na pracę jest szacunkiem. Narzędzia nie wiedzą, nad czym pracujesz, więc podział powstaje z kilku warstw. Dla każdej osi wygrywa pierwsze źródło z listy:

1. **Ręczny tag** tury, karty albo całego czatu (edytor, `aitrack tag`, `aitrack assign`). To jedyne źródło, które uznajesz za pewne.
2. **Zapis przez agenta** (`aitrack track`) i powiązanie z kartą zadania, gdy w turze zmieniono jej status.
3. **Szacunek z kontekstu** (OpenCode): nazwa projektu, rodzaje użytych narzędzi i rozszerzenia edytowanych plików.
4. **Domyślne wartości**: kategoria `nieokreślone`, projekt `Bez projektu`, etap `bez-milestone` (po angielsku `unclassified`, `No project`, `no-milestone`).

Pojęcia:
- **Kategoria** to dowolna etykieta rodzaju pracy (`kod`, `testy`, `dokumentacja` i tak dalej). Wymyślasz je sam, a edytor podpowiada te, których już używasz. Wpis może mieć wagi (`kod=70 testy=30`), według których dzielone są tokeny i koszt, z zachowaniem sumy.
- **Karta zadania** to opcjonalny plik markdown (np. z Obsidiana). Z karty bierze się status, projekt (`projects:`), karta nadrzędna (`parent_id:`) i nazwa. Najwyższy rodzic jest **epikiem**. Odczytywane są tylko nazwy plików i frontmatter, nigdy treść kart.
- **Projekt** pochodzi z karty, z `--project`, z nazwy projektu OpenCode albo z katalogu repozytorium.
- **Etap (milestone)** to duża wersja projektu, wyznaczana datą z `[releases]` w `config.toml`.
- **Pokrycie** to udział tokenów z przypisaną kategorią. Edytor ma kolejkę, która prowadzi przez niesklasyfikowane pozycje od tych o największym wpływie, z podpowiedzią podziału (z już sklasyfikowanych tur tego czatu, ze słów w nazwie karty i z `[keywords]`).

**Co jest zapisywane.** Liczniki, nazwy modeli, daty, identyfikatory i katalog projektu. Etykiety kategorii i karty są Twoje, więc nie wpisuj w nie danych prywatnych. Treść rozmów, kodu i promptów nie jest czytana ani zapisywana.

## Używanie z agentami

Agent AI może sam zapisać, nad czym pracuje, żebyś nie musiał potem przypisywać ręcznie. Wywołanie dotyczy ostatniej tury bieżącego czatu (aktywnej w ciągu 15 minut):

```powershell
aitrack track --session claude:<id-sesji> --project MojaGra --work kod=70 --work testy=30
aitrack track --session claude:<id-sesji> --task task-<uuid> --work kod        # z kartą zadania
```

W Codexie identyfikator sesji pochodzi ze zmiennej `CODEX_THREAD_ID`, w Claude Code ma postać `claude:<uuid>`. Można to wpisać w instrukcjach agenta (`AGENTS.md`, `CLAUDE.md`, skill). Ręczne przypisania mają pierwszeństwo przed zapisem agenta.

## Konfiguracja

`aitrack setup` tworzy `config.toml` w katalogu danych `~/.aitrack` (na Windowsie `C:\Users\<ty>\.aitrack`; zmienisz go zmienną `AITRACK_HOME`). Celowo nie jest to `%LOCALAPPDATA%`, bo aplikacje w pakietach MSIX widzą tam prywatną, wirtualną kopię i hooki z różnych programów pisałyby do różnych baz.

```toml
language = "pl"      # "en" (domyślnie), "pl" albo "auto" (język systemu); zmienna AITRACK_LANG ma pierwszeństwo

[sources]            # z których narzędzi importować
codex = true
claude = true
opencode = true

[tasks]              # opcjonalnie: karty zadań jako pliki markdown (np. vault Obsidiana)
vault = "C:/Users/ja/Notatki"
folder = "Brain/Tasks"   # pliki: "<tytuł> - task-<uuid>.md" z frontmatterem status/parent_id/projects

[project_paths]      # Dla starszych i nowych wywołań bez projektu. Wygrywa najbliższy pasujący katalog.
"C:/dev/game" = "MyGame"

[releases]           # opcjonalnie: etapy projektu według dat
MojaGra = [["2026-01-01", "MojaGra Alpha"], ["2026-06-01", "MojaGra Beta"]]

[keywords]           # słowa naprowadzające podpowiedzi w kolejce (wyrażenia regularne)
kod = "kod|refactor|implement"   # bez tej tabeli używane są domyślne dla wybranego języka
```

Bez kart zadań wszystko działa na projektach i kategoriach. Karty dodają epiki, statusy, koszt na ukończoną kartę i linki do notatek.

## Ceny

Pakiet zawiera katalog cen Standard API (USD za milion tokenów) z datą i źródłem. `aitrack prices update` dodaje nowe wersje, ale **nigdy nie zmienia wyceny istniejących danych**. Brakujący model dopiszesz w edytorze (zakładka Ceny API) albo poleceniem `aitrack prices add`. Ceny są katalogowe i mogą się zmienić, sprawdź je u dostawcy.

## Co jest w katalogu danych

| Plik | Zawartość |
|---|---|
| `usage.sqlite3` | wszystkie dane (jedyny plik, którego nie wolno tracić) |
| `config.toml` | Twoje ustawienia |
| `dashboard.html` | ostatnio zbudowany raport (można usunąć, powstanie ponownie) |
| `app.json` | adres działającej aplikacji, usuwany przy zamknięciu (można usunąć) |
| `last-report.txt` | raport ostatniego zadania Codexa |
| `backups/` | kopie bazy przed migracją schematu lub importem |

Daty w bazie są w UTC. Raport i filtry dat używają czasu lokalnego, a `aitrack doctor` pokazuje ostatnie zapisy w UTC.

## Rozwiązywanie problemów

Zacznij od `aitrack doctor`.

- **Brak danych z Codexa.** Zatwierdź hooki w Codex Settings → Hooks (po każdej zmianie wpisów trzeba je zatwierdzić ponownie) i upewnij się, że w `~/.codex/config.toml` jest `codex_hooks = true`. Hook liczy dopiero od chwili, gdy działa. `aitrack codex-sync --from 2026-01-31` uzupełnia lukę z logów sesji Codexa. Pomija wywołania młodsze niż 10 minut i automatyczne recenzje zgód Codexa, których hook też nie widzi.
- **Dane liczą się podwójnie.** Masz jeszcze stare hooki jakiegoś innego trackera. `doctor` ostrzega o starych wpisach `tracker.py`. Usuń je ręcznie.
- **Dwie różne bazy.** Nie ustawiaj katalogu danych w `%LOCALAPPDATA%`. Aplikacje w pakietach MSIX (np. desktopowy Claude) widzą tam własną kopię. Domyślne `~/.aitrack` jest bezpieczne. Sprawdź, czy różne okna nie mają różnej zmiennej `AITRACK_HOME`.
- **Model bez ceny.** `aitrack prices missing`, potem `aitrack prices add` albo zakładka Ceny API w edytorze. Brak ceny to brak wyceny, nie koszt zero.
- **Zmienił się Python lub środowisko.** Hooki zapisują pełną ścieżkę do interpretera. Po przeinstalowaniu Pythona lub narzędzia uruchom `aitrack setup` ponownie, wpisy zostaną odświeżone bez duplikatów.
- **Aplikacja nie otwiera się.** `aitrack --no-browser` wypisze adres. Działa tylko na tym komputerze i tylko z tokenem z tego adresu.

## Ograniczenia

- Interfejs jest po angielsku lub polsku. Kategorie, które już zapisałeś, zostają w języku, w którym je wpisałeś.
- Kwoty to ekwiwalent cen katalogowych API (Standard), bez narzędzi, podatków i kredytów. Nie odzwierciedlają abonamentu ani limitów planu.
- Claude Code liczony jest z lokalnych logów, więc rozmowy z aplikacji bez logów Claude Code nie są widoczne.
- Podział na kategorie to szacunek, chyba że przypisałeś go ręcznie.

## Kopie i przenoszenie

```powershell
aitrack export D:\Kopie            # zip z bazą i konfiguracją
aitrack import plik.zip --replace  # przywrócenie (kopia poprzedniej bazy trafia do backups/)
```

Baza ma wersję schematu. Przed migracją tworzona jest kopia w `backups/`, a baza z nowszej wersji jest odrzucana.

## Odinstalowanie

`aitrack uninstall` zdejmuje hooki i wtyczkę. Dane zostają w katalogu danych, usuń go ręcznie, jeśli nie są potrzebne. Potem `uv tool uninstall aitrack`.

## Rozwój

```powershell
python -m pip install -e .
$env:PYTHONPATH = "src"; python -X utf8 -m unittest discover -s tests
```

Testy używają tymczasowych katalogów i nie dotykają Twoich plików. Licencja: MIT.
