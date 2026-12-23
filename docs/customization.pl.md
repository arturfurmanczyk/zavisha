# Dostosowanie Zavishy do organizacji

Zavisha przychodzi z jednym sposobem prowadzenia analizy biznesowej i pracy na specyfikacjach. Organizacje różnią się tym, jak wdrażają oprogramowanie, jaką analizę robią przed budową i kto o czym decyduje. Ten przewodnik mówi, gdzie co zmienić, żeby warsztat pasował do waszej praktyki, bez wyłączania tego, co daje mu wiarygodność.

English version: [customization.md](customization.md).

## Trzy warstwy

| Warstwa | Gdzie jest | Kto ją zmienia | Przetrwa aktualizację pluginu |
| --- | --- | --- | --- |
| Ustawienia i wiedza projektu | wasze repozytorium: `.zavisha/config.yml`, `knowledge/`, `CLAUDE.md`, `.claude/agents/`, `.claude/settings.json` | wasz zespół, dla każdego projektu | tak |
| Sam warsztat | fork tego repozytorium: szablony, skille, zasady stałe, stałe kontroli | ten, kto utrzymuje fork | tylko w forku |
| Zabezpieczenia | zatwierdzanie, hooki ochronne, ochrona `raw/`, odwołania do źródeł | nikt (zob. ostatnią sekcję) | - |

Zacznijcie od pierwszej warstwy. Większości organizacji druga nie będzie potrzebna.

## 1. Ustawienia projektu (`.zavisha/config.yml`)

`/zavisha:init` zapisuje ten plik po najwyżej pięciu pytaniach. Można go później edytować; schemat (`core/zavisha_core/config_schema.json`) odrzuca nieznane klucze.

| Klucz | Wartości | Kiedy wybrać |
| --- | --- | --- |
| `language` | kod języka (`en`, `pl`, `de`, ...) | język plików wiedzy; `en` i `pl` mają pełną obsługę (przetłumaczone nagłówki i terminy, kontrola nieostrych słów), każdy inny kod podstawową |
| `conversation_language` | `auto` albo kod języka | język, w którym Zavisha z wami rozmawia (wiadomości, lista kroków, pytania, raporty z postępu); `auto` podąża za językiem, w którym piszecie, a gdy nie jest jasny, jest angielski |
| `publish_language` | kod języka | język elementów publikowanych do ClickUp albo Jira; domyślnie `language` |
| `work_model` | `ai-native`, `ai-first`, `ai-assist` | ile kontroluje człowiek, w każdym środowisku: `ai-native` to pełna autonomia na jawnie podanych domyślnych odpowiedziach, z subagentami; `ai-first` to to samo tempo z etapami (Definition of Ready/Done) i trzema bramkami człowieka (inicjacja, zakres, architektura); `ai-assist` to pełna kontrola: każde pytanie zadane, bez subagentów, te same etapy i bramki |
| `question_mode` | `ask`, `defaults` | `ask`: łańcuch czeka na odpowiedzi; `defaults`: podaje odpowiedzi domyślne, zapisuje każdą jako założenie i idzie dalej |
| `gates.phased` | `true`, `false` | ustawia go profil (`true` dla `ai-first` i `ai-assist`); `true` sprawia, że każda zmiana zatrzymuje się na bramkach inicjacji, zakresu i architektury i sprawdza Definition of Ready/Done |
| `gates.path_default` | `short`, `full` | `full`, gdy każda zmiana w organizacji wymaga przeglądu modelem (B2), na przykład w dziedzinie regulowanej |
| `flags.gate` | `warn` (domyślnie), `block` | `warn`: zmianę można zatwierdzić z pokazanymi otwartymi sygnałami; `block`: skrypt odmawia zatwierdzenia zmiany z otwartymi sygnałami lub niesprawdzonymi obszarami (YAML: `flags:` / `gate: block`) |
| `privacy.level`, `privacy.mode` | `off`, `rules`, `full`; `ask`, `always`, `never` | jak ściśle dokumenty są anonimizowane, zanim agent je przeczyta |
| `privacy.dictionary` | `allow_terms`, `allow_persons`, `persons` | nazwy produktu i firmy, których nie wolno maskować, oraz nazwiska, które trzeba maskować zawsze |
| `models.tiers` | model dla każdego etapu | żeby wydać mniej na pracę mechaniczną albo więcej na specyfikację i przegląd końcowy |
| `models.subagents` | `true`, `false` | `false`, gdy polityka firmy wymaga jednej widocznej sesji |
| `publish.target` | `none`, `clickup`, `jira` | narzędzie do backlogu (plugin `publish` nie jest jeszcze wydany) |

