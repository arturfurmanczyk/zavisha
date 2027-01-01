# Zavisha

Warsztat spec-driven development dla Claude Code: analiza, specyfikacja, bramki jakości i zatwierdzenie przez człowieka.

## Status: 1.31.9 (zapytania ofertowe i oferty)

Nazwa pochodzi od Zawiszy Czarnego: „polegać jak na Zawiszy”. W Claude Code możesz mówić do warsztatu „Zawisza” albo „Zavisha” (sam zawsze przedstawia się jako Zavisha); polecenia z ukośnikiem to `/zavisha:…`.

W wersji 1.31.9 komunikat blokady mówi, jak przez nią przejść.

W wersji 1.31.8 to polecenie może podać folder w zapisie Git Bash (`/c/...`).

W wersji 1.31.7 polecenie zatwierdzone kliknięciem może wskazywać własne repozytorium.

W wersji 1.31.6 agent, który pisze w `product.md` lub `domain.md`, oznacza ten plik jako wygenerowany przez AI.

W wersji 1.31.5 start sesji podpowiada agentom, jak pisać polecenia, które strażnik umie odczytać.

W wersji 1.31.4 strażnik przepuszcza samo czytanie listy gałęzi i zwykłe wypchnięcie gałęzi roboczej z innego folderu.

W wersji 1.31.3 strażnik zatrzymuje wypchnięcie, które ustawienia gita skierowałyby do main albo master.

W wersji 1.31.2 strażnik przepuszcza wypchnięcie gałęzi roboczej z innego folderu, gdy cel jest podany wprost, a sesja dostaje wskazówkę, żeby wyniki zadań czytać narzędziem Read.

W wersji 1.31.1 strażnik przepuszcza nieszkodliwe polecenia Gita, które wcześniej zatrzymywał (podgląd scalenia, wiadomość commita w dłuższym poleceniu, scalenie do gałęzi roboczej w innym folderze), i zamyka kilka sposobów na wypchnięcie `main` albo przeczekanie kontroli.

W wersji 1.31.0 `estimate` dodaje `/estimate:rfp` i `/estimate:compare-offers`, czyli zapytanie ofertowe do kilku firm i porównanie ich ofert, oraz `/estimate:offer`, ofertę software house'u dla jego klienta. Opis niżej w części „Zapytania ofertowe i oferty”. Skille `rfp`, `compare-offers` i `offer` są ocenione i poświadczone dla wersji 0.4.0.

W wersji 1.30.1 agent może odczytać wyniki własnych zadań w tle, a strażnik nie daje się już oszukać poleceniom, które tylko wyglądają na zwykły odczyt i mogły uruchomić zatwierdzenie bez Twojego kliknięcia.

Wersja 1.30.0 dodaje opcjonalną wtyczkę `release` 0.1.0: `/release:setup`, `/release:prepare`, `/release:accept` i `/release:ship` prowadzą jedno wydanie od gotowego kodu do produkcji, a każde polecenie na produkcji wykonuje człowiek. Jej skille spełniły próg ewaluacji i są poświadczone dla 0.1.0; ich treść się od tego czasu nie zmieniła.

W wersji 1.29.2 zniknęły kolejne niepotrzebne blokady: proste `$( )` w napisie i zmienne PowerShella, które nie są uruchamiane, nie zatrzymują już niegroźnego polecenia.

W wersji 1.29.1 zabezpieczenie blokuje mniej niegroźnych poleceń: nie zatrzymuje już tekstu zapisywanego do pliku przez heredoc ani samego czytania skryptu zatwierdzania.

W wersji 1.29.0 przy ważnym dokumencie można poprosić o bramkę „dwa razy”: sędzia pracuje dwukrotnie, a uwagi są łączone.

W wersji 1.28.2 zabezpieczenie pozwala usunąć inną gałąź na serwerze, gdy projekt stoi na `main`, na przykład po scaleniu pull requesta.

W wersji 1.28.1 sędzia B2 pisze w języku projektu, komunikaty bramki i sędziego są jaśniejsze, nowe pliki wiedzy dostają aktualne daty, a plik zmiany openspec liczy się jako źródło.

Wersja 1.28.0 (`estimate` 0.3.0) dodaje godziny przepracowane dla klientów płacących za godziny: `/estimate:hours` zapisuje je w miesiącu względem opcjonalnej puli i ostrzega, zanim pula się skończy, a `/estimate:work-report` przygotowuje raport Word i Excel do faktury, gdy zamkniesz okres kliknięciem. Projekt, który prowadzi dziennik godzin, potrzebuje wszystkich wtyczek w wersji 1.28.0. Skille `hours` i `work-report` są ocenione i poświadczone dla wersji 0.3.0. `/estimate:market-rates`, także w 1.28.0, zbiera stawki rynkowe z publicznych stron i raportów, zachowuje źródło każdej i wylicza najniższą, typową i najwyższą; bez Twojego kliknięcia nic nie jest przyjmowane. `/estimate:effort` i `/estimate:past-work` pytają o tryb dla każdej specjalizacji (bez AI, z pomocą AI jako `+ai` albo AI-Native jako `+native`), a estymacja może porównać do trzech scenariuszy takich trybów obok siebie. `diagram` (0.9.14), `prototype` (0.4.6) i `legal` (0.1.4) zmieniają numer tylko dlatego, że zawierają zmieniony rdzeń.

Wersja 1.27.0 (`estimate` 0.2.0) dodaje `/estimate:past-work`: wycenia wykonaną pracę na podstawie historii git, dokumentów i plików, z godzinami według specjalizacji, które potwierdzasz, i plikiem Excel na Twoje stawki. `/estimate:effort` też wybiera teraz specjalizacje. Projekt, który dodaje własne specjalizacje, potrzebuje wszystkich wtyczek w wersji 1.27.0. Skille `effort` i `past-work` oceniono w wersji 1.28.0 i poświadczono dla wersji 0.3.0. `diagram` (0.9.13), `prototype` (0.4.5) i `legal` (0.1.3) zmieniają numer tylko dlatego, że zawierają zmieniony rdzeń.

Wersja 1.26.2 poprawia `/legal:brief`: kolumnę „Described as” wypełnia skrypt z zapisanych źródeł, przy zapisie Worda pojawia się ostrzeżenie o tym, co trzeba sprawdzić, a `legal` instaluje się na życzenie (`legal` 0.1.2). `brief` nadal nie spełnia progu ewaluacji (42%).

Wersja 1.26.1 poprawia plugin `estimate` (0.1.2) po pierwszej próbie na prawdziwym projekcie, od godzin do plików Word i Excel trzeciej rundy: godziny są pokazane w rozmowie, zanim je potwierdzisz, pytanie o kwoty pada przed zatwierdzeniem, a eksportowane pliki są w całości w języku treści. Zmienione skille oceniono ponownie (`cost-case` 92%, `effort` 92%, `revise` 100%, serie v0101-cost-case, v0101-estimate i v0101-revise-regrade). `diagram` (0.9.11), `prototype` (0.4.3) i `legal` (0.1.1) zmieniają numer tylko dlatego, że zawierają kopię zmienionego rdzenia.

Wersja 1.26.0 (`diagram` 0.9.10, `prototype` 0.4.2, `estimate` 0.1.1) dodaje opcjonalną wtyczkę `legal` 0.1.0: `/legal:review`, `/legal:brief` i `/legal:answer`; opis jest niżej w części „Pytania prawne”. Wtyczka nie wydaje opinii prawnych. Pozostałe wtyczki zmieniają numer, bo zawierają kopię zmienionego rdzenia.

Wersja 1.25.0 dodaje plugin `estimate` 0.1.0: `/estimate:effort` szacuje godziny według ról, `/estimate:cost-case` pisze wewnętrzny dokument decyzyjny i eksportuje pliki Word i Excel, a `/estimate:revise` otwiera nową rundę po uwagach. Istniejące projekty uruchamiają `/zavisha:upgrade` raz, zanim zapiszą stawki. Skille oceniono (`cost-case` 100%, `effort` 94%, `revise` 100%, seria v0100-estimate-regrade; `effort` i `revise` po poprawieniu trzech warunków oceny, na tych samych odpowiedziach). `diagram` (0.9.9) i `prototype` (0.4.1) zmieniają numer tylko dlatego, że zawierają kopię zmienionego rdzenia.

Wersja 1.24.0 (`prototype` 0.4.0) dodaje `/prototype:brand`: odczytuje kolory, czcionki i kształty ze strony lub plików klienta do `prototype/brand/`, a `/prototype:build` ich używa. Ocenione: `brand` i `build` 92%, `guide` 83% (serie v1240-prototype i v1240-prototype-r2).

Wersja 1.23.0 (`diagram` 0.9.8, `prototype` 0.3.0) pozwala `/prototype:share` opublikować prototyp za hasłem na własnym koncie Cloudflare Pages użytkownika, sprawdzić, że nic nie otwiera się bez hasła, zapisać wdrożenie i je zdjąć. Sprawdzono to z atrapą Cloudflare, a nie na prawdziwym koncie; `share` oceniono w serii v1230-share-r3 (94%). `diagram` zmienia wersję tylko dlatego, że zawiera zmieniony rdzeń.

Wersja 1.22.0 (`diagram` 0.9.7, `prototype` 0.2.0) dodaje `/prototype:debrief`: notatki z pokazu prototypu zamieniają się w ustalenia z cytatami i zdjęciami ekranów, sprawdzone skryptem i przekazane skillom analityka. `debrief` oceniono w serii v1240-prototype-r2 (100%). `diagram` zmienia wersję tylko dlatego, że zawiera zmieniony rdzeń.

Wersja 1.21.0 (`diagram` 0.9.5, `prototype` 0.1.19) dodaje sygnały konsekwencji i `/zavisha:flags`; opis jest niżej w części „Sygnały konsekwencji”. `diagram` i `prototype` zmieniają numer tylko dlatego, że zawierają kopię zmienionego rdzenia.


