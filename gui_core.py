# Moduł z logiką niezależną od okien: ustawienia, pliki, archiwa, kopiowanie i sieć.
# ctypes pozwala wywoływać funkcje systemu Windows.
import ctypes
import errno
import json
import os
import shutil
import string
import tarfile
import tempfile
import threading
import time
import zipfile
from ctypes import wintypes
from datetime import datetime

CONFIG_FILE = os.path.join(os.path.expanduser("~"), ".nc_clone_config.json")
ARCHIVE_SUFFIXES = (".zip", ".tar.gz", ".tgz", ".tar.xz", ".txz")
VALID_SORTS = ("name", "size", "mtime")

# Motywy to słowniki kolorów zapisanych szesnastkowo (#RRGGBB).
THEMES = {
    "dark": {
        "BG_APP": "#0F172A",
        "BG_SURFACE": "#1E293B",
        "BG_PANEL": "#111827",
        "BG_ALT": "#162033",
        "BG_HEADER": "#1F2937",
        "BG_ACTIVE": "#2563EB",
        "BG_BTN": "#263246",
        "BG_BTN_HOVER": "#334155",
        "FG_MAIN": "#F1F5F9",
        "FG_MUTED": "#94A3B8",
        "FG_DIR": "#93C5FD",
        "FG_MARKED": "#FACC15",
        "BG_MARKED": "#1E293B",
        "BORDER": "#334155",
    },
    "light": {
        "BG_APP": "#E2E8F0",
        "BG_SURFACE": "#F8FAFC",
        "BG_PANEL": "#FFFFFF",
        "BG_ALT": "#F1F5F9",
        "BG_HEADER": "#E2E8F0",
        "BG_ACTIVE": "#2563EB",
        "BG_BTN": "#E2E8F0",
        "BG_BTN_HOVER": "#CBD5E1",
        "FG_MAIN": "#0F172A",
        "FG_MUTED": "#475569",
        "FG_DIR": "#1D4ED8",
        "FG_MARKED": "#B45309",
        "BG_MARKED": "#FEF3C7",
        "BORDER": "#CBD5E1",
    },
}

UI_FONT = ("Segoe UI", 9)
UI_BOLD = ("Segoe UI", 9, "bold")
MONO_FONT = ("Consolas", 10)
MONO_SMALL = ("Consolas", 9)

# Stałe z Windows API. FOF_ALLOWUNDO to "do Kosza", a FOF_WANTNUKEWARNING ostrzega,
# gdy element i tak zostałby usunięty bezpowrotnie.
FO_DELETE = 3
FOF_SILENT = 0x0004
FOF_NOCONFIRMATION = 0x0010
FOF_ALLOWUNDO = 0x0040
FOF_NOERRORUI = 0x0400
FOF_WANTNUKEWARNING = 0x4000
PREVIEW_LIMIT = 2 * 1024 * 1024

# Opis struktury z języka C, której oczekuje funkcja SHFileOperationW.
class _SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("wFunc", wintypes.UINT),
        ("pFrom", wintypes.LPCWSTR),
        ("pTo", wintypes.LPCWSTR),
        ("fFlags", wintypes.WORD),
        ("fAnyOperationsAborted", wintypes.BOOL),
        ("hNameMappings", wintypes.LPVOID),
        ("lpszProgressTitle", wintypes.LPCWSTR),
    ]

def move_to_trash(target_path: str):
    full = os.path.abspath(target_path)
    if os.name == "nt":
        op = _SHFILEOPSTRUCTW()
        op.wFunc = FO_DELETE
        # Lista ścieżek musi kończyć się dwoma znakami NUL.
        op.pFrom = full + "\0\0"
        op.fFlags = FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI | FOF_WANTNUKEWARNING
        # byref przekazuje strukturę przez wskaźnik.
        res = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
        if res != 0 or op.fAnyOperationsAborted:
            raise OSError(f"SHFileOperationW kod {res}")
        return
    trash_dir = os.path.expanduser("~/.local/share/Trash/files")
    os.makedirs(trash_dir, exist_ok=True)
    base = os.path.basename(full)
    dest = os.path.join(trash_dir, base)
    if os.path.lexists(dest):
        dest = os.path.join(trash_dir, f"{base}.{time.time_ns()}")
    shutil.move(full, dest)

def format_size(size: int) -> str:
    # Format {:,} rozdziela tysiące przecinkami; zamieniamy je na spacje.
    return f"{size:,}".replace(",", " ")

