# Win NC Clone

Dwupanelowy menedżer plików z interfejsem okienkowym, wzorowany na programie Norton Commander i napisany w Pythonie.
Czynnie wspomagany przez AI
Projekt ma charakter **edukacyjny**: pokazuje możliwości języka Python. Kod zawiera komentarze po polsku.

![Win NC Clone - widok programu z oknem pomocy](docs/images/win_nc_clone.png)

## Funkcje
- dwa panele, sortowanie, filtrowanie i zaznaczanie wzorcem,
- kopiowanie i przenoszenie z paskiem postępu, usuwanie (także do Kosza), nowe katalogi,
- porównywanie katalogów,
- pakowanie i rozpakowywanie ZIP, tar.gz i tar.xz,
- podgląd tekstu i zawartości archiwów, prosty edytor UTF-8,
- pobieranie z adresu URL z pauzą, wznawianiem i kolejką,
- przeglądanie udziałów sieciowych (SMB), motyw jasny i ciemny.

## Wymagania
- Windows 10 lub 11 (program powstał z myślą o Windows)
- Python 3.8 lub nowszy z modułem `tkinter` (jest w standardowym instalatorze dla Windows)
- Dodatkowe pakiety nie są potrzebne

## Instalacja i uruchomienie
Pobierz projekt (**Code → Download ZIP**), rozpakuj i w jego folderze wpisz:

```bat
python nc_clone_gui.py
```

### Instalacja w Thonny (Windows)
1. Pobierz i zainstaluj [Thonny](https://thonny.org/).
2. Otwórz plik `nc_clone_gui.py`.
3. Naciśnij **F5** (Uruchom).

## Budowanie pliku EXE
Zainstaluj `pyinstaller` (**Narzędzia → Zarządzaj pakietami…**), a następnie w oknie powłoki systemowej przejdź do folderu projektu i uruchom:

```bat
cd /d "E:\win_nc_clone"
"%LOCALAPPDATA%\Programs\Thonny\python.exe" -m PyInstaller --onefile --windowed --name nc_clone nc_clone_gui.py
```

`E:\win_nc_clone` zastąp swoją ścieżką. Program powstanie w `dist\nc_clone.exe` i uruchomi się bez czarnego okna konsoli.

## Najważniejsze klawisze
| Klawisz | Działanie |
|---|---|
| F1 | pomoc |
| Tab | zmiana panelu |
| Spacja / Insert | zaznaczanie |
| F3 / F4 | podgląd / edycja |
| F5 / F6 / F7 | kopiuj / przenieś / nowy katalog |
| Delete / F8 | do Kosza / usuń trwale |
| Alt+Z / Alt+U | pakuj / rozpakuj |
| F9 / F10 | pobierz z URL / kolejka |
| Ctrl+T | motyw jasny / ciemny |
| Ctrl+Q | wyjście |

## Budowa projektu
| Plik | Zawartość |
|---|---|
| `nc_clone_gui.py` | okno główne, menu i polecenia |
| `gui_panel.py` | panel plików |
| `gui_core.py` | motywy, ustawienia, operacje na plikach, sieć |
| `downloader.py` | pobieranie w osobnym wątku |

## Uwagi
To program do nauki, więc testuj go na kopiach plików, dokładaj własne polecenia i baw się do znudzenia ;)

- Przycisk **Sieć** skanuje port 445 w lokalnej sieci i odczytuje nazwy hostów zapisane w Windows. W sieci firmowej używaj go tylko za zgodą administratora.
- Sortowanie według rozmiaru liczy rozmiar katalogów w przybliżeniu i może spowalniać program w dużych folderach.
- Przerwanie kopiowania katalogu zostawia w celu pliki skopiowane do tej pory.
- Ustawienia i kolejka są zapisywane w katalogu domowym (`.nc_clone_config.json`, `.nc_clone_queue.json`).

## Licencja
MIT - szczegóły w pliku [LICENSE](LICENSE).
