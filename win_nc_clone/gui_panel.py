# Jeden panel plików zbudowany z widżetów tkinter; program tworzy dwa takie obiekty.
import os
import shutil
import threading
import tkinter as tk
from datetime import datetime
from tkinter import ttk

from gui_core import (
    UI_BOLD,
    UI_FONT,
    VALID_SORTS,
    dir_size_bytes,
    format_size,
    get_desktop_dir,
    get_downloads_dir,
    list_drives,
    list_host_shares,
    list_network_entries,
)


# FilePanel dziedziczy po tk.Frame, więc sam jest widżetem.
class FilePanel(tk.Frame):
    def __init__(
        self,
        master,
        initial_path: str,
        colors: dict,
        on_activate,
        on_network,
        initial_sort=("name", False),
        on_sort_change=None,
    ):
        super().__init__(
            master,
            bg=colors["BG_SURFACE"],
            highlightthickness=1,
            highlightbackground=colors["BORDER"],
        )
        self.colors = colors
        self.path = os.path.abspath(initial_path)
        self.on_activate = on_activate
        self.on_network = on_network
        self.on_sort_change = on_sort_change
        self.sort_by, self.sort_desc = initial_sort
        self.filter_text = ""
        # Zbiór zaznaczonych nazw (bez duplikatów).
        self.marked = set()
        self.rows_meta = {}
        self.drive_buttons = {}
        self.quick_buttons = []
        self.is_active = False
        self.virtual_mode = None
        self.virtual_host = ""

        self.drive_bar = tk.Frame(self, bg=colors["BG_SURFACE"], padx=6, pady=4)
        self.drive_bar.pack(fill="x")
        # Przycisk dla każdego dysku; lambda d=drv zapamiętuje właściwą literę.
        for drv in list_drives():
            label = drv.rstrip("\\") or "/"
            btn = tk.Button(
                self.drive_bar,
                text=label,
                command=lambda d=drv: self.switch_drive(d),
                bg=colors["BG_BTN"],
                fg=colors["FG_MAIN"],
                activebackground=colors["BG_ACTIVE"],
                activeforeground="#FFFFFF",
                font=UI_BOLD,
                relief="flat",
                bd=0,
                padx=6,
                pady=2,
                cursor="hand2",
            )
            btn.pack(side="left", padx=(0, 2))
            self.drive_buttons[drv.upper()] = btn

        for label, action in (
            ("Pulpit", lambda: self.switch_drive(get_desktop_dir())),
            ("Pobrane", lambda: self.switch_drive(get_downloads_dir())),
            ("Sieć", lambda: self.on_network(self)),
        ):
            qbtn = tk.Button(
                self.drive_bar,
                text=label,
                command=action,
                bg=colors["BG_BTN"],
                fg=colors["FG_MAIN"],
                activebackground=colors["BG_ACTIVE"],
                activeforeground="#FFFFFF",
                font=UI_FONT,
                relief="flat",
                bd=0,
                padx=6,
                pady=2,
                cursor="hand2",
            )
            qbtn.pack(side="left", padx=(3, 0))
            self.quick_buttons.append(qbtn)

        self.space_var = tk.StringVar(value="")
        self.space_label = tk.Label(
            self.drive_bar,
            textvariable=self.space_var,
            bg=colors["BG_SURFACE"],
            fg=colors["FG_MUTED"],
            font=UI_FONT,
            anchor="e",
        )
        self.space_label.pack(side="right")

        self.path_bar = tk.Frame(self, bg=colors["BG_HEADER"], padx=6, pady=5)
        self.path_bar.pack(fill="x")

        self.up_btn = tk.Button(
            self.path_bar,
            text="↑",
            command=self.go_up,
            bg=colors["BG_BTN"],
            fg=colors["FG_MAIN"],
            activebackground=colors["BG_ACTIVE"],
            activeforeground="#FFFFFF",
            font=UI_BOLD,
            relief="flat",
            bd=0,
            width=3,
            pady=1,
            cursor="hand2",
        )
        self.up_btn.pack(side="left", padx=(0, 6))

        # StringVar: zmiana wartości automatycznie odświeża etykietę.
        self.path_var = tk.StringVar(value=self.path)
        self.path_label = tk.Label(
            self.path_bar,
            textvariable=self.path_var,
            bg=colors["BG_HEADER"],
            fg=colors["FG_MAIN"],
            font=UI_BOLD,
            anchor="w",
        )
        self.path_label.pack(side="left", fill="x", expand=True)

        self.filter_var = tk.StringVar(value="")
        self.filter_entry = tk.Entry(
            self.path_bar,
            textvariable=self.filter_var,
            width=15,
            bg=colors["BG_PANEL"],
            fg=colors["FG_MAIN"],
            insertbackground=colors["FG_MAIN"],
            relief="flat",
            font=UI_FONT,
        )
        self.filter_entry.pack(side="right", padx=(6, 0), ipady=2)
        # Reaguj na każdą zmianę tekstu filtra.
        self.filter_var.trace_add("write", self._on_filter_change)
        self.filter_lbl = tk.Label(
            self.path_bar,
            text="Filtr:",
            bg=colors["BG_HEADER"],
            fg=colors["FG_MUTED"],
            font=UI_FONT,
        )
        self.filter_lbl.pack(side="right")

        self.body = tk.Frame(self, bg=colors["BG_PANEL"])
        self.body.pack(fill="both", expand=True)

        # Treeview to tabela z kolumnami: nazwa, rozmiar, data.
        self.tree = ttk.Treeview(
            self.body,
            columns=("name", "size", "date"),
            show="headings",
            selectmode="browse",
            style="Modern.Treeview",
        )
        self.tree.heading("name", text="Nazwa ▲", command=lambda: self.set_sort("name"))
        self.tree.heading("size", text="Rozmiar", command=lambda: self.set_sort("size"))
        self.tree.heading("date", text="Data", command=lambda: self.set_sort("mtime"))
        self.tree.column("name", width=300, anchor="w")
        self.tree.column("size", width=110, anchor="e")
        self.tree.column("date", width=128, anchor="center")

        vsb = ttk.Scrollbar(
            self.body,
            orient="vertical",
            command=self.tree.yview,
            style="Modern.Vertical.TScrollbar",
        )
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")

        self.foot_var = tk.StringVar(value="")
        self.foot_label = tk.Label(
            self,
            textvariable=self.foot_var,
            bg=colors["BG_SURFACE"],
            fg=colors["FG_MUTED"],
            font=UI_FONT,
            anchor="w",
            padx=8,
            pady=4,
        )
        self.foot_label.pack(fill="x")

        # bind łączy zdarzenie (klik, klawisz) z funkcją.
        self.tree.bind("<Button-1>", lambda _e: self.on_activate(self))
        self.tree.bind("<Double-1>", lambda _e: self.enter_selected())
        self.tree.bind("<Return>", lambda _e: self.enter_selected())
        self.tree.bind("<BackSpace>", lambda _e: self.go_up())
        self.tree.bind("<space>", self._on_toggle_key)
        self.tree.bind("<Insert>", self._on_toggle_key)
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self.update_footer())
        self.path_label.bind("<Button-1>", lambda _e: self.on_activate(self))

        self.apply_theme(colors)
        self._update_headings()
        self.refresh()

    def apply_theme(self, colors: dict):
        self.colors = colors
        self.configure(
            bg=colors["BG_SURFACE"],
            highlightbackground=colors["BG_ACTIVE"] if self.is_active else colors["BORDER"],
        )
        self.drive_bar.configure(bg=colors["BG_SURFACE"])
        self.space_label.configure(bg=colors["BG_SURFACE"], fg=colors["FG_MUTED"])
        for btn in self.quick_buttons:
            btn.configure(
                bg=colors["BG_BTN"],
                fg=colors["FG_MAIN"],
                activebackground=colors["BG_ACTIVE"],
                activeforeground="#FFFFFF",
            )
        self.path_bar.configure(bg=colors["BG_HEADER"])
        self.up_btn.configure(
            bg=colors["BG_BTN"],
            fg=colors["FG_MAIN"],
            activebackground=colors["BG_ACTIVE"],
            activeforeground="#FFFFFF",
        )
        self.path_label.configure(
            bg=colors["BG_HEADER"],
            fg=colors["FG_MAIN"] if self.is_active else colors["FG_MUTED"],
        )
        self.filter_lbl.configure(bg=colors["BG_HEADER"], fg=colors["FG_MUTED"])
        self.filter_entry.configure(
            bg=colors["BG_PANEL"],
            fg=colors["FG_MAIN"],
            insertbackground=colors["FG_MAIN"],
        )
        self.body.configure(bg=colors["BG_PANEL"])
        self.foot_label.configure(bg=colors["BG_SURFACE"], fg=colors["FG_MUTED"])
        self.tree.tag_configure("even", foreground=colors["FG_MAIN"], background=colors["BG_PANEL"])
        self.tree.tag_configure("odd", foreground=colors["FG_MAIN"], background=colors["BG_ALT"])
        self.tree.tag_configure("dir", foreground=colors["FG_DIR"], background=colors["BG_PANEL"])
        self.tree.tag_configure("dir_odd", foreground=colors["FG_DIR"], background=colors["BG_ALT"])
        self.tree.tag_configure("marked", foreground=colors["FG_MARKED"], background=colors["BG_MARKED"])
        self._update_drive_header()

    def _on_filter_change(self, *_args):
        new_text = self.filter_var.get().strip()
        if new_text != self.filter_text:
            self.filter_text = new_text
            if self.virtual_mode is None:
                self.refresh()

    def set_filter_text(self, text: str):
        self.filter_var.set(text)

    def open_network_view(self):
        self.on_activate(self)
        self.virtual_mode = "net_hosts"
        self.virtual_host = ""
        self.marked.clear()
        self.rows_meta.clear()
        for iid in self.tree.get_children():
            self.tree.delete(iid)
        self.path_var.set("Sieć (skanowanie LAN…)")
        self.space_var.set("SMB")
        self.rows_meta[".."] = (True, 0, 0.0, "<KAT>")
        self.tree.insert("", "end", iid="..", values=("..", "<KAT>", ""), tags=("dir",))
        self.foot_var.set("Wyszukiwanie komputerów i udziałów SMB…")

        # Skanowanie sieci trwa, więc działa w wątku; after() oddaje wynik do okna.
        def worker():
            found = list_network_entries()
            self.after(0, lambda: self._populate_virtual(found, "net_hosts", "Sieć"))

        threading.Thread(target=worker, daemon=True).start()

    def _open_host_shares(self, host_unc: str):
        host = "\\\\" + host_unc.strip("\\").split("\\")[0]
        self.virtual_mode = "net_shares"
        self.virtual_host = host
        self.rows_meta.clear()
        for iid in self.tree.get_children():
            self.tree.delete(iid)
        self.path_var.set(f"Sieć \\ {host}")
        self.rows_meta[".."] = (True, 0, 0.0, "<KAT>")
        self.tree.insert("", "end", iid="..", values=("..", "<KAT>", ""), tags=("dir",))
        self.foot_var.set(f"Pobieranie udziałów z {host}…")

        def worker():
            shares = list_host_shares(host)
            self.after(0, lambda: self._populate_virtual(shares, "net_shares", f"Sieć \\ {host}"))

        threading.Thread(target=worker, daemon=True).start()

    def _populate_virtual(self, items: list, expected_mode: str, title: str):
        if self.virtual_mode != expected_mode:
            return
        for iid in self.tree.get_children():
            if iid != "..":
                self.tree.delete(iid)
        self.path_var.set(title)
        for idx, (label, unc_path, kind) in enumerate(items):
            badge = "<UDZIAŁ>" if kind == "share" else "<KOMP>"
            self.rows_meta[unc_path] = (True, 0, 0.0, badge, kind)
            tag = "dir_odd" if (idx + 1) % 2 else "dir"
            self.tree.insert("", "end", iid=unc_path, values=(label, badge, ""), tags=(tag,))
        if items:
            first_id = items[0][1]
            self.tree.selection_set(first_id)
            self.tree.focus(first_id)
            self.foot_var.set(f"Znaleziono: {len(items)} poz. (Enter / 2x klik otwiera)")
        else:
            self.foot_var.set("Brak widocznych zasobów SMB (kliknij ponownie 'Sieć', aby odświeżyć)")

    def switch_drive(self, target_path: str) -> bool:
        self.on_activate(self)
        if os.path.isdir(target_path):
            self.virtual_mode = None
            self.virtual_host = ""
            self.path = os.path.abspath(target_path)
            self.marked.clear()
            self.filter_var.set("")
            self.refresh()
            return True
        return False

    # Poziom wyżej: z udziałów do listy komputerów, a w katalogach do rodzica.
    def go_up(self):
        if self.virtual_mode == "net_shares":
            self.open_network_view()
            return
        if self.virtual_mode == "net_hosts":
            self.virtual_mode = None
            self.virtual_host = ""
            self.refresh()
            return
        parent = os.path.dirname(self.path)
        if parent != self.path:
            prev_name = os.path.basename(self.path)
            self.path = parent
            self.marked.clear()
            self.filter_var.set("")
            self.refresh(keep_name=prev_name)

    def set_active_style(self, active: bool):
        self.is_active = active
        self.configure(
            highlightbackground=self.colors["BG_ACTIVE"] if active else self.colors["BORDER"]
        )
        self.path_label.configure(
            fg=self.colors["FG_MAIN"] if active else self.colors["FG_MUTED"]
        )

    def _update_headings(self):
        arrow = "▼" if self.sort_desc else "▲"
        columns = [
            ("name", "name", "Nazwa"),
            ("size", "size", "Rozmiar"),
            ("mtime", "date", "Data"),
        ]
        for sort_key, col_id, base in columns:
            self.tree.heading(col_id, text=f"{base} {arrow}" if sort_key == self.sort_by else base)

    # Kliknięcie tej samej kolumny odwraca kierunek sortowania.
    def set_sort(self, field: str, desc=None):
        if field not in VALID_SORTS:
            return
        if desc is not None:
            self.sort_by = field
            self.sort_desc = bool(desc)
        elif self.sort_by == field:
            self.sort_desc = not self.sort_desc
        else:
            self.sort_by = field
            self.sort_desc = field in ("size", "mtime")
        self._update_headings()
        if self.virtual_mode is None:
            self.refresh(keep_name=self.current_name())
        if self.on_sort_change:
            self.on_sort_change(self)

    def _update_drive_header(self):
        cur_root = (os.path.splitdrive(self.path)[0] + "\\").upper()
        for drv, btn in self.drive_buttons.items():
            is_cur = drv == cur_root and self.virtual_mode is None
            btn.configure(
                bg=self.colors["BG_ACTIVE"] if is_cur else self.colors["BG_BTN"],
                fg="#FFFFFF" if is_cur else self.colors["FG_MAIN"],
            )
        if self.virtual_mode is not None:
            self.space_var.set("SMB")
            return
        try:
            # Wolne i całkowite miejsce na dysku.
            u = shutil.disk_usage(self.path)
            self.space_var.set(f"{u.free / (1024**3):.1f} / {u.total / (1024**3):.1f} GB")
        except OSError:
            self.space_var.set("")

    def refresh(self, keep_name: str = ""):
        self.virtual_mode = None
        self.virtual_host = ""
        self.rows_meta.clear()
        for iid in self.tree.get_children():
            self.tree.delete(iid)

        self.path_var.set(self.path)
        self._update_drive_header()

        row_idx = 0
        parent = os.path.dirname(self.path)
        if parent != self.path:
            self.rows_meta[".."] = (True, 0, 0.0, "<KAT>")
            self.tree.insert("", "end", iid="..", values=("..", "<KAT>", ""), tags=("dir",))
            row_idx += 1

        try:
            # scandir zwraca wpisy katalogu razem z informacjami o nich.
            with os.scandir(self.path) as it:
                raw = list(it)
        except OSError:
            raw = []

        needle = self.filter_text.lower()
        dirs, files = [], []
        for entry in raw:
            if needle and needle not in entry.name.lower():
                continue
            try:
                stat = entry.stat(follow_symlinks=False)
                is_dir = entry.is_dir(follow_symlinks=False)
                if is_dir:
                    size_val = dir_size_bytes(entry.path) if self.sort_by == "size" else 0
                    size_str = "<KAT>"
                else:
                    size_val = stat.st_size
                    size_str = format_size(stat.st_size)
                row = (entry.name, is_dir, size_val, stat.st_mtime, size_str)
                (dirs if is_dir else files).append(row)
            except OSError:
                continue

        # lambda zwraca klucz sortowania; sorted porównuje krotki element po elemencie.
        if self.sort_by == "size":
            key_fn = lambda x: (x[2], x[0].lower())
        elif self.sort_by == "mtime":
            key_fn = lambda x: (x[3], x[0].lower())
        else:
            key_fn = lambda x: x[0].lower()

        dirs.sort(key=key_fn, reverse=self.sort_desc)
        files.sort(key=key_fn, reverse=self.sort_desc)

        visible = {r[0] for r in dirs + files}
        # Część wspólna zbiorów: usuń zaznaczenia niewidocznych plików.
        self.marked &= visible

        # Najpierw katalogi, potem pliki; tagi "even"/"odd" dają paski w tabeli.
        for name, is_dir, size_val, mtime, size_str in dirs + files:
            dt = datetime.fromtimestamp(mtime).strftime("%d.%m.%y %H:%M") if mtime else ""
            is_marked = name in self.marked
            display = f"* {name}" if is_marked else name
            self.rows_meta[name] = (is_dir, size_val, mtime, size_str)
            if is_marked:
                tag = "marked"
            elif is_dir:
                tag = "dir_odd" if row_idx % 2 else "dir"
            else:
                tag = "odd" if row_idx % 2 else "even"
            self.tree.insert("", "end", iid=name, values=(display, size_str, dt), tags=(tag,))
            row_idx += 1

        children = self.tree.get_children()
        if keep_name and keep_name in children:
            self.tree.selection_set(keep_name)
            self.tree.focus(keep_name)
        elif children:
            self.tree.selection_set(children[0])
            self.tree.focus(children[0])
        self.update_footer()

    def current_name(self) -> str:
        sel = self.tree.selection()
        return sel[0] if sel else ""

    # Zaznaczone elementy albo - gdy brak zaznaczenia - element pod kursorem.
    def targets(self) -> list:
        if self.virtual_mode is not None:
            return []
        if self.marked:
            return [iid for iid in self.tree.get_children() if iid in self.marked]
        cur = self.current_name()
        return [cur] if cur and cur != ".." else []

    def _on_toggle_key(self, _event):
        if self.virtual_mode is not None:
            # "break" zatrzymuje domyślną obsługę klawisza przez tkinter.
            return "break"
        cur = self.current_name()
        children = list(self.tree.get_children())
        if cur and cur != "..":
            if cur in self.marked:
                self.marked.remove(cur)
            else:
                self.marked.add(cur)
        next_name = cur
        if cur in children:
            idx = children.index(cur)
            if idx + 1 < len(children):
                next_name = children[idx + 1]
        self.refresh(keep_name=next_name)
        return "break"

    def enter_selected(self):
        cur = self.current_name()
        if not cur or cur not in self.rows_meta:
            return
        if cur == "..":
            self.go_up()
            return
        if self.virtual_mode in ("net_hosts", "net_shares"):
            meta = self.rows_meta[cur]
            kind = meta[4] if len(meta) >= 5 else "share"
            if kind == "host":
                self._open_host_shares(cur)
            else:
                self.switch_drive(cur)
            return
        if not self.rows_meta[cur][0]:
            return
        target = os.path.join(self.path, cur)
        if os.path.isdir(target):
            self.path = os.path.abspath(target)
            self.marked.clear()
            self.filter_var.set("")
            self.refresh()

    def update_footer(self):
        if self.virtual_mode is not None:
            return
        if self.marked:
            self.foot_var.set(f"Zaznaczono: {len(self.marked)} elem.")
            return
        cur = self.current_name()
        if cur and cur in self.rows_meta:
            self.foot_var.set(f"{cur}   •   {self.rows_meta[cur][3]}")
        else:
            self.foot_var.set("Pusty katalog")