def format_time(seconds: float) -> str:
    if seconds <= 0 or seconds > 359999:
        return "--:--:--"
    s = int(seconds)
    # Dwa dzielenia z resztą: sekundy -> godziny, minuty, sekundy.
    h, s = divmod(s, 3600)
    m, s = divmod(s, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"

# Przybliżony rozmiar katalogu (najwyżej "limit" plików), używany przy sortowaniu.
def dir_size_bytes(path: str, limit: int = 2000) -> int:
    total = 0
    seen = 0
    for root, _dirs, files in os.walk(path):
        for fname in files:
            seen += 1
            if seen > limit:
                return total
            try:
                total += os.path.getsize(os.path.join(root, fname))
            except OSError:
                continue
    return total

# Rejestr Windows przechowuje prawdziwe położenie Pulpitu i Pobranych.
def _win_shell_folder(value_name: str, fallback: str) -> str:
    if os.name == "nt":
        try:
            import winreg

            key_path = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
                raw, _kind = winreg.QueryValueEx(key, value_name)
            expanded = os.path.expandvars(str(raw))
            if os.path.isdir(expanded):
                return expanded
        except OSError:
            pass
    return fallback

def get_desktop_dir() -> str:
    home = os.path.expanduser("~")
    return _win_shell_folder("Desktop", os.path.join(home, "Desktop"))

def get_downloads_dir() -> str:
    home = os.path.expanduser("~")
    return _win_shell_folder("{374DE290-123F-4565-9164-39C4925E467B}", os.path.join(home, "Downloads"))

def _parse_sort(raw) -> tuple:
    if isinstance(raw, (list, tuple)) and len(raw) == 2 and raw[0] in VALID_SORTS:
        return raw[0], bool(raw[1])
    return "name", False

# Przywraca ścieżki, sortowanie i motyw z poprzedniego uruchomienia.
def load_config() -> tuple:
    default_left = os.getcwd()
    default_right = os.path.expanduser("~")
    if not os.path.exists(CONFIG_FILE):
        return default_left, default_right, ("name", False), ("name", False), "dark"
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        left_path = data.get("left_path", default_left)
        right_path = data.get("right_path", default_right)
        if not isinstance(left_path, str) or not os.path.isdir(left_path):
            left_path = default_left
        if not isinstance(right_path, str) or not os.path.isdir(right_path):
            right_path = default_right
        left_sort = _parse_sort(data.get("left_sort"))
        right_sort = _parse_sort(data.get("right_sort"))
        theme = data.get("theme", "dark")
        if theme not in THEMES:
            theme = "dark"
        return left_path, right_path, left_sort, right_sort, theme
    except (OSError, json.JSONDecodeError, AttributeError):
        return default_left, default_right, ("name", False), ("name", False), "dark"

def save_config(left_panel, right_panel, theme: str):
    try:
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "left_path": os.path.abspath(left_panel.path),
                    "right_path": os.path.abspath(right_panel.path),
                    "left_sort": [left_panel.sort_by, left_panel.sort_desc],
                    "right_sort": [right_panel.sort_by, right_panel.sort_desc],
                    "theme": theme,
                },
                f,
                ensure_ascii=False,
                indent=2,
            )
    except OSError:
        pass

def list_drives() -> list:
    if os.name == "nt":
        drives = []
        # Sprawdza po kolei litery dysków od A: do Z:.
        for letter in string.ascii_uppercase:
            root = f"{letter}:\\"
            if os.path.exists(root):
                drives.append(root)
        return drives or [os.path.splitdrive(os.getcwd())[0] + "\\"]
    return ["/"]

def archive_stem(filename: str) -> str:
    lower = filename.lower()
    for suffix in ARCHIVE_SUFFIXES:
        if lower.endswith(suffix):
            return filename[: -len(suffix)] or "rozpakowane"
    return os.path.splitext(filename)[0] or "rozpakowane"

def is_supported_archive(filename: str) -> bool:
    return filename.lower().endswith(ARCHIVE_SUFFIXES)

