# Zavisha

Warsztat spec-driven development dla Claude Code: analiza, specyfikacja, bramki jakości i zatwierdzenie przez człowieka.

## Status: wczesna wersja podglądowa (0.3.0, pierwsze ewaluacje)

Nazwa pochodzi od Zawiszy Czarnego: „polegać jak na Zawiszy”. W Claude Code możesz mówić do warsztatu „Zawisza” albo „Zavisha”; polecenia z ukośnikiem to `/zavisha:…`.

Wersja 0.3.0 dodaje do rdzenia MVP (przygotowanie projektu, trzy sposoby pracy, bramki, śledzenie pokrycia, baza wiedzy zasilana dokumentami, anonimizacja i zgłaszanie uwag) łańcuch analizy z pluginu `analyst`. Dotychczasowe ewaluacje są wczesne i niewielkie (zob. [docs/evals/2026-12-plan02-early-eval.md](docs/evals/2026-12-plan02-early-eval.md) i [docs/evals/2026-12-plan03-early-eval.md](docs/evals/2026-12-plan03-early-eval.md)), więc traktuj ich wyniki jako punkt wyjścia, nie gwarancję. Lista zmian: [CHANGELOG.md](CHANGELOG.md).

## Instalacja (lokalna)

```powershell
git clone https://github.com/furmanczyk/zavisha.git zavisha
cd zavisha
pwsh -File scripts/install.ps1
```

Jeśli polityka wykonywania PowerShella blokuje skrypt, uruchom go tak jak wyżej (`pwsh -File`) albo użyj `powershell -ExecutionPolicy Bypass -File scripts/install.ps1`.

### Zakresy instalacji

Marketplace dodajesz raz, na poziomie użytkownika. Każdy plugin (`zavisha`, `analyst`, `architect`, `publish`, `privacy`) możesz zainstalować w jednym z trzech zakresów; polecenie uruchom w katalogu projektu:

| Zakres | Polecenie | Dla kogo |
| --- | --- | --- |
| `user` (domyślny) | `claude plugin install zavisha@zavisha` | dla Ciebie, we wszystkich projektach |
| `project` | `claude plugin install zavisha@zavisha --scope project` | dla całego zespołu (zapis w `.claude/settings.json` projektu) |
| `local` | `claude plugin install zavisha@zavisha --scope local` | tylko dla Ciebie i tylko w tym projekcie |

`scripts/install.ps1` przyjmuje ten sam wybór jako `-Scope user|project|local` (dla dwóch ostatnich z `-ProjectDir`). `/zavisha:init` wyjaśnia zakresy i wypisuje gotowe polecenia, ale sam ich nie uruchamia.

## Szybki start w projekcie

Otwórz projekt w Claude Code, przy czystym drzewie roboczym, i po kolei:

1. `/zavisha:init` zbada projekt, zada najwyżej 5 pytań (każde z odpowiedzią domyślną, pierwsze zawsze o język treści), pokaże podgląd i po Twoim „tak” zapisze `.zavisha/config.yml`, szkielet `knowledge/`, oznaczony blok w `CLAUDE.md`, reguły w `.claude/settings.json` oraz szkice agentów projektu w `.claude/agents/`. Nigdy nie pisze na `main` ani `master` (najpierw utwórz gałąź, np. `git switch -c zavisha/init`) i nie nadpisuje Twoich treści.
2. `/zavisha:start` przyjmuje zmianę. Dwa pytania (czy rozwiązanie jest sprawdzone? czy skutki są istotne?) wyznaczają sposób pracy: `team`, `explore` (sprawdzenie pomysłu) albo `full`. Powstaje wpis zmiany w `.zavisha/changes/`, a polecenie prowadzi przez etapy (explore, specify, plan, build, review) i zapisuje, jaki model pracował na którym.
3. `/zavisha:gate <plik>` uruchamia bramkę jakości na pliku wiedzy lub zmianie specyfikacji: kontrole deterministyczne (B1), przegląd modelem (B2) na ścieżce pełnej oraz porównanie z zatwierdzonym słownikiem i regułami (B3). Popraw to, co zgłosi, i uruchom ponownie.
4. `approve`: robisz to wyłącznie Ty, agent nie może. Zmienia szkic w `approved`.
   - Claude Code w terminalu: wpisz polecenie w wierszu z prefiksem `!`.
   - Aplikacja desktopowa Claude albo IDE: tam nie ma trybu `!`, więc uruchom polecenie w terminalu (panel Terminal aplikacji lub zwykłe okno powłoki).
   - `/zavisha:approve` pokaże dokładne polecenie dla Twojego pliku, ale go nie uruchomi.

