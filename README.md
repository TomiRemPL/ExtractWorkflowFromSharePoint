# ExtractWorkflowFromSharePoint

Narzędzie wspierające migrację workflow Nintex ze środowiska SharePoint 2019 do Oracle APEX. Program:

1. **pobiera** z witryny SharePoint metadane list, kolumny witryny i definicje workflow Nintex (`.nwf`),
2. **analizuje** workflow i generuje raporty Markdown z diagramami Mermaid,
3. **przygotowuje** materiały wdrożeniowe dla Oracle APEX: procedury PL/SQL `SHP_API`, pakiet dyspozytora ORDS oraz przewodnik APEX Workflow Designer,
4. **buduje** interaktywny portal HTML do przeglądania przepływów i planowania migracji.

Ekstrakcja i generowanie raportów są dostępne z wiersza poleceń oraz GUI.
GUI zawiera również odczytową mapę relacji list SharePoint.

Autor: REMBIASZ GRC Tech Solutions Tomasz Rembiasz, NIP: 8871550162
Aplikacja powstała dla Credit-Agricole Bank Polska S.A.
Wersja: 3.0

## Wymagania i instalacja

- Windows z dostępem do witryny SharePoint 2019 (dla ekstrakcji; uwierzytelnienie Windows SSO/SSPI lub NTLM),
- Python 3.14 oraz menedżer [`uv`](https://docs.astral.sh/uv/).

Instalacja zależności (tworzy `.venv` na podstawie `pyproject.toml` i `uv.lock`):

```powershell
uv sync
```

Wszystkie polecenia poniżej uruchamiaj z katalogu głównego repozytorium.

## Tryb graficzny (GUI)

### Web GUI (NiceGUI — zalecane)

```powershell
uv run python main_web.py --show
```

Opcja `--port <numer>` pozwala zmienić port serwera HTTP (domyślnie `8080`, lub zmienna `DORA_WEB_PORT`).

Web GUI udostępnia wszystkie moduły w przeglądarce w zwartym układzie (tabele z listami i polami wyświetlają domyślnie wszystkie wiersze bez stronicowania). W sekcji **3. Automatyzacje** zawiera m.in. podstronę **Pobieranie danych**:

- **Eksport danych offline (LEFT JOIN po relacjach Lookup)** z wyborem formatu pliku wynikowego:
  - **Excel (`.xlsx`)** *(domyślny)* — poprawnie przechowuje pola wielowierszowe (znaki nowej linii wewnątrz komórek), ustawia zawijanie tekstu, zamrożony nagłówek i autofiltr; komórki przekraczające limit Excela (32 767 znaków) są bezpiecznie przycinane z ostrzeżeniem.
  - **Parquet (`.parquet`)** — format kolumnowy (kompresja `snappy`) dla dużych zbiorów danych oraz pól tekstowych dłuższych niż 32 767 znaków, gotowy do bezpośredniego wczytania w Power BI.
  - **CSV (`.csv`)** — z wyborem separatora (`;`, `,`, `\t`) oraz kodowania (`UTF-8 z BOM`, `UTF-8`, `Windows-1250`).
- **Zapisywanie i wczytywanie konfiguracji** (**Zapisz konfigurację** / **Wczytaj konfigurację**) — zapisuje wybraną listę główną, zestaw pól, format pliku, ustawienia CSV i limit podglądu do plików JSON w `config/data_export_presets/`, dzięki czemu powtarzalne zrzuty danych nie wymagają ponownego wybierania pól.

### Klasyczne GUI (Tkinter) — uruchomienie

```powershell
uv run python tools\gui.py
```

Alternatywnie dwuklik na [run_gui.bat](run_gui.bat) — uruchamia GUI bez okna konsoli, korzystając z `.venv\Scripts\pythonw.exe` (jeśli `.venv` nie istnieje, używa systemowego `pythonw`). Przed pierwszym użyciem wykonaj `uv sync`.

Każde uruchomienie GUI zapisuje pełny log do `logs\dora_gui_RRRRMMDD_GGMMSS.log`. Plik zawiera komunikaty okna, rekordy `logging` ekstraktora i dialogów, wyjście generatora raportów (stdout/stderr) oraz tracebacki błędów. Katalog `logs/` jest wyłączony z gita, bo log może zawierać adresy i dane z SharePoint.
### Budowa okna

- **Nagłówek** z tytułem aplikacji i przyciskiem **O aplikacji** (autor, przeznaczenie, wersja).
- **Zakładka „1. Ekstrakcja z SharePoint”** — pobieranie danych z witryny.
- **Zakładka „2. Generowanie raportów i portalu”** — generowanie raportów, pakietu PL/SQL i portalu HTML.
- **Zakładka „3. Automatyzacje”** — mapa relacji offline i prototyp graficznego projektanta.
- **Dziennik zdarzeń** — logi operacji w czasie rzeczywistym.
- **Pasek stanu** — bieżący status i wskaźnik postępu.

Operacje działają w tle, więc okno pozostaje responsywne; przycisk uruchomionej operacji jest zablokowany do jej zakończenia. Błędy są pokazywane w oknie komunikatu i w dzienniku.

### Krok 1 — ekstrakcja z SharePoint

1. W polu **Adres URL witryny SharePoint** wpisz adres witryny (np. `https://sp.domena.local/sites/dora`).
2. **Katalog docelowy**: pozostaw zaznaczone **Automatycznie numeruj (DaneZeSkryptu_nnn)**, aby utworzyć kolejny katalog `DaneZeSkryptu_001`, `DaneZeSkryptu_002`, … albo odznacz opcję i wpisz własną nazwę katalogu (względem katalogu repozytorium).
3. Opcje:
   - **Pobierz dane list (20_dane_*.json)** — dodatkowo eksportuje wiersze list (dane biznesowe; domyślnie wyłączone),
   - **Ignoruj certyfikat SSL (--insecure)** — tylko dla środowisk z certyfikatem niezaufanym.
4. Kliknij **Rozpocznij pobieranie z SharePoint**. GUI uwierzytelnia się bieżącym kontem Windows (SSO/SSPI).
5. Po sukcesie zakładka 2 zostanie automatycznie uzupełniona: katalog wejściowy `DaneZeSkryptu_nnn` i wyjściowy `out_nnn`.

Logowanie innym kontem (NTLM) jest dostępne tylko w [wierszu poleceń](#ekstrakcja-z-sharepoint).

### Krok 2 — generowanie raportów i portalu

1. **Katalog z danymi (.nwf i JSON)** — katalog z eksportem (np. `DaneZeSkryptu_002`); przycisk **Przeglądaj...** pozwala go wskazać. Po wyborze katalogu z sufiksem `_nnn` katalog wyjściowy ustawia się automatycznie na `out_nnn`.
2. **Katalog wyjściowy raportów** — katalog na wyniki (np. `out_002`).
3. Kliknij **Generuj raporty i portal HTML**.
4. **Otwórz portal w przeglądarce** — otwiera `workflow-migration-manual.html` z katalogu wyjściowego.
5. **Otwórz katalog w Eksploratorze** — otwiera katalog wyjściowy z raportami.

Przy starcie GUI automatycznie podpowiada najnowszy istniejący katalog `DaneZeSkryptu*` i odpowiadający mu katalog `out*`.

### Krok 3 — mapa relacji offline

1. Wskaż katalog eksportu zawierający `extraction_manifest.json` i pliki `10_lista_*.json`,
   następnie wybierz **Wczytaj**. Pliki `20_dane_*.json` są potrzebne do statystyk i przykładów
   elementów; ich brak jest wyświetlany osobno od pustej listy.
2. Na liście po lewej wybierz listy do pokazania; Ctrl pozwala wybrać kilka. Kliknij węzeł
   lub numer relacji na mapie, aby zobaczyć pola, statystyki i przykładowe powiązania.
   Opcja **Pokaż listy docelowe poza wyborem** rozwija wychodzące relacje do innych list.
3. Wybierz dwie listy i użyj **Pokaż ścieżki**, aby zobaczyć skierowane ścieżki Lookup
   (maksymalnie sześć relacji). Wybierz **Problemy odczytu**, aby sprawdzić ostrzeżenia.
4. Aby porównać bezpośrednią relację z drogą przez trzecią listę, wybierz co najmniej trzy
   listy i kliknij **Porównaj ścieżki**. W oknie wybierz znalezioną parę ścieżek i kliknij
   **Porównaj**. Wynik pokazuje liczniki i pierwsze 200 wierszy z identyfikatorami, w tym
   puste wartości, różnice i brakujące dane. Przykład: cel kontroli R0011 bezpośrednio
   oraz przez mechanizm S0015.

Widoki SharePoint, w tym ich filtry CAML, są pokazane w szczegółach listy, ale **nie filtrują**
mapy ani statystyk: analizowane są dane całych list dostępne w eksporcie. Eksport jest
historyczny i jego kompletność nie jest potwierdzona. Brakująca definicja, dane lub
docelowa lista nie są traktowane jako puste. Ta zakładka nie łączy się z SharePoint
i nie wykonuje aktualizacji. Porównanie jest orientacyjne, nie stanowi propozycji zapisu
ani zatwierdzonej reguły biznesowej; rozbieżności nie muszą oznaczać błędu.

### Projektant i symulacja — prototyp offline

Po wczytaniu eksportu przełącz się na **Projektant (prototyp offline)**. Przeciągaj bloki
z palety na płótno, łącz porty, uzupełniaj właściwości w inspektorze i zapisuj definicję JSON.
Katalog podpowiada listy i pola; dostępne są m.in. warunki, odczyt Lookup i przypisania.
Przycisk **Fingerprint** ustawia witrynę i skrót schematów list użytych w grafie. Projektant
obsługuje cofanie zmian, kopiowanie węzła, przesuwanie i powiększanie mapy.

Przycisk **Symuluj offline** wymaga potwierdzenia ostrzeżenia i pokazuje propozycje
na podstawie wyeksportowanych wierszy. Eksport historyczny ma jawny status niekompletności;
symulacja oznacza wynik jako orientacyjny i nie jest podstawą zapisu. Brak zmian w eksporcie
nie dowodzi, że nie ma ich na witrynie. Widoki i filtry CAML nie są stosowane.

GUI to nadal **prototyp**, nie wykonawca workflow: oferuje osobny podgląd online GET
i lokalne zatwierdzenie, ale nie ma zapisów do SharePoint. Nie obsługuje bloku iteracji po powiązanych elementach, a walidacja
grafu nie potwierdza pełnej zgodności typów i uprawnień witryny. Można zapisać tylko
strukturalnie poprawną definicję. Fingerprint list użytych w grafie wykrywa zmianę
eksportowanego schematu, ale nie potwierdza jego kompletności ani aktualności. Nie umieszczaj
poufnych danych w literałach definicji przeznaczonej do udostępnienia.

## Wiersz poleceń (CLI)

### Automatyzacje — świeży podgląd online, tylko GET

Odczyt online jest dostępny osobno od GUI przez
[`tools/sp_automation/preview_cli.py`](tools/sp_automation/preview_cli.py).
Uruchamiaj go dopiero po uzgodnieniu witryny i zakresu odczytu. Używa bieżącego
konta Windows SSO, proxy `http://127.0.0.1:3001` i sprawdzania certyfikatu TLS.
Nie obsługuje wyłączania TLS, przekierowań ani zapisów do SharePoint.

Zapisz graf z projektanta w lokalnym katalogu poza Git. Przykład (polecenia łączą się
z witryną wskazaną w grafie; nie są testem offline):

```powershell
New-Item -ItemType Directory -Path out_automation -Force
# Najpierw zapisz definicję z projektanta jako out_automation\regula.json.
uv run python -m tools.sp_automation.preview_cli refresh-schema --graph out_automation\regula.json --output out_automation\regula_online.json
uv run python -m tools.sp_automation.preview_cli preview --graph out_automation\regula_online.json --output out_automation\podglad.json --journal out_automation\journal.sqlite
# Jawne zatwierdzenie: ponowny odczyt GET, porównanie z podglądem i wpisanie frazy "ZATWIERDZAM <run_id>".
uv run python -m tools.sp_automation.preview_cli approve --graph out_automation\regula_online.json --journal out_automation\journal.sqlite --run-id <run_id>
```

Odświeżenie schematu tworzy **nową definicję**, nie akceptuje zmian. Podgląd ponownie
odczytuje schemat i blokuje się przy zmianie fingerprintu. Pobiera tylko listy użyte
przez graf, zależności przypisywanego Lookup i wymagane kolumny danych. Odczytuje całe
te listy, również przy zakresie źródłowym `ids`, aby zachować relacje odwrotne i do tej
samej listy; zakres wykonania symulacji nadal wynika z grafu. Obsługiwane zakresy to
`all`, `ids` oraz `{"type": "view", "view_id": "<GUID>"}`. Zakres widoku jest
pobierany świeżo z serwera, a jego filtr `<Where>` oceniany lokalnie wyłącznie dla
zweryfikowanego podzbioru CAML (`And/Or`, `Eq/Neq/Lt/Leq/Gt/Geq`, `In`, `IsNull/IsNotNull`
na polach Text/Choice/Number/Currency/Boolean/ID i Lookup z `LookupId="TRUE"`). Daty,
`<Today/>`, `<UserID/>`, `Contains`, porównanie tekstu Lookup, widoki niestronicowane,
listy z folderami, wynik zależny od wielkości liter lub niejednoznaczny NULL blokują
odczyt. Symulacja offline odrzuca zakres widoku.

Dziennik SQLite (`--journal`) jest tylko do dopisywania (UPDATE/DELETE i zastępowanie
istniejących wpisów przez REPLACE blokowane wyzwalaczami). Nowe wpisy zachowują diagnostykę
zasobów, w tym liczbę stron i zakończenie stronicowania, razem z dokładnymi ETag.
`approve` wymaga odczytu rozpoczętego po utworzeniu podglądu, z poprawnymi czasami i strefą
czasową; nie przyjmuje ponownie pierwotnej migawki. Zapisuje zgodę jedynie dla podglądu, który po świeżym odczycie
ma identyczny graf, dane, zakres i ETag; **nie wykonuje zapisu do SharePoint**
(`write_available=False`). To samo jest dostępne w GUI: przycisk projektanta
„Podgląd online (GET)” → „Zapisz w dzienniku” → „Zatwierdź (ponowny odczyt GET)...”,
z dziennikiem w `out_automation\journal.sqlite`.

Wynik zawiera identyfikatory witryny/web, czasy odczytu, statusy zasobów, zakończenie
stronicowania, dokładne ETag, definicję i niezmienny podgląd propozycji z hashami.
Błąd strony, limit odczytu, brak ETag/pola, duplikat ID lub niezgodny `ItemCount`
blokują cały wynik; CLI usuwa swój niedokończony plik. Nie nadpisuje istniejących plików.
Kompletność stronicowania **nie oznacza transakcyjnej spójności** ani potwierdzenia
uprawnień do zapisu. Wynik zawiera dane biznesowe: trzymaj go poza Git, np. w ignorowanym
`out_automation`, i usuń zgodnie z uzgodnioną retencją. Nie publikuj podglądu.

Zapisy są niedostępne. Test na serwerze, osobny podgląd, jawna akceptacja oraz bezpieczna
witryna testowa są wymagane przed etapem wykonawczym.

### Ekstrakcja z SharePoint

```powershell
# Windows SSO, automatyczny katalog DaneZeSkryptu_nnn
uv run python tools\sp_extractor\cli.py https://sp.domena.local/sites/dora

# NTLM, własny katalog, z danymi list
uv run python tools\sp_extractor\cli.py --url https://sp.domena.local/sites/dora -u login -p haslo -d DOMENA -o DaneZeSkryptu_test --include-data
```

| Opcja | Znaczenie |
|---|---|
| `URL` / `--url` | adres witryny SharePoint (wymagany) |
| `-o`, `--output` | katalog docelowy; domyślnie kolejny `DaneZeSkryptu_nnn` |
| `--base-dir` | katalog, w którym szukane są istniejące `DaneZeSkryptu_nnn` (domyślnie `.`) |
| `-u`, `-p`, `-d` | login, hasło i domena NTLM; bez nich używane jest Windows SSO/SSPI |
| `--include-data` | eksport wierszy list (`20_dane_*.json`) z ETagami (`21_etagi_*.json`) i kontrolą kompletności |
| `--include-permissions` | zarezerwowane — eksport uprawnień `30_*` nie jest zaimplementowany, więc manifest oznacza eksport jako niekompletny |
| `--insecure` | wyłączenie weryfikacji certyfikatu SSL |
| `-v`, `--verbose` | szczegółowe logi |

`extraction_manifest.json` (wersja 2) zawiera pola `complete` i `errors[]` oraz status definicji i danych każdej listy (strony, `ItemCount` przed i po odczycie, plik ETag). Gdy eksport jest niekompletny, CLI zwraca kod 3, a GUI wyświetla ostrzeżenie zamiast komunikatu o sukcesie. Nieaktywne powiązania „(poprzednia wersja: …)” mają status `superseded` (Nintex nie eksportuje starych wersji) i nie wpływają na kompletność. Kolumna, której serwer nie potrafi zwrócić w odczycie zbiorczym, jest izolowana i czytana awaryjnie (`$expand` lub element po elemencie); ewentualne nieczytelne elementy są wymienione z ID w `errors[]`.

Hasła nie należy przekazywać w skryptach ani zapisywać w repozytorium.

### Generowanie raportów

```powershell
uv run python tools\nwf_report\generate_report.py --input DaneZeSkryptu_002 --output out_002
```

## Co powstaje

### Katalog eksportu `DaneZeSkryptu*`

| Plik | Zawartość |
|---|---|
| `00_wlasciwosci.json`, `00_kolumny_witryny.json` | właściwości i kolumny witryny |
| `10_00_wszystkie_listy.json`, `10_lista_*.json` | lista list oraz definicje i schematy pól |
| `20_dane_*.json` | wiersze list (tylko z opcją danych) |
| `21_etagi_*.json` | ETag każdego elementu `{ID: etag}` (tylko z opcją danych) |
| `*.nwf` | definicje workflow Nintex |
| `Workflow-Inventory.csv` | inwentaryzacja workflow |
| `extraction_manifest.json` | podsumowanie ekstrakcji |

Konwencje nazw są zgodne z [manualem eksportu SharePoint](manual-sharepoint-2019-dla-poczatkujacych-v3%20(1).md). Generator raportów korzysta z plików `.nwf`, `00_kolumny_witryny.json` i `10_lista_*.json`.

### Katalog wyników `out*`

- **Raport Markdown dla każdego workflow**: podstawowe informacje i listy, diagram Mermaid, kroki workflow ze szczegółami technicznymi, zmienne, pola odczytywane/zapisywane ze słownikiem `InternalName`, przewodnik Oracle APEX (*Shared Components > Workflows*: parametry, zmienne, aktywności), kompletna procedura PL/SQL oparta na `SHP_API` oraz opis integracji wyzwalacza SharePoint z ORDS.
- `index.md` — lista workflow oraz typy akcji bez dedykowanego opisu.
- `walkthrough.md` — statystyki przetwarzania, liczba akcji, źródła i statusy.
- `pkg_shp_dispatcher.sql` — pakiet PL/SQL dyspozytora ORDS kierujący wywołania do procedur workflow.
- `workflow-migration-manual.html` — interaktywny portal migracji (poniżej).

## Portal HTML

Pojedynczy plik otwierany lokalnie w przeglądarce, bez serwera. Zawiera:

1. pulpit inwentaryzacji (liczba workflow, akcji, list i pól),
2. eksplorator przepływu z diagramem Mermaid (zoom, przesuwanie, reset) i inspektorem kafelka: warunki, odczyty/zapisy pól, wskazówki i kod PL/SQL do skopiowania,
3. słownik pól i identyfikatorów technicznych (GUID list, `InternalName`, lookupy),
4. kontrakt integracyjny SharePoint (`workflow.xaml`) ↔ ORDS REST API,
5. architekturę wdrożenia w Oracle APEX i pakiet `SHP_API`,
6. przewodnik APEX Workflow Designer,
7. kryteria odbioru i checklistę wdrożenia.

W belce pod nagłówkiem znajduje się tylko wyszukiwarka (bez przycisków nawigacji sekcji). Filtruje zakładki workflow i wiersze słownika pól po nazwach, opisach akcji i `InternalName`; po wyczyszczeniu pola przywraca wszystkie wyniki. Filtr pozostaje aktywny przy zmianie workflow i motywu. W nagłówku dostępne są przełącznik trybu jasnego/ciemnego oraz okno **O aplikacji**. Diagramy Mermaid są renderowane biblioteką z CDN (wymaga dostępu do sieci); wyszukiwanie i pozostała zawartość działają offline.

## Analiza workflow Nintex

- Parsowanie plików `.nwf` — zewnętrzny XML z escapowanym wewnętrznym XML workflow.
- Analiza zagnieżdżonych akcji pod `ChildActivities/NWActionConfig`: warunki i gałęzie `Tak/Nie`, sekwencje, akcje równoległe.
- Parametry proste i złożone (m.in. `Variable`, `ListLookup`), odczyty i zapisy pól SharePoint.
- Rozwiązywanie `InternalName` na nazwy biznesowe z zachowaniem kontekstu listy (te same nazwy techniczne na różnych listach nie kolidują).
- 22 wpisy `TYPE_HANDLERS` w katalogu akcji, w tym handlery strukturalne. Typy bez dedykowanego handlera otrzymują opis awaryjny, nie przerywają generowania i są raportowane w `index.md`.
- Błąd pojedynczego pliku `.nwf` nie zatrzymuje przetwarzania pozostałych.

## Ochrona danych

Katalogi `DaneZeSkryptu*` i `out*` zawierają dane i konfigurację biznesową. Są ignorowane przez Git (`.gitignore`) i **nie mogą** być publikowane w repozytorium — nie dodawaj ich przez `git add -f`.

## Struktura projektu

```text
main_web.py                    Punkt startowy Web GUI (NiceGUI)
core/                          Warstwa usług (konfiguracja, eksport danych, automatyzacje)
ui/                            Komponenty i zakładki Web GUI (NiceGUI)
config/data_export_presets/    Zapisane konfiguracje eksportu danych (JSON)
tools/
  gui.py                       Interfejs graficzny (Tkinter)
  sp_extractor/                Ekstraktor SharePoint 2019
    cli.py                     Interfejs wiersza poleceń
    client.py                  Klient REST (SSO/SSPI, NTLM)
    extractor.py               Eksport list, kolumn, workflow i manifestu
    naming.py                  Nazwy plików i katalogi DaneZeSkryptu_nnn
    tests/
  nwf_report/                  Generator raportów i portalu
    generate_report.py         Interfejs wiersza poleceń
    nwf_parser.py              Parser podwójnie kodowanego XML .nwf
    metadata_loader.py         Metadane list i pól SharePoint
    action_catalog.py          Katalog opisów akcji Nintex
    report_builder.py          Raport Markdown, Mermaid i PL/SQL
    apex_workflow_guide.py     Przewodnik APEX Workflow Designer
    html_builder.py            Portal HTML
    app_info.py                Autor i wersja aplikacji
    tests/
run_gui.bat                    Uruchamianie GUI bez konsoli
PROJECT_CONTEXT.md             Szczegółowa dokumentacja techniczna
AGENTS.md                      Instrukcje dla agentów AI
```

## Testy i rozwój

```powershell
uv run pytest
```

Zależności dodawaj przez `uv add <pakiet>` (produkcyjne) lub `uv add --dev <pakiet>` (deweloperskie).

## Ograniczenia

- Eksport Nintex zawiera triggery SharePoint (utworzenie, zmiana elementu, uruchomienie ręczne), ale nie zawiera publicznego endpointu do wywołania z zewnątrz.
- Materiały APEX/ORDS opisują docelową warstwę integracyjną i wymagają weryfikacji w środowisku docelowym — w szczególności uwierzytelnienie Oracle APEX/ORDS do SharePoint (NTLM/Kerberos) wymaga osobnego POC.
- GUI obsługuje wyłącznie uwierzytelnienie bieżącym kontem Windows; NTLM z innym kontem jest dostępny w CLI.

## Dokumentacja

- [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md) — format `.nwf`, architektura, decyzje i otwarte tematy.
- [AGENTS.md](AGENTS.md) — zasady pracy agentów AI w repozytorium.
- [Manual SharePoint 2019](manual-sharepoint-2019-dla-poczatkujacych-v3%20(1).md) — ręczna procedura eksportu danych SharePoint.