# Zwraca (tytuł, treść) podglądu: listę archiwum albo tekst pliku.
def read_preview(filepath: str) -> tuple:
    lower = filepath.lower()
    if lower.endswith(".zip") and zipfile.is_zipfile(filepath):
        with zipfile.ZipFile(filepath, "r") as zf:
            infos = zf.infolist()
            lines = [
                f"{'Rozmiar':>12}  {'Spakowany':>12}  {'Data':<16}  Ścieżka",
                "─" * 78,
            ]
            for info in infos:
                y, m, d, hh, mm, _ss = info.date_time
                dt = f"{d:02d}.{m:02d}.{y % 100:02d} {hh:02d}:{mm:02d}"
                raw_col = "[DIR]" if info.is_dir() else format_size(info.file_size)
                comp_col = "" if info.is_dir() else format_size(info.compress_size)
                lines.append(f"{raw_col:>12}  {comp_col:>12}  {dt:<16}  {info.filename}")
            return f"Archiwum ZIP: {os.path.basename(filepath)} ({len(infos)} poz.)", "\n".join(lines)

    if lower.endswith((".tar.gz", ".tgz", ".tar.xz", ".txz")) and tarfile.is_tarfile(filepath):
        with tarfile.open(filepath, "r:*") as tf:
            members = tf.getmembers()
            lines = [
                f"{'Rozmiar':>12}  {'Typ':<10}  {'Data':<16}  Ścieżka",
                "─" * 78,
            ]
            for member in members:
                dt = datetime.fromtimestamp(member.mtime).strftime("%d.%m.%y %H:%M")
                if member.isdir():
                    raw_col, kind = "[DIR]", "katalog"
                elif member.issym() or member.islnk():
                    raw_col, kind = "0", "dowiąz."
                else:
                    raw_col, kind = format_size(member.size), "plik"
                lines.append(f"{raw_col:>12}  {kind:<10}  {dt:<16}  {member.name}")
            return f"Archiwum TAR: {os.path.basename(filepath)} ({len(members)} poz.)", "\n".join(lines)

    with open(filepath, "r", encoding="utf-8", errors="replace") as f:
        text = f.read(PREVIEW_LIMIT)
        if f.read(1):
            text += "\n\n[... podgląd skrócony - plik jest zbyt duży ...]"
        return f"Podgląd (UTF-8): {os.path.basename(filepath)}", text

def find_conflicts(dst_dir: str, names: list) -> list:
    """Zwraca nazwy, które już istnieją w katalogu docelowym."""
    return [n for n in names if os.path.lexists(os.path.join(dst_dir, n))]


def count_unpack_conflicts(archive_path: str, dst_dir: str) -> int:
    """Liczy pliki, które rozpakowanie archiwum mogłoby nadpisać."""
    base_dir = os.path.join(dst_dir, archive_stem(os.path.basename(archive_path)))
    try:
        if archive_path.lower().endswith(".zip"):
            with zipfile.ZipFile(archive_path, "r") as zf:
                names = [m.filename for m in zf.infolist() if not m.is_dir()]
        else:
            with tarfile.open(archive_path, "r:*") as tf:
                names = [m.name for m in tf.getmembers() if not m.isdir()]
    except (OSError, zipfile.BadZipFile, tarfile.TarError):
        return 0  # błąd archiwum zgłosi właściwe rozpakowywanie
    return sum(os.path.isfile(os.path.join(base_dir, n)) for n in names)


def is_inside(path: str, folder: str) -> bool:
    """Czy path to katalog folder albo coś w jego wnętrzu."""
    path = os.path.normcase(os.path.realpath(path))
    folder = os.path.normcase(os.path.realpath(folder))
    try:
        return os.path.commonpath([path, folder]) == folder
    except ValueError:  # różne dyski
        return False


def _raise(exc):
    raise exc