Na przykład, aby odmawiać zatwierdzenia, dopóki sygnały są otwarte albo obszary niesprawdzone:

```yaml
flags:
  gate: block
```

## 2. Wasza baza wiedzy (`knowledge/`)

Pliki wiedzy to miejsce, w którym warsztat poznaje waszą organizację. Agenci traktują jako fakty tylko pliki zatwierdzone przez człowieka (`status: approved`). Każdy wiersz tabeli ma odwołanie do źródła albo `ASSUMPTION`.

### `product.md`: po co i czego nie robimy

| Sekcja | Co wpisać |
| --- | --- |
| `purpose` | po co jest produkt i dla kogo |
| `priorities` | co jest najważniejsze, jako `PRI-NNN` |
| `goals` (opcjonalna) | cele biznesowe jako `GOAL-NNN`: zmiana, obecna wartość, cel, termin, miara, źródło. Historyjki i wymagania je cytują; `trace.py` pokazuje cel → historyjka → kryterium → scenariusz |
| `not-the-product` | wykluczenia z zakresu jako `OUT-NNN`, z decydentem i źródłem. Specyfikacje wymieniają je w `Out`; recenzja traktuje historyjkę o wykluczonym elemencie jako krytyczną |

### `domain.md`: jak działa biznes

| Sekcja | Co wpisać |
| --- | --- |
| `glossary` | wasze pojęcia jako `TERM-NNN`, jeden wiersz na pojęcie, synonimy scalone |
| `business-rules` | sprawdzalne reguły jako `RULE-NNN` |
| `processes` | procesy jako `PROC-NNN`, z rolą odpowiedzialną za każdy krok |
| `states` (opcjonalna) | cykl życia kluczowego obiektu (wniosku, zamówienia): jeden wiersz na przejście, `(final)` przy stanach końcowych. Lint znajduje stany bez wyjścia i stany nieosiągalne |
| `roles` | role, nie stanowiska, jako `ROLE-NNN` |
| `discrepancies` | miejsca, w których źródła się nie zgadzają, jako `DISC-NNN`; agent nigdy ich nie rozstrzyga |

### `architecture.md`: systemy i zasady firmy

| Sekcja | Co wpisać |
| --- | --- |
| `standards` | konwencje, których przestrzega każda zmiana. Przy standardach jakości ustawcie `Quality` na charakterystykę ISO/IEC 25010 (wydajność, bezpieczeństwo, ...). Wymagania cytują te wiersze zamiast je powtarzać, a `knowledge.standards-coverage` raz raportuje, których charakterystyk nie pokrywa żaden standard |
| `systems`, `data-sources`, `agent-access`, `decisions` | co istnieje, kto jest właścicielem, czego agent może dotykać, decyzje (ADR), które wiążą zmiany |

Sekcje opcjonalne (`goals`, `states`) i nowe kolumny (`Goal`, `Path`, `Applies to`, `Verification`, `Quality`) nie są wymagane: pliki napisane przed ich wprowadzeniem dostają przy nowych kontrolach `skipped`, nigdy błąd.

## 3. Dopasujcie warsztat do tego, jak wdrażacie oprogramowanie

### Sposoby pracy

`/zavisha:start` wybiera jeden z trzech sposobów na podstawie tego, czy rozwiązanie jest sprawdzone, i znalezionych sygnałów:

| Sposób | Etapy | Pasuje do |
| --- | --- | --- |
| `team` | specify, plan, build, review | rutynowych zmian o znanym kształcie |
| `explore` | explore (prototyp) | sprawdzenia pomysłu, zanim się w niego zainwestuje |
| `full` | explore, specify, plan, build, review | integracji, regulacji, bezpieczeństwa, finansów, wszystkiego, co trudno odwrócić |

Każdy sygnał inny niż `not-applicable` oznacza `full`. Odpowiedź „Nie wiem” sama nie zmienia sposobu na pełny; zostawia obszar jako `cannot tell`, do rozstrzygnięcia przed końcem etapu specify. Pozostanie przy lżejszym sposobie to Twoja decyzja (`Way kept:`). Organizacja może też wymagać przeglądu modelem (B2) dla każdej zmiany: `gates.path_default: full`.