Warsztat sam nigdy nie ustawia `status: approved`. Hak ochronny blokuje agentowi edycję zatwierdzonych plików oraz polecenia powłoki, które wymieniają skrypt lub moduł zatwierdzania, ale to dopasowanie tekstu „na ile się da”, a nie bariera bezpieczeństwa.

## Które polecenie kiedy

| Chcę... | Polecenie |
| --- | --- |
| Przygotować Zavisha w projekcie | `/zavisha:init` |
| Przyjąć zmianę i wybrać sposób pracy | `/zavisha:start` |
| Sprawdzić ryzykowny pomysł jednorazowym prototypem | `/zavisha:prototype` |
| Sprawdzić artefakt przed zatwierdzeniem | `/zavisha:gate` |
| Zobaczyć, czy każdy scenariusz ma zadanie i test | `/zavisha:trace` |
| Zatwierdzić szkic (uruchamiasz sam) | `/zavisha:approve` |
| Zamienić dokumenty w szkice wiedzy | `/zavisha:ingest` |
| Sprawdzić bazę wiedzy pod kątem luk i sprzeczności | `/zavisha:knowledge-lint` |
| Zgłosić problem z warsztatem | `/zavisha:feedback` |
| Spisać kartę i przypadki testowe skilla | `/zavisha:skill-card` |
| Zaimportować plik PDF, Word, Excel, PowerPoint, obraz, nagranie audio lub wideo | `/analyst:source-import` |
| Zaplanować wywiady albo zamienić wywiad w transkrypt z ustaleniami | `/analyst:interview-plan`, `/analyst:interview-transcript` |
| Spisać interesariuszy i ich role | `/analyst:stakeholders` |
| Zbudować słownik pojęć i reguły biznesowe | `/analyst:domain-glossary`, `/analyst:business-rules` |
| Zamodelować proces (z plikiem BPMN) i go opisać | `/analyst:process-model`, `/analyst:process-card` |
| Napisać historyjki użytkownika z kryteriami akceptacji | `/analyst:user-stories` |
| Zebrać wymagania funkcjonalne i pozafunkcjonalne | `/analyst:requirements-spec` |
| Przejrzeć artefakt analizy na tle zatwierdzonej wiedzy | `/analyst:artifact-review` |
| Zanonimizować plik tekstowy z `raw/` | `/privacy:anonymize` |

`/zavisha:feedback` zapisuje uwagi lokalnie. Dopiero wysyłka (krok `export --send` skryptu uwag, który skill uruchamia za Ciebie) zakłada publiczne zgłoszenie (issue) w `furmanczyk/zavisha` z Twojego własnego konta GitHub i działa tylko po Twoim wyraźnym „tak”. Możesz też wkleić obejrzany eksport do zgłoszenia samodzielnie albo go nie wysyłać.

## Łańcuch analizy (discovery chain)

Skille `analyst` tworzą łańcuch; każdy krok czyta szkice poprzednich i zapisuje nowy szkic w `knowledge/` (artefakty analizy w `knowledge/analysis/`):

