# threading pozwala pobierać w tle (okno nie zamiera), urllib obsługuje HTTP.
import json
import os
import threading
import time
import urllib.error
import urllib.request

# Kolejka niedokończonych pobrań to plik JSON w katalogu domowym użytkownika.
QUEUE_FILE = os.path.join(os.path.expanduser("~"), ".nc_clone_queue.json")


# Odczytuje kolejkę; przy braku lub uszkodzeniu pliku zwraca pustą listę.
def load_queue() -> list:
    if not os.path.exists(QUEUE_FILE):
        return []
    try:
        with open(QUEUE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def save_queue(items: list):
    try:
        with open(QUEUE_FILE, "w", encoding="utf-8") as f:
            # ensure_ascii=False zachowuje polskie litery, indent=2 daje czytelne wcięcia.
            json.dump(items, f, ensure_ascii=False, indent=2)
    except OSError:
        pass


# "upsert": zaktualizuj istniejący wpis albo dodaj nowy.
def upsert_queue_entry(url: str, dest_dir: str, filename: str):
    items = load_queue()
    for entry in items:
        if entry.get("url") == url and entry.get("dest_dir") == dest_dir:
            entry["filename"] = filename
            save_queue(items)
            return
    items.append({"url": url, "dest_dir": dest_dir, "filename": filename})
    save_queue(items)


def remove_queue_entry(url: str, dest_dir: str):
    # Wyrażenie listowe: zostaw wszystkie wpisy poza usuwanym.
    items = [
        e for e in load_queue()
        if not (e.get("url") == url and e.get("dest_dir") == dest_dir)
    ]
    save_queue(items)


class DownloadTask:
    def __init__(self, url: str, dest_dir: str, filename: str = ""):
        self.url = url.strip()
        self.dest_dir = os.path.abspath(dest_dir)
        self.filename = filename or os.path.basename(self.url.split("?")[0]) or "plik.bin"
        self.dest_path = os.path.join(self.dest_dir, self.filename)
        # Dane trafiają najpierw do pliku .part, który umożliwia wznowienie.
        self.part_path = self.dest_path + ".part"
        self.downloaded = os.path.getsize(self.part_path) if os.path.exists(self.part_path) else 0
        self.resumed_from = self.downloaded
        self.total = 0
        self.speed = 0.0
        self.paused = False
        self.cancelled = False
        self.done = False
        self.error = None
        # daemon=True: wątek zakończy się razem z programem.
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        os.makedirs(self.dest_dir, exist_ok=True)
        upsert_queue_entry(self.url, self.dest_dir, self.filename)
        self._thread.start()

    def _run(self):
        session_bytes = 0
        active_time = 0.0
        try:
            headers = {"User-Agent": "NCClone/8.0"}
            existing = os.path.getsize(self.part_path) if os.path.exists(self.part_path) else 0
            if existing > 0:
                # Nagłówek Range prosi serwer tylko o brakującą część pliku.
                headers["Range"] = f"bytes={existing}-"

            req = urllib.request.Request(self.url, headers=headers)
            try:
                # Wyślij zapytanie; po 20 s bez odpowiedzi zgłoś błąd.
                resp = urllib.request.urlopen(req, timeout=20)
            except urllib.error.HTTPError as exc:
                # 416 oznacza, że nie ma już czego pobierać - plik .part jest kompletny.
                if exc.code == 416 and existing > 0:
                    os.replace(self.part_path, self.dest_path)
                    remove_queue_entry(self.url, self.dest_dir)
                    self.downloaded = existing
                    self.total = existing
                    self.done = True
                    return
                raise

            with resp:
                status = getattr(resp, "status", 200)
                content_len = int(resp.headers.get("Content-Length") or 0)
                # 206 (Partial Content): serwer wznawia, więc dopisujemy ("ab"); inaczej od nowa ("wb").
                if status == 206 and existing > 0:
                    mode = "ab"
                    self.downloaded = existing
                    self.resumed_from = existing
                    content_range = resp.headers.get("Content-Range", "")
                    if "/" in content_range and content_range.rsplit("/", 1)[1].isdigit():
                        self.total = int(content_range.rsplit("/", 1)[1])
                    else:
                        self.total = existing + content_len
                else:
                    mode = "wb"
                    self.downloaded = 0
                    self.resumed_from = 0
                    self.total = content_len

                last_tick = time.monotonic()
                with open(self.part_path, mode) as out:
                    while not self.cancelled:
                        if self.paused:
                            time.sleep(0.1)
                            last_tick = time.monotonic()
                            continue
                        # Czytamy porcjami po 64 KiB, dzięki czemu można pauzować i mierzyć postęp.
                        chunk = resp.read(65536)
                        now = time.monotonic()
                        active_time += max(0.0, now - last_tick)
                        last_tick = now
                        if not chunk:
                            break
                        out.write(chunk)
                        out.flush()
                        self.downloaded += len(chunk)
                        session_bytes += len(chunk)
                        if active_time > 0.05:
                            self.speed = session_bytes / active_time

            # Serwer mógł zerwać połączenie przed końcem: plik .part i wpis w kolejce zostają
            if not self.cancelled and self.total > 0 and self.downloaded < self.total:
                raise OSError(f"Połączenie przerwane ({self.downloaded} z {self.total} B)")

            if not self.cancelled:
                # Gotowy plik .part otrzymuje docelową nazwę.
                os.replace(self.part_path, self.dest_path)
                remove_queue_entry(self.url, self.dest_dir)
            self.done = True
        except Exception as exc:
            self.error = str(exc)
            self.done = True