Podczas pracy konsekwencje w pięciu obszarach (`law`, `security`, `money`, `integration`, `irreversible`) trafiają jako wiersze `FLAG-NNN` do `knowledge/analysis/flags.md`; zapisuje je wyłącznie `flags.py`. Sygnał to fakt z materiału, nigdy ocena prawna; Zavisha nie stwierdza, że zmiana jest wolna od ryzyka ani że spełnia prawo. Statusy: `open` i `handed-over` są nierozstrzygnięte; `not-applicable`, `addressed` i `accepted` są rozstrzygnięte i ustawia je Twoje kliknięcie. Rejestr nie jest zatwierdzany. `/zavisha:flags` pokazuje rejestr i niesprawdzone obszary oraz zapisuje Twoje decyzje. Bramka raportuje `flags.register`, `flags.open`, `flags.coverage`, `flags.way` i `flags.unassigned`. `flags.gate: warn` (domyślnie) pozwala zatwierdzić zmianę z pokazanymi otwartymi sygnałami; `flags.gate: block` odmawia zatwierdzenia zmiany z otwartymi sygnałami lub niesprawdzonymi obszarami. Kliknięcie wymusza strażnik pluginu `zavisha`; gdy zainstalowane są tylko `analyst` albo `architect`, nic go nie wymusza — tylko instrukcja skilla.

### Jaką analizę prowadzić

Skille `analyst` tworzą łańcuch, ale żadna organizacja nie potrzebuje każdego kroku przy każdej zmianie. Wybierzcie według praktyki:

| Wasza praktyka | Używajcie | Pomińcie albo skróćcie |
| --- | --- | --- |
| Osobna faza analizy przed developmentem | cały łańcuch, potem `artifact-review` i bramka przed przekazaniem | - |
| Zespół zwinny, który pisze historyjki na refinemencie | `domain-glossary`, `user-stories`, `artifact-review` | plany wywiadów, modele procesów, specyfikację wymagań |
| Umowa albo przetarg wymagający formalnej specyfikacji | `requirements-spec` z NFR, `stakeholders` z RACI, `business-rules` | - |
| Usprawnienie albo automatyzacja procesu | `interview-plan`, `interview-transcript`, `process-model` (BPMN), `process-card` | historyjki, dopóki proces docelowy nie jest uzgodniony |
| Dużo wywiadów z użytkownikami biznesowymi | `interview-transcript`, potem `confirmation.py`, żeby rozmówca potwierdził ustalenia | - |
| Dziedzina regulowana | `standards` z `Quality` w `architecture.md`, NFR z `Verification`, sposób `full` | - |

Cały łańcuch zadaje wam najwyżej pięć pytań; `chain.py new` zaczyna nowy budżet dla nowego tematu.

Epiki są opcjonalne. Jeśli wasze historyjki użytkownika należą do większych celów, dodajcie sekcję `## Epics` (wiersze `EP-NNN` z celem, priorytetem i źródłem) i wypełnijcie kolumnę `Epic` w tabeli historyjek; `/analyst:user-stories` najpierw używa istniejących epików, a nowy proponuje tylko przy więcej niż jednym celu lub procesie albo na wasze życzenie. Wygenerowany widok grupuje wtedy historyjki według epików, opublikowana historyjka ma wiersz `**Epic:**`, a raport celów w `/zavisha:trace` prowadzi każdy cel przez epiki, historyjki, kryteria, scenariusze, zadania i testy. Epiki nie są publikowane w trackerze jako osobne pozycje; widać je tylko w wierszu `Epic:` opublikowanej historyjki. Plik bez epików jest sprawdzany i publikowany tak jak dotąd.

## 4. Język i słownictwo

- Trzy osobne ustawienia: `conversation_language` (jak Zavisha z wami rozmawia), `language` (co pisze w `knowledge/`) i `publish_language` (co trafia do trackera). Komendy, nazwy plików i wartości konfiguracji są po angielsku w każdym języku.
- `conversation_language` przyjmuje dowolny język: blok w `CLAUDE.md` i hook startu sesji mówią agentowi, którego użyć.
- Język treści: działa każdy kod. `en` i `pl` mają pełną obsługę. Każdy inny kod ma obsługę podstawową: treść w tym języku, nagłówki i terminy po angielsku, a kontrola nieostrych słów oznaczona jako `unverified`. Pełna obsługa innego języka wymaga słownika (`core/zavisha_core/i18n/<lang>.yml`) i listy nieostrych słów (`FORBIDDEN_TERMS` w `core/zavisha_core/gates.py`): to zmiana samego warsztatu (sekcja 6).
- Wasze słownictwo należy do słownika pojęć (`domain.md#glossary`), nie do promptów. Skille używają identyfikatorów `TERM-` zamiast definiować słowa od nowa.
- Nazwy, których anonimizacja ma nie ruszać (wasz produkt, wasza firma), wpiszcie w `privacy.dictionary.allow_terms`.

## 5. Agenci i `CLAUDE.md`