1. `/analyst:source-import`: dokumenty i nagrania, które włożysz do katalogu surowych plików, zamieniają się w tekst w `sources/`.
2. `/analyst:interview-plan`: cele, uczestnicy i pytania do wywiadu.
3. `/analyst:interview-transcript`: transkrypt z ustaleniami, na podstawie źródła.
4. `/analyst:stakeholders`: osoby i role, z macierzą RACI.
5. `/analyst:domain-glossary`: wpisy `TERM-` w `knowledge/domain.md`.
6. `/analyst:business-rules`: wpisy `RULE-` w `knowledge/domain.md`.
7. `/analyst:process-model`: przebieg procesu z plikiem BPMN.
8. `/analyst:process-card`: wyzwalacz, wejścia i wyjścia, wyjątki, wskaźniki.
9. `/analyst:user-stories`: historyjki z kryteriami akceptacji.
10. `/analyst:requirements-spec`: wymagania funkcjonalne i pozafunkcjonalne.
11. `/analyst:artifact-review`: zapisane porównanie z zatwierdzoną wiedzą (B3).
12. `/zavisha:gate`: kontrole deterministyczne.
13. `approve`: wyłącznie Ty.

Każde twierdzenie wskazuje źródło (`S-004#page-2`, a dla nagrania `S-004@00:03:12`, z krótkim cytatem). Wiersz bez źródła ma oznaczenie `ASSUMPTION`. Cały łańcuch zadaje najwyżej 5 pytań, każde z odpowiedzią domyślną; przy `question_mode: defaults` nie pyta wcale, a każda przyjęta odpowiedź trafia do `knowledge/analysis/assumptions.md`. Skille zapisują wyłącznie szkice i za fakt uznają tylko pliki ze `status: approved`. Nowy łańcuch ze świeżym limitem 5 pytań (na przykład dla nowego tematu) zaczynasz poleceniem `chain.py new` z folderu `scripts/` pluginu analyst (`uv run --script <plugin analyst>/scripts/chain.py new`), uruchomionym w katalogu projektu.

### Nagrania

Pliki audio (MP3, WAV, M4A, OGG, FLAC) i wideo (MP4, MOV, MKV, WEBM) są zamieniane na tekst na Twoim komputerze za pomocą Whisper (faster-whisper); nagranie nigdy go nie opuszcza. Model pobiera się dopiero po Twojej zgodzie na konkretny model i rozmiar, jednorazowo. Nie ma rozpoznawania mówców: oznaczasz ich w `/analyst:interview-transcript`. Klatki ze slajdami z wideo to obrazy i wymagają Twojego potwierdzenia jak każdy obraz. Na niektórych komputerach z Windows kontrola aplikacji blokuje bibliotekę rozpoznawania mowy; import zgłasza wtedy `unverified` i zostawia plik na miejscu, a rozwiązaniem zastępczym jest WSL lub Linux.

## Prywatność źródeł

Surowe dokumenty wkładasz do `raw/` (katalog ignorowany przez gita). Skrypty importu i anonimizacji zamieniają je w tekst w `sources/`, ze stałymi pseudonimami w rodzaju `⟦phone:abcd⟧`; mapa pseudonimów leży poza repozytorium. Agent czyta wyłącznie `sources/`. Pluginy `analyst` i `privacy` dodają ten sam hak, więc działa, gdy zainstalowany jest którykolwiek z nich; blokuje on próby odczytu `raw/` przez agenta. Dopóki istnieje `raw/`, blokowane jest też `Grep` lub `Glob` bez ścieżki (albo z katalogiem głównym projektu), bo przeszukałoby `raw/`: agent przeszukuje wtedy `sources/` albo inny katalog. Wywołania skryptów warsztatu, które wymieniają `raw/` razem z `--root` lub `--level`, są blokowane; uruchom je sam w terminalu. Hak działa „na ile się da” i nie obejmuje każdej drogi okrężnej (szczegóły w [docs/development.md](docs/development.md)), więc wrażliwe pliki trzymaj poza zasięgiem także po swojej stronie.

## Dostosowanie do organizacji

Co ustawić, wypełnić albo zmienić, żeby warsztat pasował do tego, jak wasza organizacja prowadzi analizę i wdraża oprogramowanie: [docs/customization.pl.md](docs/customization.pl.md).

Szczegóły dla deweloperów, testy i kontrole: [docs/development.md](docs/development.md) (po angielsku). Wersja angielska: [README.md](README.md).