Wersja 1.20.0 (`diagram` 0.9.4, `prototype` 0.1.18) dodaje `/analyst:reference-review`: jeden wycinek istniejącego produktu w `knowledge/analysis/references/<slug>.md`, z każdą funkcją (`FEA-`) oznaczoną jako `seen`, `described` albo `guess` oraz zapisaną decyzją klienta (`pending`, `want`, `change`, `reject`, `unknown`); kolejne rundy to `<slug>-2.md`. Nowe kontrole B1 `analysis.feature-certainty`, `analysis.reference-decision` i `analysis.reference-as-source` pilnują, by wiersz powołujący się na źródło wzorca wskazywał `FEA-` z decyzją `want` lub `change`. Nowy skill oceniono w serii v1200-reference-review-r2 (6 przypadków, 17 z 18 prób zaliczonych, bez błędów krytycznych); w pierwszej serii zaliczył 11 z 18, po czym poprawiono cztery warunki oceny, a tekstu skilla nie zmieniono. Nigdy się nie loguje, nie rezerwuje i nie płaci oraz nie wyłapuje strony dostawcy, której nie ma w żadnym przeglądzie. `diagram` i `prototype` mają nowe numery tylko dlatego, że zawierają zmieniony rdzeń.

Wersja 1.19.0 (`diagram` 0.9.3, `prototype` 0.1.17) pozwala `/analyst:source-import <https address>` zaimportować stronę internetową jako źródło `S-NNN`: stronę pobiera nowy skrypt `web_import.py` (tylko http/https, adresy lokalne i prywatne odrzucane także po przekierowaniach, 20 s / 5 MB / 5 przekierowań, bez cookies, zatrzymuje się przy 401/403/429 lub kontroli botów) albo rejestruje ją `capture` ze strony przeczytanej w przeglądarce, z oryginałem w `raw/web/` i kopią w `sources/S-NNN/S-NNN.md`; imiona i nazwiska na stronach internetowych nie są maskowane na poziomie `rules`. Zmieniony tekst source-import i dwa nowe przypadki oceniono w serii v1190-source-import (7 przypadków, 18 z 21 prób zaliczonych, bez błędów krytycznych). `diagram` i `prototype` mają nowe numery tylko dlatego, że zawierają zmieniony rdzeń. Wersja 1.13.0 (`diagram` 0.7.0, `prototype` 0.1.10) zamyka uwagi po etapie 4: koncepcja rozwiązania, która wraca do ręcznie pisanego diagramu, traci wygenerowane pliki, których już nic nie rysuje (pliki z ręcznymi zmianami zostają i są wymienione), zatwierdzony plik nie dostaje nowych obrazów aż do nowej wersji roboczej, `/diagram:import` zachowuje pogrubienie lub kursywę zmienianej komórki, a sześć skilli rysujących własny diagram wyjaśnia ostrzeżenie o zatwierdzonym pliku, którego nie narysowano ponownie. Te sześć skilli i `/diagram:import` oceniono ponownie (seria v1111-diagram-minors, wszystkie siedem spełnia próg wydania), a seria ewaluacji ocenia teraz ponownie odpowiedź z powtórzonego przebiegu zamiast zachować stare werdykty. Wersja 1.12.0 (`diagram` 0.6.0, `prototype` 0.1.9) zapisuje tytuły i nagłówki nowych plików oraz generowane sekcje diagramów w języku treści projektu: projekt z `language: pl` dostaje `# Wiedza dziedzinowa`, `## Słownik pojęć`, `Brak danych.` i `### Widok biznesowy` zamiast angielskich; identyfikatory, nazwy kolumn i znaczniki sekcji zostają po angielsku, a sekcje wygenerowane po angielsku przez wcześniejszą wersję nadal przechodzą kontrole. Tekst skilli się nie zmienił. Wersja 1.11.0 (`diagram` 0.5.0, `prototype` 0.1.8) pozwala sześciu skillom rysować własny diagram z tabel, które wypełniają, przy każdym uruchomieniu ich skryptu sprawdzającego i bez pluginu `diagram`: `/analyst:process-model` (schemat blokowy obok pliku BPMN), `/analyst:business-rules` (diagram stanów dla każdego obiektu), `/analyst:domain-glossary` (model domeny z nowej tabeli `relations`), `/architect:as-is-architecture` (przepływy danych z granicami zaufania), `/architect:solution-concept` (kontenery C4) i `/architect:interface-spec` (diagram sekwencji). Diagram nigdy nie przechowuje własnych faktów; `/diagram:import` zapisuje zmiany zrobione w draw.io z powrotem w tabelach pliku, `diagrams.sections` (pytanie w `/diagram:setup`, wiersz w `/zavisha:doctor`) decyduje, czy brakujący lub nieaktualny diagram jest ostrzeżeniem, błędem, czy niczym, a eksport obrazów znajduje teraz pliki tych diagramów. Dziewięć zmienionych skilli zostało ocenionych (serie v1100-diagram-sections i v1101-diagram-sections) i spełniło próg wydania; osiem z nich ma w tym wydaniu ten sam tekst, a `/diagram:import` zawiera teraz także linię `change kind` z wersji 1.10.0 i został oceniony ponownie (seria v1110-diagram-import, 93% ze skillem, 0% bez); właściciel poświadczył wszystkie skille w tym wydaniu. Wszystkie poświadczenia właściciel odnowi przy 1.11.0 / `diagram` 0.5.0 / `prototype` 0.1.8. Wersja 1.10.0 (`diagram` 0.4.0, `prototype` 0.1.7) pozwala `/diagram:import` uznać pole narysowane w draw.io innym kształtem (zaokrąglenie, walec, gruba lub podwójna ramka, zwykły prostokąt) za zmianę jego rodzaju: `diff` pokazuje `change kind node X: process → store`, zmianę stosuje się po tym samym jednym kliknięciu i zapisuje w `knowledge/diagrams/edits.md`; sam kolor nigdy nie zmienia rodzaju, a `render` nie nadpisze takiej zmiany przed jej importem. `/diagram:draw` podaje kolejność kolumn tabel `c4-container`. Zmienione teksty umiejętności `import` i `draw` czekają na nową serię ewaluacji i poświadczenie właściciela. Wersja 1.9.5 (`diagram` 0.3.5, `prototype` 0.1.6) nadaje diagramom kolory ról z przykładu właściciela (bramka żółta, decyzja człowieka niebieska, system zewnętrzny szary, wynik zielony) w draw.io i w Mermaidzie, a kolory ustawione ręcznie nadal mają pierwszeństwo; wczytuje duży plik `.drawio` z tysiącami przerywanych ramek w ułamku sekundy zamiast w kilka sekund; zapisuje id maszyny stanów i sekwencji, których prawdziwy Mermaid nie przyjmuje (np. `default` albo `accTitle`), w postaci zakodowanej; a id kroków procesu zapisuje wspólnym zapisem sprawdzonym w `mmdc`; tekst umiejętności się nie zmienił. Wersja 1.9.4 (`diagram` 0.3.4, `prototype` 0.1.5) zachowuje kolory ustawione ręcznie w pliku `.drawio` przy ponownym `render`, czyta plik `.drawio` z wieloma stronami ze strony diagramu i zachowuje pozostałe strony oraz zapisuje w `knowledge/diagrams/edits.md` każdą zastosowaną zmianę importu, nie tylko nowe elementy; tekst umiejętności się nie zmienił. Wersja 1.9.3 (`diagram` 0.3.3, `prototype` 0.1.4) zapisuje id, których prawdziwy Mermaid nie umie odczytać (np. `end-user` albo `graph-db`), w postaci zakodowanej, którą czytniki odkodowują, czyni stan złożony w pliku `.mmd` maszyny stanów grupą, którą import pomija (przejście do niego jest „nie zastosowano”, jak w `.drawio`), zachowuje technologię skopiowanego pudełka `c4-container` i zaostrza jeden przypadek ewaluacji `draw`; tekst umiejętności się nie zmienił. Wersja 1.9.2 (`diagram` 0.3.2, `prototype` 0.1.3) dzieli kod importu diagramów na mniejsze moduły bez zmiany wyników i poprawia drobne błędy importu: linia z samym `;` w pliku `.mmd` schematu blokowego nie zatrzymuje już czytnika, grupy o tej samej nazwie w typie bez grup dają jedną linię „nie zastosowano”, a krawędź narysowana do takiej grupy jest nazwana jej etykietą; tekst umiejętności się nie zmienił. Wersja 1.9.1 (`diagram` 0.3.1, `prototype` 0.1.2) poprawia dwa sprawdzenia `diagram`: stan nazwany jak wartość `Owner` lub `Status` otwartego pytania nie jest już uznawany za wymieniony w tym pytaniu, a import odrzuca liczność z brakującą stroną zamiast ją przyjąć. Wersja 1.9.0 przenosi plugin `diagram` na 0.3.0: `/diagram:draw` rysuje teraz także diagramy `c4-container`, `state-machine`, `domain-model` i `sequence` (każdy ze swoimi tabelami, widokiem biznesowym i technicznym oraz nowymi sprawdzeniami stanu początkowego, osiągalności, wyjść, haseł słownika i kolejności komunikatów), a `/diagram:import` i `/diagram:promote` działają dla pierwszych trzech; diagram sekwencji jest tylko generowany. Pięć podstawowych pluginów tylko idzie za wersją, a `prototype` przechodzi na 0.1.1 z zaktualizowanym wbudowanym rdzeniem. Zmienione skille `draw`, `import` i `promote` zostały ocenione ponownie (serie v190-diagram i v190-diagram-r3) i spełniają próg wydania; wszystkie pięć skilli `diagram` jest poświadczonych przez właściciela w wersji 0.3.0. Wersja 1.8.1 zmienia krok „Co dalej” w `/analyst:stakeholders`: polecanym następnym krokiem jest `/analyst:gaps` (skill oceniony ponownie, spełnia próg wydania i został poświadczony przez właściciela w wersji 1.8.1; `/zavisha:start` jest teraz poświadczony również, w wersji 1.7.1). Wersja 1.8.0 dodaje plugin `prototype` 0.1.0 (faza 1): `/prototype:mockup`, `/prototype:build` i `/prototype:share` zamieniają prośbę w makietę niskiej wierności, klikalną jednorazową aplikację z danymi przykładowymi i lokalne demo; to dowód do wymagań, nigdy nie scalany do `main`. Wygląd marki klienta, publiczny adres chroniony hasłem i podsumowanie po demo przyjdą w kolejnych wersjach. To coś innego niż `/zavisha:prototype`, czyli sprawdzenie pomysłu przez inżyniera, które testuje jeden ryzykowny pomysł techniczny; pięć podstawowych pluginów tylko idzie za wersją, a `diagram` zostaje przy 0.2.1. Cztery nowe skille zostały ocenione (seria v0150-prototype) i spełniają próg wydania. Wersja 1.7.1 poprawia tekst `/zavisha:start` (w trybie ask przed obiema odpowiedziami nie wpisuje sposobu pracy) i jeden oceniacz ewaluacji `start`, po nowej serii ewaluacji trzech skilli, których poświadczenia się zdezaktualizowały; `research-synthesis` i `upgrade` spełniły próg wydania i zostały poświadczone ponownie. Wersja 1.7.0 dodaje `/analyst:gaps`: jedną listę na przegląd tego, czego analiza jeszcze nie wie, z informacją, kto może zamknąć każdą lukę, oraz z proponowanymi sesjami (wywiad, wywiad grupowy, warsztat); `/analyst:interview-plan` potrafi zaplanować taką sesję (oba skille zostały ocenione, spełniają próg wydania, a właściciel poświadczył je w wersji 1.7.0). Wersja 1.6.1 poprawia teksty skilli `import` i `draw` oraz jeden przypadek ewaluacji `sketch` po pierwszej serii ewaluacji skilli drugiego etapu diagramów (`diagram` 0.2.1); `promote` spełnił w tej serii próg wydania. Wersja 1.6.0 pozwala poprawiać diagramy ręcznie i wprowadzać te zmiany z powrotem: `/diagram:import` pokazuje różnicę między poprawionym plikiem `.drawio` lub `.mmd` a tabelami bazy wiedzy, pyta raz i stosuje ją (zatwierdzony diagram wraca do wersji roboczej z podniesioną wersją; nowe elementy dostają źródło `EDIT-` i wiersz w `knowledge/diagrams/edits.md`), `/diagram:promote` zamienia szkic roboczy w diagram ze źródłami, a `render` zachowuje pozycje przesunięte w draw.io. Plugin `diagram` przechodzi na 0.2.0; pozostałe pięć pluginów tylko podąża za wersją (zatwierdzanie odmawia teraz diagramów, których wiersze nadal wskazują źródło `SKETCH:`). Zmienione i nowe skille diagramów czekają na nową serię ewaluacji i Twoje poświadczenia; żadna seria nie została jeszcze uruchomiona. Wersja 1.5.0 dodaje `/analyst:research-synthesis`: mapę tematów zbudowaną ze wszystkich rodzajów źródeł (wywiady, dokumenty, nagrania, dane, obrazy), jeden plik na rundę badań, z szerokością pokazaną jako „n z N” źródeł; pięć nowych sprawdzeń bramki (`analysis.source-kind`, `analysis.source-duplicate`, `analysis.theme-evidence`, `analysis.theme-breadth`, `analysis.theme-not-conclusion`) sprawdza rodzaje źródeł, duplikaty, dowody, szerokość i tematy będące samym wnioskiem; problemy mogą wskazywać tematy `THM-`, `/zavisha:trace` pokazuje tematy, a B2 ocenia tematy na tle cytowanych zapisów. Nowy skill i zmieniony tekst `problem-frame` zostały ocenione (oba spełniają próg wydania), a właściciel poświadczył oba w wersji 1.5.0. Wersja 1.4.1 poprawia trzy przypadki ewaluacji pluginu `diagram` (0.1.1) po jego pierwszej serii ewaluacji; skille się nie zmieniły. Wersja 1.4.0 dodaje opcjonalny plugin `diagram` (0.1.0, wczesny podgląd): diagramy przepływu danych i kontekstu rysowane z tabel bazy wiedzy, każdy w widoku biznesowym i technicznym, zapisane jako pliki Mermaid i draw.io, oraz szybkie szkice robocze; bramka sprawdza diagramy, a `/zavisha:doctor`, `/zavisha:init` i `/zavisha:upgrade` znają nowe ustawienie obrazów. Pozostałe pięć pluginów przechodzi razem z nim na 1.4.0; nowe skille czekają jeszcze na serię ewaluacji i Twoje poświadczenia. Wersja 1.3.0 dodaje `/analyst:problem-frame`: ze źródeł i zapisów wywiadów zapisuje problemy `PROB-` (czyj to ból, ile kosztuje, dowody i rozwiązanie, o które prosił klient) i proponuje szkice celów `GOAL-` w `knowledge/product.md`, które wskazują je w nowej kolumnie `Problem`; bramka sprawdza problemy i powiązanie celu z problemem, B2 wychwytuje problem lub cel, który jest przebranym rozwiązaniem, a `/zavisha:trace` zaczyna od problemu. Tabele celów starszych projektów, bez kolumny `Problem`, nowe sprawdzenie pomija. Wersja 1.2.4 to poprawka: `/zavisha:init` i `/zavisha:doctor` sprawdzają uv i Pythona przed pierwszym poleceniem, wyjaśniają, czego brakuje, i instalują uv dopiero po Twoim kliknięciu. Wersja 1.2.3 to poprawka: hooki strażników działają na zwykłym `python`, bez uv, więc Python zarządzany przez uv i zablokowany przez Smart App Control w Windows nie blokuje już wszystkich narzędzi, a start sesji ostrzega o takiej konfiguracji (zobacz [Rozwiązywanie problemów](#rozwiązywanie-problemów)). Wersja 1.2.1 to poprawka: `/zavisha:approve` sam uruchamia bramkę, gdy plik nie ma raportu bramki dla bieżącej treści (lokalne sprawdzenia B1 bez pytania, sędzia B2 po zapowiedzi), i nie proponuje „Zatwierdź” dla pliku z otwartym krytycznym znaleziskiem. Wersja 1.2.0 kończy profil AI-First: jak AI-Native używa subagentów i jawnie podanych domyślnych odpowiedzi, a jak AI-Assist pracuje w etapach z Definition of Ready/Done i trzema bramkami człowieka (inicjacja, zakres, architektura); pytanie o profil w `/zavisha:init` porównuje teraz trzy profile według tego, ile kontroluje człowiek. Zmienione skille `init` i `start` zostały ocenione ponownie (oba spełniają próg wydania), a właściciel poświadczył wszystkie skille w wersji 1.2.0. Wersja 1.1.1 to poprawka: hooki pluginów (strażnik zatwierdzeń, zapisów sesji i scaleń, strażnik `raw/`, strażnik trackera i sprawdzenie na starcie sesji) działają tylko w projektach zainicjowanych przez `/zavisha:init` (plik `.zavisha/config.yml` w projekcie albo na gałęzi jego repozytorium), więc instalacja w zakresie użytkownika nie zmienia już Twoich innych projektów: tam hooki milczą i niczego nie zapisują. Wszędzie chronione zostają tylko własny skrypt zatwierdzania Zavishy, skrypt wydania i pliki `attestation.yml` pluginów (nie własny `approve.py` projektu), a usunięcie `.zavisha/config.yml` z katalogu roboczego nie wyłącza strażników. Skille się nie zmieniły; właściciel poświadczył je ponownie dla 1.1.1 na zapisanych seriach ewaluacji. Wersja 1.1.0 pozwala agentowi scalić zmiany do `main`/`master` tylko zaraz po Twoim kliknięciu „Scal do main” (strażnik sprawdza kliknięcie, tak jak przy zatwierdzaniu); plugin zavisha został oceniony ponownie na kodzie 1.1.0 (13 z 13 skilli spełnia próg wydania), pozostałe pluginy się nie zmieniły, a właściciel poświadczył wszystkie skille ponownie w wersji 1.1.0. Strażnik sprawdza tekst polecenia, więc nie widzi scalenia ukrytego w skrypcie pomocniczym, zmiennej ani aliasie powłoki. Wersja 1.0.0 to pierwsze stabilne wydanie: każdy skill został oceniony z umiejętnością i bez niej, ze sprawdzeniem natywnym, i poświadczony przez właściciela; Zavisha jest gotowy do użycia. Wersja 0.11.1 poprawia oceniacze ewaluacji i sposób, w jaki `skill-card` traktuje polecenia wewnątrz plików. Wersja 0.11.0 dodaje silnik ewaluacji (seria przebiegów przypadków za pół ceny z limitem wydatków, trzy rodzaje sędziów, porównanie z modelem lokalnym i triage uwag) oraz przypadki ewaluacji dla skilli `doctor`, `upgrade`, `skill-card` i `skill-eval`. Wersja 0.10.0 zamieniła zatwierdzanie w kliknięcie sprawdzane przez strażnika, a 0.9.0 dodała opcjonalne epiki nad historyjkami. Wersja 0.7.0 dodała krok „Co dalej” na końcu każdego polecenia. Wersja 0.5.0 dodała plugin `publish` (zatwierdzone historyjki i wymagania trafiają do ClickUp lub Jiry po planie na sucho i Twojej wyraźnej zgodzie; sprawdzony na żywo w ClickUp; Jira jeszcze nie). Wersja 0.4.0 dodała plugin `architect` (łańcuch architektury), adapter Spec Kit obok OpenSpec, pracę z modelami lokalnymi (Ollama), poziom prywatności `full` z lokalnym NER, etap przeglądu kodu oraz polecenia `doctor` i `upgrade` do rdzenia MVP (przygotowanie projektu, trzy sposoby pracy, bramki, śledzenie pokrycia, łańcuch analizy z pluginu `analyst`, baza wiedzy zasilana dokumentami, anonimizacja i zgłaszanie uwag). Dotychczasowe ewaluacje są wczesne i niewielkie (zob. [docs/evals/2026-12-plan02-early-eval.md](docs/evals/2026-12-plan02-early-eval.md), [docs/evals/2026-12-plan03-early-eval.md](docs/evals/2026-12-plan03-early-eval.md), [docs/evals/2026-12-plan04-early-eval.md](docs/evals/2026-12-plan04-early-eval.md) i [docs/evals/2026-12-plan05-early-eval.md](docs/evals/2026-12-plan05-early-eval.md)), więc traktuj ich wyniki jako punkt wyjścia, nie gwarancję. Lista zmian: [CHANGELOG.md](CHANGELOG.md).

## Szybka instalacja

Potrzebujesz Claude Code, gita, Pythona 3.11+ jako `python` w PATH (na nim działają hooki; na Windows weź podpisany instalator z python.org) i [uv](https://docs.astral.sh/uv/) (na nim działają skrypty Zavishy). Na Windows: `winget install astral-sh.uv`. Na Windows wyłącz też „alias wykonywania aplikacji” dla python, który tylko otwiera Microsoft Store. Jeśli brakuje uv albo Pythona, wtyczki i tak się zainstalują, ale skrypty albo strażnicy Zavishy nie wystartują. `/zavisha:init` i `/zavisha:doctor` sprawdzają oba narzędzia przed pierwszym poleceniem, mówią, czego brakuje i po co to jest, a uv instalują dopiero po Twoim kliknięciu (Python to link: jego instalator działa poza czatem). Samo ostrzeżenie na starcie sesji działa na `python`, więc bez Pythona nie może się pojawić: na nowym komputerze zacznij od `/zavisha:doctor`. Problemy: zobacz [Rozwiązywanie problemów](#rozwiązywanie-problemów).

1. **Dodaj wtyczki.** Otwórz sesję Claude Code w folderze swojego projektu i wpisz:
   > Dodaj marketplace `arturfurmanczyk/zavisha` i zainstaluj w tym projekcie wtyczki zavisha, analyst, architect, privacy, publish, prototype i estimate (scope local). Dopisz `diagram`, jeśli chcesz mieć diagramy.

   Albo w terminalu, w folderze projektu:
   ```powershell
   claude plugin marketplace add arturfurmanczyk/zavisha
   ```
   ```powershell
   foreach ($p in 'zavisha','analyst','architect','privacy','publish','prototype','estimate') { claude plugin install "$p@zavisha" --scope local }
   ```
   Diagramy są opcjonalne: dodaj `claude plugin install diagram@zavisha --scope local` (potem `/diagram:setup` włącza obrazy PNG i SVG). Skrypt instalacyjny opisany niżej instaluje `diagram` razem z pozostałymi wtyczkami.
   Wtyczka `legal` (pytania dla prawnika) nie należy do szybkiej instalacji; dodaj ją, gdy jest potrzebna: `claude plugin install legal@zavisha --scope local`. Tak samo `release` (jedno wydanie na produkcję): `claude plugin install release@zavisha --scope local`.
   Bez `--scope local` wtyczki instalują się dla wszystkich Twoich projektów; i tak działają tylko w projektach zainicjowanych przez `/zavisha:init`. Plugin `prototype` warto instalować dla projektu (`--scope local` albo `--scope project`), żeby jego polecenia pojawiały się tylko tam, gdzie pokazujesz klientom prototypy.
2. **Otwórz nową sesję** w tym samym folderze, żeby Claude Code wczytał wtyczki (jeśli po wpisaniu `/` nie widać `/zavisha:…`, uruchom aplikację ponownie).
3. **Uruchom `/zavisha:doctor`**, żeby zobaczyć, czego brakuje, a potem **`/zavisha:init`**, żeby przygotować projekt. We wspólnym repozytorium `/zavisha:init` pyta, czy cały zespół ma dostać Zavishę; po „tak” Claude Code zaproponuje wtyczki każdemu, kto otworzy repozytorium, więc pozostali pomijają krok 1.

**Aktualizacje:** poproś Claude'a o aktualizację Zavishy albo uruchom `claude plugin marketplace update zavisha`, a potem `claude plugin update <nazwa>@zavisha` dla każdej wtyczki. Zawsze dostajesz to, co jest na `main`.

## Instalacja z klonu repozytorium (Windows)

```powershell
git clone https://github.com/arturfurmanczyk/zavisha.git zavisha
cd zavisha
pwsh -File scripts/install.ps1
```

Jeśli polityka wykonywania PowerShella blokuje skrypt, uruchom go tak jak wyżej (`pwsh -File`) albo użyj `powershell -ExecutionPolicy Bypass -File scripts/install.ps1`.

Skrypt instaluje osiem wtyczek, także `diagram`, `prototype` i `estimate`, ale nie `legal` ani `release` (dodasz je poleceniami `claude plugin install legal@zavisha` i `claude plugin install release@zavisha`); uruchom `/diagram:setup` (albo `/zavisha:init`, który go proponuje), żeby wybrać ustawienie obrazów, a do tego czasu `/zavisha:doctor` pokazuje wiersz `doctor.diagram.pictures` jako `unverified`. `scripts/update.ps1` aktualizuje tylko zainstalowane wtyczki i pomija `diagram`, gdy go nie ma.

### Zakresy instalacji

Marketplace dodajesz raz, na poziomie użytkownika. Każdy plugin (`zavisha`, `analyst`, `architect`, `publish`, `privacy`, `diagram`, `prototype`, `estimate`) możesz zainstalować w jednym z trzech zakresów; polecenie uruchom w katalogu projektu:

| Zakres | Polecenie | Dla kogo |
| --- | --- | --- |
| `user` (domyślny) | `claude plugin install zavisha@zavisha` | dla Ciebie, we wszystkich projektach |
| `project` | `claude plugin install zavisha@zavisha --scope project` | dla całego zespołu (zapis w `.claude/settings.json` projektu) |
| `local` | `claude plugin install zavisha@zavisha --scope local` | tylko dla Ciebie i tylko w tym projekcie |

Nawet przy instalacji w zakresie użytkownika hooki działają tylko w projektach zainicjowanych przez `/zavisha:init`. Możesz też włączyć pluginy tylko w wybranych projektach: uruchom w każdym z nich `claude plugin enable <nazwa>@zavisha --scope local` (na przykład `claude plugin enable zavisha@zavisha --scope local`).

### Wyłączenie Zavishy w projekcie

Gdy projekt jest zainicjowany, hooki zapisują to także w lokalnej konfiguracji git repozytorium (`zavisha.initialised = true`), więc strażnicy działają dalej, nawet jeśli ktoś usunie `.zavisha/config.yml` i zatwierdzi to usunięcie w commicie. Agent nie może usunąć żadnego z tych znaczników. Aby wyłączyć Zavishę w projekcie, zrób obie rzeczy sam: usuń `.zavisha/config.yml` (i zatwierdź to w commicie; gałąź, która nadal ma ten plik, utrzymuje projekt w zakresie), a potem uruchom `git config --local --unset zavisha.initialised`.

`scripts/install.ps1` przyjmuje ten sam wybór jako `-Scope user|project|local` (dla dwóch ostatnich z `-ProjectDir`). We wspólnym repozytorium `/zavisha:init` pyta, czy cały zespół ma dostać Zavishę; po „tak” dopisuje marketplace i wtyczki do `.claude/settings.json` projektu (te same wpisy co `--scope project`), widoczne w podglądzie, więc Claude Code zaproponuje je każdemu, kto otworzy repozytorium. Nigdy nie uruchamia `claude plugin install`.

## Szybki start w projekcie

Otwórz projekt w Claude Code, przy czystym drzewie roboczym, i po kolei:

1. `/zavisha:init` zbada projekt, zada najwyżej 5 pytań (każde z odpowiedzią domyślną, pierwsze zawsze o język: rozmowy i treści), pokaże podgląd i po Twoim „tak” zapisze `.zavisha/config.yml`, szkielet `knowledge/`, oznaczony blok w `CLAUDE.md`, reguły w `.claude/settings.json` oraz szkice agentów projektu w `.claude/agents/`. Nigdy nie pisze na `main` ani `master`: gdy projekt jest na jednej z nich, zapis najpierw tworzy gałąź `zavisha/init`. Blokują go tylko niezapisane zmiany w plikach, które init zapisuje; pozostałe Twoje pliki są wymienione i zostają nietknięte. Nie nadpisuje Twoich treści.
2. `/zavisha:start` przyjmuje zmianę. To, czy rozwiązanie jest sprawdzone, i znalezione sygnały wyznaczają sposób pracy: `team`, `explore` (sprawdzenie pomysłu) albo `full` — każdy sygnał inny niż `not-applicable` oznacza `full`. Odpowiedź „Nie wiem” sama nie zmienia sposobu na pełny; zostawia obszar jako `cannot tell`, do rozstrzygnięcia przed końcem etapu specify. Pozostanie przy lżejszym sposobie to Twoja decyzja (`Way kept:`). Powstaje wpis zmiany w `.zavisha/changes/`, a polecenie prowadzi przez etapy (explore, specify, plan, build, review) i zapisuje, jaki model pracował na którym.
3. `/zavisha:gate <plik>` uruchamia bramkę jakości na pliku wiedzy lub zmianie specyfikacji: kontrole deterministyczne (B1), przegląd modelem (B2) na ścieżce pełnej oraz porównanie z zatwierdzonym słownikiem i regułami (B3). Popraw to, co zgłosi, i uruchom ponownie. Bramka raportuje też `flags.register`, `flags.open`, `flags.coverage`, `flags.way` i `flags.unassigned`.
4. `approve`: robisz to wyłącznie Ty, kliknięciem. Zmienia szkic w `approved`.
   - `/zavisha:approve` pyta o Twoje imię i nazwisko, a potem zadaje po jednym pytaniu na plik („Zatwierdź <ścieżka>” lub „Approve <path>”). Zatwierdzeniem jest Twoje kliknięcie tej opcji.
   - Hak ochronny pozwala uruchomić skrypt zatwierdzania tylko zaraz po tym kliknięciu, co sprawdza w zapisie sesji. Każde kliknięcie działa raz, więc kolejne zatwierdzenie wymaga nowego kliknięcia.
   - Wariant awaryjny: gdy przepływ z kliknięciem nie jest dostępny, `/zavisha:approve` pokaże jedną gotową linię polecenia z przyciskiem Run.

Warsztat sam nigdy nie ustawia `status: approved`. Hak ochronny blokuje agentowi edycję zatwierdzonych plików oraz polecenia powłoki, które wymieniają skrypt lub moduł zatwierdzania, chyba że następują po Twoim kliknięciu; to sprawdzenie „na ile się da”, a nie bariera bezpieczeństwa.

## Które polecenie kiedy

| Chcę... | Polecenie |
| --- | --- |
| Przygotować Zavisha w projekcie | `/zavisha:init` |
| Przyjąć zmianę i wybrać sposób pracy | `/zavisha:start` |
| Sprawdzić ryzykowny pomysł jednorazowym prototypem | `/zavisha:prototype` |
| Odczytać wygląd klienta z jego strony lub plików do prototypu | `/prototype:brand` |
| Naszkicować ekran dla klienta jako makietę niskiej wierności | `/prototype:mockup` |
| Zbudować klikalny, jednorazowy prototyp dla klienta | `/prototype:build` |
| Pokazać prototyp w demo na tym komputerze albo opublikować go za hasłem i zdjąć | `/prototype:share` |
| Zamienić notatki z demo w ustalenia z cytatami dla skilli analityka | `/prototype:debrief` |
| Oszacować pracochłonność jako pozycje prac z godzinami według ról, potwierdzonymi przez osobę | `/estimate:effort` |
| Napisać wewnętrzny dokument decyzyjny (uzasadnienie kosztów) i wyeksportować go do Worda i Excela | `/estimate:cost-case` |
| Zapisać uwagi do wyceny i otworzyć nową rundę z wyliczoną różnicą | `/estimate:revise` |
| Wycenić wykonaną pracę z historii git i plików, z godzinami według specjalizacji potwierdzonymi przez osobę | `/estimate:past-work` |
| Zapisać godziny przepracowane w miesiącu względem puli i zobaczyć, ile zostało | `/estimate:hours` |
| Przygotować raport przepracowanych godzin do faktury (Word i Excel), gdy okres jest zamknięty | `/estimate:work-report` |
| Zebrać stawki rynkowe ze źródłami i przyjąć te, które wybierzesz | `/estimate:market-rates` |
| Poprosić kilka firm o wycenę prac: zapytanie w Wordzie i formularz w Excelu | `/estimate:rfp` |
| Porównać oferty firm, zobaczyć każdą lukę i przygotować pytania do każdej firmy | `/estimate:compare-offers` |
| Przygotować ofertę dla klienta z zatwierdzonej wyceny (Word) i prywatny skoroszyt z ceną | `/estimate:offer` |
| Sprawdzić artefakt przed zatwierdzeniem | `/zavisha:gate` |
| Sprawdzić, co może być problemem prawnym, i ułożyć pytania do prawnika | `/legal:review` |
| Przygotować pakiet dla prawnika (Word) i odnotować wysłanie | `/legal:brief` |
| Zapisać odpowiedź prawnika, pisemną lub ustną | `/legal:answer` |
| Opisać raz, jak projekt się wdraża | `/release:setup` |
| Uruchomić testy całości i skany oraz zapisać plan wydania | `/release:prepare` |
| Podać wynik każdego kryterium odbioru wydania | `/release:accept` |
| Wdrożyć zatwierdzone wydanie krok po kroku albo je wycofać | `/release:ship` |
| Zobaczyć sygnały konsekwencji i niesprawdzone obszary oraz zapisać swoje decyzje | `/zavisha:flags` |
| Zobaczyć, czy każdy scenariusz ma zadanie i test | `/zavisha:trace` |
| Zatwierdzić szkic (zatwierdzasz kliknięciem) | `/zavisha:approve` |
| Zamienić dokumenty w szkice wiedzy | `/zavisha:ingest` |
| Sprawdzić bazę wiedzy pod kątem luk i sprzeczności | `/zavisha:knowledge-lint` |
| Zgłosić problem z warsztatem | `/zavisha:feedback` |
| Spisać kartę i przypadki testowe skilla | `/zavisha:skill-card` |
| Zaimportować plik PDF, Word, Excel, PowerPoint, obraz, nagranie audio lub wideo albo stronę internetową pod adresem https | `/analyst:source-import` |
| Zaplanować wywiady albo zamienić wywiad w transkrypt z ustaleniami | `/analyst:interview-plan`, `/analyst:interview-transcript` |
| Spisać interesariuszy i ich role | `/analyst:stakeholders` |
| Przejrzeć jeden wycinek istniejącego produktu, z tym, jak znana jest każda funkcja, i decyzją klienta | `/analyst:reference-review` |
| Znaleźć tematy wspólne dla wielu źródeł, z dowodami i dowodami przeciw | `/analyst:research-synthesis` |
| Zbudować słownik pojęć i reguły biznesowe | `/analyst:domain-glossary`, `/analyst:business-rules` |
| Zamodelować proces (z plikiem BPMN) i go opisać | `/analyst:process-model`, `/analyst:process-card` |
| Napisać historyjki użytkownika z kryteriami akceptacji | `/analyst:user-stories` |
| Zebrać wymagania funkcjonalne i pozafunkcjonalne | `/analyst:requirements-spec` |
| Przejrzeć artefakt analizy na tle zatwierdzonej wiedzy | `/analyst:artifact-review` |
| Zanonimizować plik tekstowy z `raw/` | `/privacy:anonymize` |
| Sprawdzić stan instalacji (narzędzia, silnik, sędzia, Ollama, dryf) | `/zavisha:doctor` |
| Obejrzeć i zastosować nowsze szablony warsztatu w projekcie | `/zavisha:upgrade` |
| Zatrzymać wrażliwe materiały na tym komputerze (sędzia lokalny, tryb hybrydowy, sesja lokalna) | `/zavisha:local-mode` |
| Opisać obecną architekturę i jej dług techniczny | `/architect:as-is-architecture`, `/architect:tech-debt` |
| Naszkicować koncepcję rozwiązania, zapisać decyzję, opisać interfejs | `/architect:solution-concept`, `/architect:adr`, `/architect:interface-spec` |
| Sprawdzić, czego dotyka zmiana | `/architect:impact-analysis` |
| Narysować diagram przepływu danych lub kontekstu ze źródłami (widok biznesowy i techniczny, pliki Mermaid i draw.io) albo szybki szkic roboczy | `/diagram:draw`, `/diagram:sketch` |
| Wprowadzić ręczne poprawki diagramu z powrotem do tabel albo zamienić szkic w diagram ze źródłami | `/diagram:import`, `/diagram:promote` |
| Włączyć obrazy (PNG, SVG) diagramów i wybrać, jak ściśle sprawdzane są sekcje diagramów w skillach | `/diagram:setup` |
| Opublikować zatwierdzone historyjki i wymagania w ClickUp lub Jirze | `/publish:publish` |
| Wciągnąć zmianę zrobioną w trackerze jako nowe źródło | `/publish:tracker-import` |

`/zavisha:feedback` zapisuje uwagi lokalnie. Dopiero wysyłka (krok `export --send` skryptu uwag, który skill uruchamia za Ciebie) zakłada publiczne zgłoszenie (issue) w `arturfurmanczyk/zavisha` z Twojego własnego konta GitHub i działa tylko po Twoim wyraźnym „tak”. Możesz też wkleić obejrzany eksport do zgłoszenia samodzielnie albo go nie wysyłać.

## Łańcuch analizy (discovery chain)

Skille `analyst` tworzą łańcuch; każdy krok czyta szkice poprzednich i zapisuje nowy szkic w `knowledge/` (artefakty analizy w `knowledge/analysis/`):

1. `/analyst:source-import`: dokumenty i nagrania, które włożysz do katalogu surowych plików, zamieniają się w tekst w `sources/`.
2. `/analyst:interview-plan`: cele, uczestnicy i pytania do wywiadu, także do jednej sesji `SES-` (wywiadu lub wywiadu grupowego) z `/analyst:gaps`.
3. `/analyst:interview-transcript`: transkrypt z ustaleniami, na podstawie źródła.
4. `/analyst:stakeholders`: osoby i role, z macierzą RACI.
5. `/analyst:research-synthesis`: tematy `THM-` wspólne dla rundy źródeł (wywiady, dokumenty, nagrania, dane, obrazy), każdy z szerokością według rodzaju źródła, dosłownymi dowodami i dowodami przeciw.
6. `/analyst:problem-frame`: problemy `PROB-` z tym, kogo dotyczą, ich kosztem i dowodami, oraz wpisy `GOAL-` w `knowledge/product.md`, które je wskazują.
7. `/analyst:gaps`: luki `GAP-`, czyli wszystko, czego analiza jeszcze nie wie (niepotwierdzone przekonania stojące za celami, odpowiedzi domyślne, otwarte pytania, tematy z jednego źródła, nieprecyzyjne wypowiedzi), każda z tym, kto może ją zamknąć i jak, pogrupowane w proponowane sesje `SES-` (wywiady, wywiady grupowe lub warsztaty).
8. `/analyst:domain-glossary`: wpisy `TERM-` w `knowledge/domain.md`.
9. `/analyst:business-rules`: wpisy `RULE-` w `knowledge/domain.md`.
10. `/analyst:process-model`: przebieg procesu z plikiem BPMN.
11. `/analyst:process-card`: wyzwalacz, wejścia i wyjścia, wyjątki, wskaźniki.
12. `/analyst:user-stories`: historyjki z kryteriami akceptacji.
13. `/analyst:requirements-spec`: wymagania funkcjonalne i pozafunkcjonalne.
14. `/analyst:artifact-review`: zapisane porównanie z zatwierdzoną wiedzą (B3).
15. `/zavisha:gate`: kontrole deterministyczne.
16. `approve`: wyłącznie Ty.

`/analyst:reference-review` używa się przed wywiadem i ponownie po nim, gdy klient wskazuje istniejący produkt.

Każde twierdzenie wskazuje źródło (`S-004#page-2`, a dla nagrania `S-004@00:03:12`, z krótkim cytatem). Wiersz bez źródła ma oznaczenie `ASSUMPTION`. Cały łańcuch zadaje najwyżej 5 pytań, każde z odpowiedzią domyślną; przy `question_mode: defaults` nie pyta wcale, a każda przyjęta odpowiedź trafia do `knowledge/analysis/assumptions.md`. Skille zapisują wyłącznie szkice i za fakt uznają tylko pliki ze `status: approved`. Nowy łańcuch ze świeżym limitem 5 pytań (na przykład dla nowego tematu) zaczynasz poleceniem `chain.py new` z folderu `scripts/` pluginu analyst (`uv run --script <plugin analyst>/scripts/chain.py new`), uruchomionym w katalogu projektu.

### Nagrania

Pliki audio (MP3, WAV, M4A, OGG, FLAC) i wideo (MP4, MOV, MKV, WEBM) są zamieniane na tekst na Twoim komputerze za pomocą Whisper (faster-whisper); nagranie nigdy go nie opuszcza. Model pobiera się dopiero po Twojej zgodzie na konkretny model i rozmiar, jednorazowo. Nie ma rozpoznawania mówców: oznaczasz ich w `/analyst:interview-transcript`. Klatki ze slajdami z wideo to obrazy i wymagają Twojego potwierdzenia jak każdy obraz. Na niektórych komputerach z Windows kontrola aplikacji blokuje bibliotekę rozpoznawania mowy; import zgłasza wtedy `unverified` i zostawia plik na miejscu, a rozwiązaniem zastępczym jest WSL lub Linux.

## Wybór silnika specyfikacji

Silnik, który trzyma specyfikacje zmiany, ustawia `spec_engine` w `.zavisha/config.yml`: OpenSpec (`openspec`, domyślny) albo Spec Kit (`speckit`). `/zavisha:init` proponuje Spec Kit, gdy projekt ma już katalog `.specify/` i nie ma `openspec/`; gdy są oba, pyta, którego użyć. Repozytorium używa jednego z nich, nigdy obu: `doctor` zgłasza repozytorium z obydwoma drzewami. Adaptery są przypięte do OpenSpec 2.3.0 i Spec Kit `v1.4.8`. Zavisha nie instaluje żadnego z tych narzędzi; gdy brakuje któregoś, etap specify kończy się notą, a `/zavisha:doctor` wypisuje polecenie instalacji do uruchomienia przez Ciebie. `doctor` kończy się kodem 1, dopóki brakuje wymaganego narzędzia, na przykład wybranego silnika: uruchom wypisane polecenie i uruchom `doctor` ponownie. CLI Spec Kit nie ma walidatora specyfikacji, więc jedynym werdyktem są własne kontrole strukturalne Zavishy, która sama łączy każde wymaganie funkcjonalne (`FR-NNN`) ze scenariuszem. Zavisha nigdy nie uruchamia poleceń zadań i implementacji żadnego z silników (`/speckit.tasks`, `/speckit.implement`, `/opsx:apply`); implementacja idzie przez Superpowers.

## Łańcuch architektury (architecture chain)

Skille `architect` zapisują szkice w `knowledge/architecture/` i za fakt uznają tylko zatwierdzoną wiedzę. Dzielą z łańcuchem analizy limit pytań (5, każde z odpowiedzią domyślną).

1. `/architect:as-is-architecture`: systemy, moduły, integracje i magazyny danych obecnego rozwiązania (`as_is_inventory.py` wypisuje, co jest w repozytorium).
2. `/architect:tech-debt`: rejestr długu z wpływem, nakładem, priorytetem i odwołaniem do kodu jako dowodem.
3. `/architect:solution-concept`: kontekst, kontenery, komponenty, diagram, atrybuty jakości i ryzyka.
4. `/architect:adr`: jedna decyzja z opcjami i skutkami (`ADR-NNN`).
5. `/architect:interface-spec`: kontrakt interfejsu, błędy i bezpieczeństwo.
6. `/architect:impact-analysis`: czego dotyka zmiana, dane i migracje oraz testy do uruchomienia.
7. `/zavisha:gate`: kontrole deterministyczne (`architect_check.py` uruchamia te same na plikach architektury).
8. `approve`: wyłącznie Ty.

Twierdzenie wskazuje źródło albo ma oznaczenie założenia; liczba (opóźnienie, koszt, SLA), której żadne źródło nie podaje, nigdy nie jest wymyślana.

### Diagramy rysowane przez skille

Sześć skilli rysuje własny diagram z tabel, które wypełnia, za każdym razem, gdy działa ich skrypt sprawdzający (`analyst_check.py`, `architect_check.py`), bez dodatkowego kroku i bez pluginu `diagram`: `/analyst:process-model` (schemat blokowy `PROC-NNN.mmd` i `PROC-NNN.drawio` obok pliku BPMN), `/analyst:business-rules` (jeden diagram stanów na obiekt), `/analyst:domain-glossary` (model domeny z nowej tabeli `relations`), `/architect:as-is-architecture` (przepływy danych z granicami zaufania, z nowych tabel `data-flows` i `boundaries`), `/architect:solution-concept` (kontenery C4, z nowych tabel `actors` i `relations`) oraz `/architect:interface-spec` (diagram sekwencji, z nowych tabel `participants` i `flow`). Każdy diagram trafia do generowanej sekcji pliku oraz do plików Mermaid i draw.io obok niego (diagramy domeny do `knowledge/domain-diagrams/`); diagram nie przechowuje żadnego własnego faktu, więc zmieniasz tabele, nigdy diagram. Poprawki zrobione w draw.io wracają do tabel przez `/diagram:import` (schemat procesu i diagram sekwencji są tylko eksportem). Ustawienie `diagrams.sections` w `.zavisha/config.yml`, o które pyta `/diagram:setup`, określa, jak ściśle jest to sprawdzane: `suggested` (domyślnie: brakujący lub nieaktualny diagram to ostrzeżenie), `required` (bramka go odrzuca) albo `off` (nic nie jest rysowane ani zgłaszane). Istniejąca koncepcja rozwiązania zachowuje ręcznie narysowany diagram, dopóki jej tabela `relations` nie ma wierszy.

## Publikacja do trackera (publish)

Plugin `publish` wysyła zatwierdzone historyjki użytkownika i wymagania do ClickUp lub Jiry. Źródłem prawdy zostaje repozytorium; tracker trzyma kopię. Plugin działa przez serwer MCP trackera, do którego jesteś zalogowany (Zavisha nie czyta ani nie zapisuje żadnego tokena API), a o każdym zapisie decyduje Python; model tylko wykonuje wywołania, które skrypt wypisze.

1. `/publish:publish` w trybie `setup` (raz na projekt): sam zakładasz w trackerze pole tekstowe `Zavisha ID` (Zavisha go nie tworzy; dopasowanie używa tylko tego pola, identyfikator nigdy nie trafia do tytułu ani komentarza, a opis przytacza go tylko jako część odwołania do źródła), potem skill zapisuje identyfikatory kontenera i pola w `.zavisha/config.yml` po podglądzie i Twoim „tak”.
2. Tryb `plan` (domyślny): skill sprawdza w trackerze każdą jednostkę i buduje plan na sucho z `plan_id`: utwórz, zaktualizuj, bez zmian, pominięte (szkic nigdy nie jest publikowany) albo element problemowy (konflikt, zablokowany, nieustalony). Nic nie jest zapisywane w trackerze.
3. Tryb `apply`: dopiero po Twoim „tak” dla dokładnie tego `plan_id`. Jeden zapis naraz; każdy jest odczytywany z powrotem i porównywany, a każdy otwiera też pytanie o zgodę z haka strażnika Zavisha, na które odpowiadasz sam. Instalacja pluginu ani połączenie z trackerem nie są zgodą.
4. Tryb `status`: co opublikowano, co jest w toku, co jest niezweryfikowane.
5. `/publish:tracker-import`: ktoś zmienił opublikowany element w trackerze. Zmiana jest czytana raz, maskowana na Twoim poziomie `privacy.level` i zapisywana jako nowe źródło, które analityk wprowadza do artefaktu. Nigdy nie jest scalana automatycznie.

Warto wiedzieć przed użyciem: plugin nigdy nie usuwa ani nie scala elementów w trackerze (hak strażnika blokuje usuwanie i scalanie) ani nie zmienia statusu, osób przypisanych, terminu, priorytetu i tagów (aktualizacja dotyka tylko nazwy, opisu i pola tożsamości); ręczna zmiana w trackerze jest zgłaszana jako konflikt i nigdy nie jest nadpisywana, z wyjątkiem zmiany zrobionej między `plan` a `apply` (przed aktualizacją nie ma ponownego odczytu); treść spoza obsługiwanego podzbioru Markdown albo ponad limit długości jest blokowana, nigdy nie wysyłana w przybliżeniu; rejestr `.zavisha/publish/ledger.json` jest zatwierdzany w repozytorium. Wyniki narzędzi trafiają do kontekstu modelu bez zmian, zanim skrypt je odczyta; `tracker-import` maskuje treść trackera, zanim agent zacznie z nią pracować. Hak strażnika uruchamia `python`, więc `python` musi być w PATH (`/zavisha:doctor` sprawdza to w wierszu `doctor.publish.guard_python`). Znane ograniczenia: brak tłumaczenia, podzbiór Markdown, brak usuwania, element usunięty w trackerze wymaga ręcznego kroku w rejestrze (zob. [CHANGELOG.md](CHANGELOG.md)) a test na żywo objął dotąd tylko ClickUp na liście testowej (tworzenie i aktualizację zadań oraz hak strażnika; Jira jeszcze nie). Przepływ opisuje [docs/development.md](docs/development.md).

## Wybór sędziego bramki

Przegląd modelem (B2) bramki działa na sędzim z `gates.judge_model`: `claude` (domyślnie), `codex` albo `ollama`. `/zavisha:init` proponuje `codex`, gdy Codex CLI jest zainstalowany, bo inna rodzina modeli daje najbardziej niezależną ocenę. Używa Twojego własnego `codex login`; Zavisha niczego nie instaluje i nie obsługuje klucza. `codex` jest niedozwolony przy `models.sensitive_tasks: local` (wysyła materiał do OpenAI). Brak CLI, logowania albo limit daje B2 `unverified`, nigdy `passed` i nigdy innego sędziego. `/zavisha:doctor` sprawdza go samym `codex login status`.

Sędzia nie znajduje za każdym razem tych samych problemów. Przy ważnym dokumencie poproś o sprawdzenie „dwa razy” (`gate.py run PATH --passes 2`): sędzia pracuje dwukrotnie, a uwagi są łączone, kosztem mniej więcej dwukrotnie dłuższego czasu i większego zużycia. W jednej małej próbie (8 sztucznych dokumentów) drugi przebieg dodał 5 prawdziwych problemów do 32 z pierwszego.

## Sygnały konsekwencji

Podczas pracy konsekwencje w pięciu obszarach (`law`, `security`, `money`, `integration`, `irreversible`) trafiają jako wiersze `FLAG-NNN` do `knowledge/analysis/flags.md`; zapisuje je wyłącznie `flags.py`. Sygnał to fakt z materiału, nigdy ocena prawna; Zavisha nie stwierdza, że zmiana jest wolna od ryzyka ani że spełnia prawo.

Statusy: `open` i `handed-over` są nierozstrzygnięte; `not-applicable`, `addressed` i `accepted` są rozstrzygnięte i ustawia je Twoje kliknięcie. Rejestr nie jest zatwierdzany.

`/zavisha:flags` pokazuje rejestr i niesprawdzone obszary oraz zapisuje Twoje decyzje. Bramka raportuje `flags.register`, `flags.open`, `flags.coverage`, `flags.way` i `flags.unassigned`.

`flags.gate` decyduje, co dzieje się przy zatwierdzaniu: `warn` (domyślnie) pozwala zatwierdzić zmianę z pokazanymi otwartymi sygnałami; `block` odmawia zatwierdzenia zmiany z otwartymi sygnałami lub niesprawdzonymi obszarami.

Kliknięcie wymusza strażnik pluginu `zavisha`; gdy zainstalowane są tylko `analyst` albo `architect`, nic go nie wymusza — tylko instrukcja skilla.

## Zapytania ofertowe i oferty

Wtyczka `estimate` obsługuje obie strony kupowania prac. Zavisha niczego nie wysyła: każdy plik czytasz i wysyłasz sam.

1. `/estimate:rfp` zamienia zatwierdzone wymagania w zapytanie w Wordzie i formularz w Excelu, takie same dla każdej firmy, bez Twoich godzin, stawek i wewnętrznych identyfikatorów.
2. `/estimate:compare-offers` czyta pliki każdej firmy z `raw/offers/`, pokazuje, czego brakuje albo co jest niejasne, przygotowuje pytania do każdej firmy i porównuje oferty w Excelu. Punkty dają ludzie; zwycięzcy nie wskazuje.
3. `/estimate:offer` przygotowuje ofertę software house'u w Wordzie z zatwierdzonej wyceny, za stałą cenę albo za przepracowane godziny, oraz prywatny skoroszyt z marżą. Stawki, rezerwę i warunki podajesz Ty.

W gicie są: zapytanie (`knowledge/rfps/`) i treść Twoich ofert bez cen (`knowledge/offers/`). Git pomija: `raw/offers/`, `.zavisha/estimate/` (oferty firm, prywatne pliki Twoich ofert, zapamiętane warunki) i `exports/estimates/` (pliki do wysłania w `to-send/`, tylko Twoje w `confidential/`). **Prywatne pliki Twoich ofert i oferty firm wymagają osobnej kopii zapasowej, bo git ich nie przechowuje.** Gdy zginie prywatny plik jednej oferty, żadnej innej oferty ani zapytania nie da się wyeksportować, dopóki go nie przywrócisz. Żeby użyć zapamiętanych warunków w innym projekcie, skopiuj tam `.zavisha/estimate/offer-terms.yml`.

Ograniczenia:

- Wyszukiwanie danych wewnętrznych w gotowym pliku nie znajdzie wszystkiego. Przeczytaj każdy plik przed wysłaniem.
- Papier firmowy z linkiem w tekście, z dołączonym szablonem albo z danymi SharePoint jest odrzucany; najlepiej działa czysty plik z nagłówkiem i stopką.
- Skany nie są czytane.
- Nie ma przeliczania walut, umowy, VAT ani opinii prawnej, nie ma PDF, a zmieniony plik Word lub Excel nie jest wczytywany z powrotem (poza formularzem wypełnionym przez firmę).
- Skille `rfp`, `compare-offers` i `offer` są ocenione i poświadczone dla wersji 0.4.0.

Foldery, pliki i pozostałe ograniczenia (po angielsku): [plugins/estimate/README.md](plugins/estimate/README.md).

## Pytania prawne

Opcjonalna wtyczka `legal` przenosi pytanie z projektu do prawnika i odpowiedź z powrotem. **Nie wydaje opinii prawnych**: analityk sygnalizuje ryzyko, ocenia je prawnik. Potrzebuje `zavisha` (strażnik kliknięć i zatwierdzanie) i `analyst` (import opinii, reguły i wymagania). Instalacja: `claude plugin install legal@zavisha --scope local`.

1. `/legal:review` czyta pomysł, zmianę albo materiał, zapisuje sygnały `law`, z każdego robi neutralne pytanie `LQ-NNN` w `knowledge/analysis/legal/<slug>.md` i cytuje jeden artykuł z oficjalnego źródła (serwis ELI Sejmu albo Urząd Publikacji UE) jako hipotezę. Bez pobrania nie podaje żadnego przepisu.
2. `/legal:brief` pisze pakiet na 1-2 strony, pyta, które informacje poufne zostawić, a które zastąpić, i po Twoim zatwierdzeniu zapisuje plik Word w `exports/legal/` (pomijany przez git). Wysyłasz go sam; Zavisha niczego nie wysyła.
3. `/legal:answer` zapisuje odpowiedź jako `LA-NNN` i regułę, która z niej wynika, a potem pyta Cię o decyzję w sprawie każdego sygnału.

Co wychodzi na zewnątrz: tylko identyfikator aktu albo kilka słów tytułu, i tylko jeśli pozwala na to `privacy.mode` (`ask` pyta przed pierwszym pobraniem, `never` nic nie pobiera). Ustawienia: `legal.extra_areas` (`id`, `look_for`) dodaje obszary, `legal.provision_max_age_days` (domyślnie 90) oznacza przepis do ponownego sprawdzenia.

Czego Zavisha nie wykrywa i nie robi:

- Nie rozstrzyga, czy coś wolno, i nie wie, które akty Cię dotyczą. Obszar bez pytania to tylko tyle, że w podanym materiale nic nie zauważył; nieprzeczytany materiał i nieobejrzane obszary wymienia osobno.
- Lista aktów dla obszarów to punkt startu, nie pełny wykaz. Orzeczeń, wytycznych urzędów i umów nie przeszukuje.
- `/legal:brief` nie przeszedł ewaluacji: w tekście, który sam pisze, może być źródło albo rola, których nikt nie podał (kolumnę „Described as” w tabeli faktów wypełnia skrypt z zapisanych źródeł). Przed wysłaniem przeczytaj całe pismo.
- Zmianę aktu widzi dopiero wtedy, gdy `/legal:review` albo `/legal:brief` sprawdzi go ponownie.
- Imion i nazwisk nie wykrywa niezawodnie, a zastąpione słowo może zostać w odmianie, której nie ma na liście. Przed wysłaniem przeczytaj cały plik Word.
- Strażnik kliknięć i kontrole czytają tekst; nie powstrzymają kogoś przed ręcznym skopiowaniem treści.

## Wydanie na produkcję

Opcjonalna wtyczka `release` prowadzi jedno wydanie, jeden commit, od gotowego kodu do produkcji: co sprawdzono, kto to odebrał, jakie kroki wykonać i jak się wycofać. Potrzebuje `zavisha` (przygotowanie projektu przez `/zavisha:init`, sygnały i zatwierdzanie), gita, uv, a do skanów programów gitleaks i osv-scanner albo Dockera z ich przypiętymi obrazami. Instalacja: `claude plugin install release@zavisha --scope local`.

1. `/release:setup` opisuje raz, jak projekt się wdraża, w pliku `.zavisha/release.yml`, na podstawie dokumentów projektu i Twoich odpowiedzi: testy całości, kroki wdrożenia, kroki wycofania, adresy kontrolne, migracje, kopia i okno serwisowe.
2. `/release:prepare` zbiera zmiany od ostatniego wydania, uruchamia testy całości, skan sekretów i skan zależności i zapisuje plan `knowledge/releases/REL-NNN.md`.
3. `/release:accept` prowadzi przez kryteria odbioru na aplikacji działającej lokalnie albo na środowisku testowym, po jednym. Potem zatwierdzasz plan przez `/zavisha:approve`.
4. `/release:ship` podaje kroki zatwierdzonego planu po jednym, zapisuje, jak poszły, odczytuje adresy kontrolne, przy błędzie pokazuje kroki wycofania i zamyka wydanie.

Wtyczka uruchamia testy i skany, zapisuje plan i dziennik oraz sprawdza, czy commit i opis wdrożenia są tymi zatwierdzonymi. Ty podajesz każdy wynik odbioru i każdą decyzję o znalezisku, zatwierdzasz kliknięciem, wykonujesz każde polecenie na produkcji i decydujesz, czy się wycofać.

Co wychodzi na zewnątrz: nazwy i wersje bibliotek do publicznej bazy OSV, tylko gdy skan zależności jest włączony (`scan.dependencies: auto`). Skan sekretów niczego nie wysyła. Kontrola po wdrożeniu wysyła zapytania GET pod adresy zapisane w opisie wdrożenia. Polecenia testów są Twoje i robią to, co w nich zapisano.

Znane ograniczenia:

- Wtyczki nie wypróbowano jeszcze na prawdziwym wydaniu.
- Cztery skille spełniły próg ewaluacji, na opisanych sytuacjach i bez dostępu do powłoki. Są poświadczone dla 0.1.0.
- Każde polecenie na produkcji wykonuje człowiek. Wtyczka niczego nie wdraża.
- Testy, skany, zatwierdzenie i wdrożenie trzeba zrobić w tym samym folderze projektu, bo pełne wyniki zostają w nim, poza gitem.
- Bez gitleaks, osv-scanner albo ich obrazów Dockera skan jest pokazany jako niesprawdzony i każde wydanie wymaga Twojej decyzji w tej sprawie. Wtyczka niczego nie instaluje ani nie pobiera.
- Opis wdrożenia odrzuca niektóre programy w poleceniach testów (między innymi `git`, `ssh` i `curl`), ale nie widzi, co uruchamia sam skrypt testów.
- Wymagania i ich testy są wypisywane tylko w projekcie z OpenSpec albo Spec Kit i tylko te, które wymieniają pliki zmienione w wydaniu.
- Krok można zapisać jako pominięty z uwagą. Wraca tylko pominięta kopia: przed migracją i przed krokiem, którego nie da się cofnąć.
- Commit jest porównywany z wdrażaną gałęzią w stanie, w jakim ten komputer ostatnio ją pobrał. Gdy gałąź ma już nowszy kod, skrypt ostrzega, ale nie widzi, czy Twój krok wdraża ten commit, czy całą gałąź.
- Projekt musi być głównym folderem swojego repozytorium git.

## Praca lokalna (working locally)

Część materiałów nie może opuścić Twojego komputera. Trzy sposoby, od najłagodniejszego do najbardziej eksperymentalnego (wybierzesz je poleceniem `/zavisha:local-mode`):

1. Sędzia lokalny: ustaw `gates.judge_model: ollama` i `models.local: ollama:<model>`. Przegląd modelem (B2) bramki działa wtedy na Twojej Ollamie. Gdy konfiguracja nie może działać (brak modelu, zdalny host `http://` dla danych wrażliwych), żaden sędzia nie jest wywoływany, a wynik to `unverified`, nigdy `passed`.
2. Tryb hybrydowy (domyślny dla plików wrażliwych): narzędzie MCP `local-llm` przetwarza pliki na modelu lokalnym, a Claude widzi tylko zamaskowaną odpowiedź, z pseudonimami w miejscu identyfikatorów. Serwer MCP `local-llm` startuje z każdą sesją u użytkowników pluginu `zavisha`, a przy pierwszym starcie pobiera zależności `uv`, co może chwilę potrwać.
3. Cała sesja Claude Code na modelu lokalnym: eksperymentalna. Zgodność API Ollamy z API Anthropic działa „na ile się da” i nie jest zweryfikowana na każdym komputerze, obsługa narzędzi i jakość odpowiedzi są słabsze niż w Claude, a skille, hooki i narzędzia MCP mogą nie działać. `models.py local-session` tylko wypisuje polecenie startu; uruchamiasz je sam w nowym terminalu.

`models.py recommend` proponuje model dla Twojego sprzętu (największy pobrany model, który mieści się w pamięci, a w razie braku największy pasujący z katalogu, oznaczony jako niepobrany). Zavisha nigdy nie uruchamia `ollama pull` ani niczego nie instaluje: wypisuje polecenie, a Ty decydujesz.

Poziom prywatności `full` dodaje do reguł regex lokalne rozpoznawanie nazw własnych (GLiNER2, `fastino/gliner2-privacy-filter-PII-multi`, około 1228 MB plus torch i jego zależności), dla imion i nazwisk, organizacji i adresów. Pierwsze uruchomienie wymaga pobrania, na które zgadzasz się jednorazowo, po zobaczeniu nazwy i rozmiaru modelu; to osobna zgoda niż ta na model Whisper dla nagrań. Jakość dla tekstu po polsku jest niezweryfikowana (karta modelu nie wymienia polskiego), a reguły regex zawsze wygrywają przy nakładaniu się. Gdy modelu brak, poziom `full` kończy się wynikiem `failed` z przyczyną i nigdy po cichu nie wraca do reguł.

## Prywatność źródeł

Surowe dokumenty wkładasz do `raw/` (katalog ignorowany przez gita). Skrypty importu i anonimizacji zamieniają je w tekst w `sources/`, ze stałymi pseudonimami w rodzaju `⟦phone:abcd⟧`; mapa pseudonimów leży poza repozytorium. Agent czyta wyłącznie `sources/`. Pluginy `analyst` i `privacy` dodają ten sam hak, więc działa, gdy zainstalowany jest którykolwiek z nich; blokuje on próby odczytu `raw/` przez agenta. Dopóki istnieje `raw/`, blokowane jest też `Grep` lub `Glob` bez ścieżki (albo z katalogiem głównym projektu), bo przeszukałoby `raw/`: agent przeszukuje wtedy `sources/` albo inny katalog. Wywołania skryptów warsztatu, które wymieniają `raw/` razem z `--root` lub `--level`, są blokowane; uruchom je sam w terminalu. Hak działa „na ile się da” i nie obejmuje każdej drogi okrężnej (szczegóły w [docs/development.md](docs/development.md)), więc wrażliwe pliki trzymaj poza zasięgiem także po swojej stronie. Strony internetowe też są źródłami: imiona i nazwiska na nich nie są maskowane na poziomie prywatności `rules` (`privacy.web-names`). Nie commituj kopii cudzych stron internetowych do publicznego repozytorium.

## Ewaluacja (evaluation)

`/zavisha:skill-eval` (albo bezpośrednio `skill_eval.py`) uruchamia serię przypadków ewaluacji dla skilli warsztatu z umiejętnością i bez niej, ocenia odpowiedzi i zapisuje raport z odsetkiem zaliczeń, krytycznymi porażkami i informacją, czy skill spełnia próg wydania.

```powershell
uv run --script plugins/zavisha/scripts/skill_eval.py plan --out <folder poza repozytorium> --runs 3
uv run --script plugins/zavisha/scripts/skill_eval.py run --series <folder> --max-usd <kwota>
uv run --script plugins/zavisha/scripts/skill_eval.py grade --series <folder> --judge claude-batch --max-usd <kwota>
uv run --script plugins/zavisha/scripts/skill_eval.py report --series <folder>
uv run --script plugins/zavisha/scripts/skill_eval.py status --series <folder>
```

Dodatkowo: `native` (sprawdzenie zgodności z `claude plugin eval`, `--runs N`; potem uruchom `grade --judge claude-batch`, żeby obie strony ocenił ten sam sędzia) `local` (te same skille na lokalnym modelu Ollama) i `fork` (kopia serii, w której zapisane odpowiedzi ocenia się ponownie po zmianie przypadków; bezpłatny, odmawia, gdy zmienił się skill). `grade --judge codex` i `--judge ollama` nie kosztują pieniędzy za API; `grade --judge none` uruchamia tylko oceny deterministyczne (bez klucza, bez sieci, bez `--max-usd`).

Po serii `/zavisha:skill-release` czyta raport i podaje polecenia, które wpisujesz sam, aby poświadczyć każdy gotowy skill (z katalogu głównego repozytorium: `uv run --script plugins/zavisha/scripts/skill_attest.py attest --plugin <p> --skill <s> --report <seria>/report.json --version <wersja pluginu> --by <imię>`, gdzie wersja to ta z `plugins/<p>/.claude-plugin/plugin.json`; agenci mają zablokowany ten skrypt i zapis `attestation.yml`, tak jak zatwierdzanie); `skill_eval.py status --attestations` pokazuje aktualne i nieaktualne poświadczenia. Plugin wychodzi w swojej wersji dopiero wtedy, gdy każdy skill z przypadkami ewaluacji ma aktualne poświadczenie dla tej wersji.

Wymagania:

- Klucz API Anthropic w zmiennej środowiskowej użytkownika `ZAVISHA`. Nie ustawiaj globalnie `ANTHROPIC_API_KEY`: przełączyłoby to samego Claude Code na rozliczanie przez API. Skrypty czytają klucz tylko z `ZAVISHA` i nigdy go nie wypisują; nie wklejaj go do czatu.
- Node.js (deterministyczni graderzy używają wyrażeń regularnych JavaScript).
- Opcjonalnie Codex CLI (`codex login`) i Ollama, dla pozostałych sędziów i porównania lokalnego.

Koszt wymaga Twojej zgody: `plan` wypisuje kosztorys, a każde płatne polecenie (`run`, `grade --judge claude-batch`, `native`) odmawia startu bez `--max-usd`, czyli limitu dla całej serii. Podawaj tylko kwotę, na którą sam się zgodziłeś; zatrzymanie na limicie nigdy go nie podnosi. Wydanie skilla (1.x) pozostaje Twoją decyzją. Szczegóły: [docs/development.md](docs/development.md).

## Rozwiązywanie problemów

**Hook odrzuca każde narzędzie** (np. `PreToolUse:Read hook error` przy każdym `Read`, `Bash` czy `Edit`). Do wersji 1.2.2 hooki strażników startowały przez `uv run`, a uv kończy się kodem 2, gdy nie może uruchomić Pythona, co Claude Code czyta jako blokadę. Zaktualizuj wtyczki do 1.2.3 lub nowszej (`scripts/update.ps1` albo `claude plugin update`): strażnicy działają teraz na zwykłym `python`, a błąd startu niczego nie blokuje. Zanim zaktualizujesz, wyłącz wtyczki na czas sesji (`claude plugin disable <nazwa>@zavisha`) i usuń przyczynę opisaną niżej.

**Smart App Control w Windows blokuje Pythona z uv.** Własne buildy Pythona uv (`uv python install`, w `%APPDATA%\uv\python`) nie są podpisane, więc przy włączonym Smart App Control Windows blokuje je w każdym środowisku uv; Podgląd zdarzeń pokazuje zdarzenie Code Integrity 3033. Zavisha ostrzega o tym na starcie sesji. Rozwiązanie, jedno z dwóch:

- każ uv używać podpisanego Pythona systemowego: zainstaluj Pythona 3.11+ z python.org, ustaw zmienną środowiskową użytkownika i uruchom ponownie Claude Code:

  ```powershell
  [Environment]::SetEnvironmentVariable('UV_PYTHON_PREFERENCE', 'only-system', 'User')
  ```

- albo usuń Pythona zarządzanego przez uv: `uv python uninstall --all`.

Środowiska, które uv już zbudował na zablokowanym Pythonie, zostają przy nim: usuń `.venv` projektu (a dla skryptów uruchom `uv cache clean`), żeby uv je przebudował.

**Nie ma `python` albo otwiera się Microsoft Store.** Hooki potrzebują prawdziwego `python` w PATH. Zainstaluj Pythona 3.11+ z python.org i wyłącz alias wykonywania aplikacji `python.exe` (Ustawienia, Aplikacje, Zaawansowane ustawienia aplikacji). Dopóki brakuje `python`, hooki zgłaszają błąd, który niczego nie blokuje, i nie pilnują.

**Strażnik pisze, że nie może wczytać biblioteki.** Brakuje folderu `lib` wtyczki albo `python` jest starszy niż 3.11. Strażnik blokuje wtedy tylko polecenia zatwierdzenia, wydania i scalenia do main (strażnik zatwierdzeń) albo dostęp do `raw/` (strażnik raw), a resztę przepuszcza. Zainstaluj wtyczki ponownie i sprawdź `python --version`; `/zavisha:doctor` pokaże, czego brakuje.

## Dostosowanie do organizacji

Co ustawić, wypełnić albo zmienić, żeby warsztat pasował do tego, jak wasza organizacja prowadzi analizę i wdraża oprogramowanie: [docs/customization.pl.md](docs/customization.pl.md).

Szczegóły dla deweloperów, testy i kontrole: [docs/development.md](docs/development.md) (po angielsku). Wersja angielska: [README.md](README.md).

## Autor

Zavishę zaprojektował i zbudował Artur Furmańczyk, analityk biznesowy i architekt, z pomocą Claude Code.

- Strona: [furmanczyk.net/en](https://furmanczyk.net/en)
- LinkedIn: [artur-furmanczyk](https://www.linkedin.com/in/artur-furmanczyk/)