class TransferTask:
    """Kopiowanie i przenoszenie plików/katalogów w tle z raportowaniem bajtów."""

    def __init__(self, src_dir: str, dst_dir: str, names: list, move: bool):
        self.src_dir = src_dir
        self.dst_dir = dst_dir
        self.names = list(names)
        self.move = move
        self.total_bytes = 0
        self.copied_bytes = 0
        self.current_file = ""
        self.done_items = 0
        self.speed = 0.0
        self.cancelled = False
        self.done = False
        self.error = ""
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self._thread.start()

    # Sumuje rozmiary przed kopiowaniem, aby pasek postępu znał całość.
    def _collect_size(self) -> int:
        total = 0
        for name in self.names:
            src = os.path.join(self.src_dir, name)
            if os.path.isfile(src):
                try:
                    total += os.path.getsize(src)
                except OSError:
                    pass
            elif os.path.isdir(src):
                for root, _dirs, files in os.walk(src):
                    for fname in files:
                        try:
                            total += os.path.getsize(os.path.join(root, fname))
                        except OSError:
                            pass
        return total

    def _copy_file_chunked(self, src_file: str, dst_file: str, start_t: float) -> bool:
        self.current_file = os.path.basename(src_file)
        os.makedirs(os.path.dirname(dst_file), exist_ok=True)
        if os.path.exists(dst_file) and os.path.samefile(src_file, dst_file):
            raise OSError(f"'{self.current_file}': źródło i cel to ten sam plik")
        # Kopiujemy do pliku tymczasowego; dotychczasowy plik docelowy
        # zostaje nienaruszony, dopóki kopia nie będzie kompletna.
        handle, tmp_file = tempfile.mkstemp(suffix=".nctmp", dir=os.path.dirname(dst_file))
        try:
            with os.fdopen(handle, "wb") as fout, open(src_file, "rb") as fin:
                while not self.cancelled:
                    buf = fin.read(1024 * 1024)
                    if not buf:
                        break
                    fout.write(buf)
                    self.copied_bytes += len(buf)
                    elapsed = max(0.001, time.monotonic() - start_t)
                    self.speed = self.copied_bytes / elapsed
            if self.cancelled:
                return False
            try:
                shutil.copystat(src_file, tmp_file)
            except OSError:
                pass
            os.replace(tmp_file, dst_file)
            return True
        finally:
            if os.path.exists(tmp_file):
                os.remove(tmp_file)

    def _copy_tree(self, src: str, dst: str, start_t: float) -> bool:
        os.makedirs(dst, exist_ok=True)
        for root, dirs, files in os.walk(src, onerror=_raise):
            rel = os.path.relpath(root, src)
            dst_root = dst if rel == "." else os.path.join(dst, rel)
            os.makedirs(dst_root, exist_ok=True)
            for dname in dirs:
                # Dowiązań do katalogów nie kopiujemy; przerywamy, aby nie zgubić ich przy przenoszeniu
                if os.path.islink(os.path.join(root, dname)):
                    raise OSError(f"dowiązanie do katalogu: {os.path.join(root, dname)}")
            for fname in files:
                if self.cancelled:
                    return False
                if not self._copy_file_chunked(
                    os.path.join(root, fname), os.path.join(dst_root, fname), start_t
                ):
                    return False
        return not self.cancelled

    def _transfer_one(self, name: str, start_t: float):
        src = os.path.join(self.src_dir, name)
        dst = os.path.join(self.dst_dir, name)
        exists = os.path.exists(dst)
        if exists and os.path.samefile(src, dst):
            return
        is_dir = os.path.isdir(src)
        if is_dir and is_inside(dst, src):
            raise OSError("nie można skopiować katalogu do niego samego")
        if exists and is_dir != os.path.isdir(dst):
            raise OSError(f"'{name}': w celu jest element innego typu (plik/katalog)")

        # Na tym samym dysku wystarczy zmiana nazwy (nie dotyczy scalania katalogów)
        if self.move and not (is_dir and exists):
            size_hint = os.path.getsize(src) if os.path.isfile(src) else 0
            try:
                self.current_file = name
                os.replace(src, dst)
                self.copied_bytes += size_hint
                self.done_items += 1
                return
            except OSError as exc:
                # 17 = błąd Windows "inny dysk", EXDEV = to samo w Linuksie
                if exc.errno != errno.EXDEV and getattr(exc, "winerror", None) != 17:
                    raise

        if is_dir:
            if self._copy_tree(src, dst, start_t):
                if self.move:
                    shutil.rmtree(src)
                self.done_items += 1
        elif self._copy_file_chunked(src, dst, start_t):
            if self.move:
                os.remove(src)
            self.done_items += 1

    def _run(self):
        start_t = time.monotonic()
        try:
            # Ta metoda działa w osobnym wątku, więc okno pozostaje responsywne.
            self.total_bytes = self._collect_size()
            for name in self.names:
                if self.cancelled:
                    break
                try:
                    self._transfer_one(name, start_t)
                except OSError as exc:
                    self.error = str(exc)
        except OSError as exc:
            self.error = str(exc)
        finally:
            self.done = True

from concurrent.futures import ThreadPoolExecutor
import re
import socket
import subprocess


def _run_hidden(cmd: list, timeout: int = 4) -> str:
    # Uruchamia polecenie systemowe i przechwytuje jego tekst.
    kwargs = {"capture_output": True, "text": True, "timeout": timeout, "errors": "replace"}
    if os.name == "nt":
        # CREATE_NO_WINDOW: bez migającego okna konsoli.
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    try:
        res = subprocess.run(cmd, **kwargs)
        return res.stdout or ""
    except (OSError, subprocess.SubprocessError):
        return ""