- `init` zapisuje szkice czterech agentów projektu w `.claude/agents/` (analityk źródeł, implementer, recenzent zadania, recenzent końcowy). Dostosujcie je do waszego stosu i nawyków przeglądu; to wasze pliki.
- `init` zapisuje w `CLAUDE.md` blok między `<!-- zavisha:begin -->` a `<!-- zavisha:end -->`. Własne zasady piszcie poza blokiem: kolejny `init` może przepisać blok, nigdy resztę.
- Zasady całej organizacji, które wiążą każdą zmianę (bezpieczeństwo, ochrona danych, dostępność), należą do `architecture.md#standards`, gdzie bramka i skille mogą je cytować.

## 6. Zmiana samego warsztatu (fork)

Zmieniajcie warsztat tylko wtedy, gdy pierwsza warstwa nie wyraża waszej praktyki. Pracujcie w forku tego repozytorium i instalujcie pluginy z niego.

| Co | Gdzie |
| --- | --- |
| Szablony wiedzy (sekcje i kolumny `product.md`, `domain.md`, `architecture.md`, `index.md`, `log.md`) | `plugins/zavisha/templates/knowledge/`; sekcje wymagane w `core/zavisha_core/templates_spec.py` |
| Szablony artefaktów analizy | `plugins/analyst/templates/analysis/`; typy i sekcje w `core/zavisha_core/analysis_spec.py` |
| Zasady, których przestrzega każdy skill analityka | `plugins/analyst/references/standing-rules.md` |
| Kroki skilla | `plugins/<plugin>/skills/<skill>/SKILL.md` |
| Nieostre słowa dla języka | `FORBIDDEN_TERMS` w `core/zavisha_core/gates.py` |
| Budżet pytań łańcucha | `QUESTION_BUDGET` w `core/zavisha_core/chain.py` |
| Kategorie NFR, rodzaje ścieżek kryteriów, metody weryfikacji NFR | `NFR_CATEGORIES`, `CRITERION_PATHS`, `NFR_VERIFICATION` w `core/zavisha_core/analysis_checks.py` |
| Etapy dla sposobu pracy | `_WAY_STAGES` w `core/zavisha_core/changes.py` |
| Tłumaczenia nagłówków i terminów | `core/zavisha_core/i18n/` |

Po zmianie:

1. `uv run python scripts/sync_core.py`: kopiuje rdzeń do `lib/` każdego pluginu i szablony wiedzy do pluginu analityka.
2. `uv run python -m pytest`: testy.
3. `uv run python scripts/check_all.py`: lint skilli.
4. `PYTHONPATH=core uv run python -m zavisha_core.eval.gate_mutations --templates plugins/analyst/templates`: sprawdzian bramek przez zaszczepione wady. Jeśli zmiana obniża wynik, któraś kontrola przestała coś łapać.

Lepiej dodawać niż usuwać: nowa opcjonalna kolumna, której kontrola przy braku kolumny zwraca `skipped`, nie psuje żadnego istniejącego projektu.

## 7. Czego nie wyłączać

Te elementy dają warsztatowi wiarygodność. Bez nich staje się generatorem tekstu.

- **Zatwierdzanie przez człowieka.** Tylko osoba ustawia `status: approved`. Agenci piszą szkice.
- **Odwołania do źródeł.** Każdy fakt wskazuje źródło albo jest oznaczony `ASSUMPTION`. Nieznana wartość to „no data” z otwartym pytaniem, nigdy zgadywanie.
- **Sprzeczności zostają widoczne.** Rozbieżności stają się wierszami `DISC-` do rozstrzygnięcia przez człowieka.
- **`raw/` poza zasięgiem.** Agent czyta tylko zanonimizowany tekst w `sources/`.
- **Bramki.** Zmieniajcie ścieżkę (`short` albo `full`), nie kontrole. Wynik `unverified` to pytanie do człowieka, a nie błąd do wyciszenia.

## Lista kontrolna wdrożenia

1. Uruchomcie `/zavisha:init` na gałęzi; wybierzcie `work_model` i `question_mode` dla zespołu.
2. Wypełnijcie `product.md` (cel, cele biznesowe, wykluczenia), `domain.md` (słownik, role, reguły) i `architecture.md#standards` na podstawie dokumentów (`/analyst:source-import`, `/zavisha:ingest`); zatwierdźcie to, co jest poprawne.
3. Zdecydujcie, których sposobów pracy i skilli analityka używa wasz proces wdrażania (sekcja 3), i zapiszcie to w `CLAUDE.md`, poza blokiem Zavishy.
4. Dostosujcie agentów projektu w `.claude/agents/`.
5. Przeprowadźcie jedną prawdziwą zmianę od początku do końca i poprawcie ustawienia.