def _local_ipv4_prefixes() -> list:
    prefixes = []
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            # Gniazdo UDP niczego nie wysyła; pozwala tylko poznać własny adres IP.
            sock.connect(("8.8.8.8", 80))
            local_ip = sock.getsockname()[0]
            if not local_ip.startswith("127."):
                prefixes.append(".".join(local_ip.split(".")[:3]))
        finally:
            sock.close()
    except OSError:
        pass
    if not prefixes:
        try:
            for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
                if not ip.startswith(("127.", "169.254.")):
                    pfx = ".".join(ip.split(".")[:3])
                    if pfx not in prefixes:
                        prefixes.append(pfx)
        except OSError:
            pass
    return prefixes


def _probe_smb(ip: str):
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(0.25)
    try:
        # Port 445 to SMB (udostępnianie plików w Windows).
        if sock.connect_ex((ip, 445)) == 0:
            try:
                name = socket.gethostbyaddr(ip)[0].split(".")[0]
            except OSError:
                name = ip
            return name, ip
    except OSError:
        pass
    finally:
        sock.close()
    return None


def list_network_entries() -> list:
    """Zwraca listę (nazwa_wyświetlana, ścieżka_unc, typ: 'share' | 'host')."""
    entries = []
    seen = set()

    def add(label: str, path: str, kind: str):
        key = path.lower()
        if key not in seen:
            seen.add(key)
            entries.append((label, path, kind))

    if os.name != "nt":
        return entries

    # 1. Aktywne / zapamiętane udziały SMB (net use)
    # "net use" pokazuje podłączone udziały.
    out_use = _run_hidden(["net", "use"])
    for match in re.finditer(r"(\\\\[^\s\\]+\\[^\s]+)", out_use):
        unc = match.group(1)
        add(unc, unc, "share")

    # 2. Zapisane poświadczenia Windows dla hostów sieciowych (cmdkey /list)
    # "cmdkey /list" pokazuje hosty z zapisanymi poświadczeniami (same nazwy, bez haseł).
    out_key = _run_hidden(["cmdkey", "/list"])
    for match in re.finditer(r"target=([^\s]+)", out_key, flags=re.IGNORECASE):
        raw_host = match.group(1).strip()
        if raw_host.startswith(("TERMSRV/", "MicrosoftAccount", "WindowsLive", "LegacyGeneric", "SSO_")):
            continue
        host = raw_host if raw_host.startswith("\\\\") else f"\\\\{raw_host}"
        add(host, host, "host")

    # 3. Równoległe skanowanie portu 445 (SMB) w lokalnej podsieci /24 oraz z arp -a
    candidate_ips = set()
    for pfx in _local_ipv4_prefixes():
        for last in range(1, 255):
            candidate_ips.add(f"{pfx}.{last}")
    out_arp = _run_hidden(["arp", "-a"])
    for ip in re.findall(r"\b(\d{1,3}(?:\.\d{1,3}){3})\b", out_arp):
        if not ip.endswith((".0", ".255")) and not ip.startswith(("224.", "239.", "127.")):
            candidate_ips.add(ip)

    if candidate_ips:
        # 64 wątki równolegle sprawdzają adresy w sieci lokalnej.
        with ThreadPoolExecutor(max_workers=64) as pool:
            for hit in pool.map(_probe_smb, sorted(candidate_ips)):
                if hit:
                    host_name, ip = hit
                    label = f"\\\\{host_name}" if host_name == ip else f"\\\\{host_name} ({ip})"
                    add(label, f"\\\\{ip}", "host")

    return entries


def list_host_shares(host_unc: str) -> list:
    """Pobiera udostępnione foldery komputera (np. \\\\192.168.1.10 lub \\\\NAS)."""
    host = "\\\\" + host_unc.strip("\\").split("\\")[0]
    # "net view" wypisuje udziały wskazanego komputera.
    out = _run_hidden(["net", "view", host], timeout=5)
    shares = []
    for line in out.splitlines():
        parts = re.split(r"\s{2,}", line.strip())
        if len(parts) >= 2 and parts[1].lower() in ("disk", "dysk"):
            share_name = parts[0]
            shares.append((share_name, f"{host}\\{share_name}", "share"))
    return shares
