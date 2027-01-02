# Główny plik programu: okno, menu, skróty i polecenia użytkownika.
import fnmatch
import os
import shlex
import shutil
import subprocess
import tarfile
import tkinter as tk
import zipfile
from tkinter import messagebox, simpledialog, ttk

from downloader import DownloadTask, load_queue, remove_queue_entry
from gui_core import (
    ARCHIVE_SUFFIXES,
    MONO_FONT,
    MONO_SMALL,
    THEMES,
    UI_BOLD,
    UI_FONT,
    VALID_SORTS,
    TransferTask,
    archive_stem,
    count_unpack_conflicts,
    find_conflicts,
    is_inside,
    format_time,
    is_supported_archive,
    list_drives,
    load_config,
    move_to_trash,
    read_preview,
    save_config,
)
from gui_panel import FilePanel


# Aplikacja dziedziczy po tk.Tk, czyli sama jest głównym oknem.
class NCCloneApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("NC Clone")
        self.geometry("1260x730")
        self.minsize(860, 480)

        # Przywróć ustawienia z poprzedniego uruchomienia.
        left_path, right_path, left_sort, right_sort, theme_name = load_config()
        self.theme_name = theme_name
        self.colors = THEMES[theme_name]
        self.light_mode_var = tk.BooleanVar(value=(theme_name == "light"))

        self.configure(bg=self.colors["BG_APP"])
        self._setup_styles()
        self._build_menu()

        # PanedWindow: dwa panele z przesuwaną linią podziału.
        self.panes = tk.PanedWindow(
            self, orient="horizontal", bg=self.colors["BG_APP"], sashwidth=6, bd=0
        )
        self.panes.pack(fill="both", expand=True, padx=8, pady=(8, 6))

        self.left = FilePanel(
            self.panes,
            left_path,
            self.colors,
            self.set_active,
            self.open_network_path,
            left_sort,
            self._sync_sort_menu,
        )
        self.right = FilePanel(
            self.panes,
            right_path,
            self.colors,
            self.set_active,
            self.open_network_path,
            right_sort,
            self._sync_sort_menu,
        )
        self.panes.add(self.left, stretch="always")
        self.panes.add(self.right, stretch="always")

        self.active = self.left
        self.set_active(self.left)

        self.fn_bar = tk.Frame(self, bg=self.colors["BG_APP"], padx=8, pady=2)
        self.fn_bar.pack(fill="x")
        self.fn_buttons = []
        # Przyciski dolnego paska: (klawisz, napis, funkcja).
        fn_items = [
            ("F3", "Podgląd", self.view_selected),
            ("F4", "Edytuj", self.edit_selected),
            ("F5", "Kopiuj", lambda: self.copy_or_move(False)),
            ("F6", "Przenieś", lambda: self.copy_or_move(True)),
            ("F7", "Katalog", self.make_dir),
            ("Del", "Kosz", lambda: self.delete_selected(True)),
            ("F9", "Pobierz", self.start_url_download),
        ]
        for idx, (key_lbl, text_lbl, cmd) in enumerate(fn_items):
            self.fn_bar.columnconfigure(idx, weight=1, uniform="fn")
            btn = tk.Button(
                self.fn_bar,
                text=f"{key_lbl}  {text_lbl}",
                command=cmd,
                bg=self.colors["BG_SURFACE"],
                fg=self.colors["FG_MAIN"],
                activebackground=self.colors["BG_ACTIVE"],
                activeforeground="#FFFFFF",
                font=UI_BOLD,
                relief="flat",
                bd=0,
                pady=6,
                cursor="hand2",
            )
            btn.grid(row=0, column=idx, sticky="ew", padx=(0 if idx == 0 else 4, 0))
            btn.bind("<Enter>", lambda _e, b=btn: b.configure(bg=self.colors["BG_BTN_HOVER"]))
            btn.bind("<Leave>", lambda _e, b=btn: b.configure(bg=self.colors["BG_SURFACE"]))
            self.fn_buttons.append(btn)

        pending = len(load_queue())
        self.status_var = tk.StringVar(
            value=f"W kolejce pobrań (F10): {pending}" if pending else "Gotowy"
        )
        self.status_label = tk.Label(
            self,
            textvariable=self.status_var,
            bg=self.colors["BG_APP"],
            fg=self.colors["FG_MUTED"],
            font=UI_FONT,
            anchor="w",
            padx=10,
            pady=4,
        )
        self.status_label.pack(fill="x")

        self._bind_shortcuts()
        # Także przy zamknięciu krzyżykiem zapisz ustawienia.
        self.protocol("WM_DELETE_WINDOW", self.on_close)

    # Wygląd tabeli i suwaków ttk w kolorach motywu.
    def _setup_styles(self):
        c = self.colors
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure(
            "Modern.Treeview",
            background=c["BG_PANEL"],
            foreground=c["FG_MAIN"],
            fieldbackground=c["BG_PANEL"],
            rowheight=26,
            borderwidth=0,
            font=MONO_FONT,
        )
        style.map(
            "Modern.Treeview",
            background=[("selected", c["BG_ACTIVE"])],
            foreground=[("selected", "#FFFFFF")],
        )
        style.configure(
            "Modern.Treeview.Heading",
            background=c["BG_SURFACE"],
            foreground=c["FG_MUTED"],
            font=UI_BOLD,
            relief="flat",
            padding=(6, 6),
        )
        style.map(
            "Modern.Treeview.Heading",
            background=[("active", c["BG_BTN_HOVER"])],
            foreground=[("active", c["FG_MAIN"])],
        )
        style.configure(
            "Modern.Vertical.TScrollbar",
            background=c["BG_SURFACE"],
            troughcolor=c["BG_PANEL"],
            bordercolor=c["BG_PANEL"],
            arrowcolor=c["FG_MUTED"],
        )

    def apply_theme(self, theme_name: str):
        if theme_name not in THEMES:
            return
        self.theme_name = theme_name
        self.colors = THEMES[theme_name]
        self.light_mode_var.set(theme_name == "light")
        c = self.colors
        self.configure(bg=c["BG_APP"])
        self.panes.configure(bg=c["BG_APP"])
        self.fn_bar.configure(bg=c["BG_APP"])
        for btn in self.fn_buttons:
            btn.configure(
                bg=c["BG_SURFACE"],
                fg=c["FG_MAIN"],
                activebackground=c["BG_ACTIVE"],
                activeforeground="#FFFFFF",
            )
        self.status_label.configure(bg=c["BG_APP"], fg=c["FG_MUTED"])
        self._setup_styles()
        self._build_menu()
        self.left.apply_theme(c)
        self.right.apply_theme(c)
        self.status_var.set("Motyw: jasny" if theme_name == "light" else "Motyw: ciemny")

    def toggle_theme(self):
        self.apply_theme("light" if self.theme_name == "dark" else "dark")

    # Menu górne; "accelerator" to tylko opis skrótu - klawisze wiąże _bind_shortcuts.
    def _build_menu(self):
        c = self.colors
        m_opts = dict(
            tearoff=0,
            bg=c["BG_SURFACE"],
            fg=c["FG_MAIN"],
            activebackground=c["BG_ACTIVE"],
            activeforeground="#FFFFFF",
        )
        menu_bar = tk.Menu(
            self,
            bg=c["BG_SURFACE"],
            fg=c["FG_MAIN"],
            activebackground=c["BG_ACTIVE"],
            activeforeground="#FFFFFF",
        )

        m_file = tk.Menu(menu_bar, **m_opts)
        m_file.add_command(label="Podgląd", accelerator="F3", command=self.view_selected)
        m_file.add_command(label="Edytuj", accelerator="F4", command=self.edit_selected)
        m_file.add_separator()
        m_file.add_command(label="Kopiuj", accelerator="F5", command=lambda: self.copy_or_move(False))
        m_file.add_command(label="Przenieś", accelerator="F6", command=lambda: self.copy_or_move(True))
        m_file.add_command(label="Nowy katalog", accelerator="F7", command=self.make_dir)
        m_file.add_separator()
        m_file.add_command(label="Przenieś do Kosza", accelerator="Delete", command=lambda: self.delete_selected(True))
        m_file.add_command(label="Usuń trwale", accelerator="F8", command=lambda: self.delete_selected(False))
        m_file.add_separator()
        m_file.add_command(label="Wyjdź", accelerator="Ctrl+Q", command=self.on_close)
        menu_bar.add_cascade(label="Plik", menu=m_file)

        m_sel = tk.Menu(menu_bar, **m_opts)
        m_sel.add_command(label="Zaznacz wzorcem…", accelerator="+", command=lambda: self.pattern_select(True))
        m_sel.add_command(label="Odznacz wzorcem…", accelerator="-", command=lambda: self.pattern_select(False))
        m_sel.add_command(label="Odwróć zaznaczenie", accelerator="*", command=self.invert_select)
        m_sel.add_separator()
        m_sel.add_command(label="Porównaj katalogi", accelerator="Alt+C", command=self.compare_dirs)
        menu_bar.add_cascade(label="Zaznaczanie", menu=m_sel)

        m_arch = tk.Menu(menu_bar, **m_opts)
        m_arch.add_command(label="Spakuj (.zip / .tar.gz / .tar.xz)…", accelerator="Alt+Z", command=self.pack_selected)
        m_arch.add_command(label="Rozpakuj do folderu o nazwie archiwum", accelerator="Alt+U", command=self.unpack_selected)
        menu_bar.add_cascade(label="Archiwa", menu=m_arch)

        m_net = tk.Menu(menu_bar, **m_opts)
        m_net.add_command(label="Przeglądaj sieć lokalną (SMB)", command=lambda: self.open_network_path(self.active))
        m_net.add_separator()
        m_net.add_command(label="Pobierz plik z URL…", accelerator="F9", command=self.start_url_download)
        m_net.add_command(label="Kolejka pobrań (JSON)…", accelerator="F10", command=self.show_queue)
        menu_bar.add_cascade(label="Sieć", menu=m_net)

        m_view = tk.Menu(menu_bar, **m_opts)
        m_view.add_command(label="Zmień dysk…", accelerator="Alt+D", command=self.choose_drive)
        m_view.add_command(label="Filtruj bieżący panel", accelerator="Ctrl+F", command=self.focus_filter)

        if not hasattr(self, "sort_field_var"):
            self.sort_field_var = tk.StringVar(value="name")
            self.sort_desc_var = tk.BooleanVar(value=False)
        m_sort = tk.Menu(m_view, **m_opts)
        m_sort.add_radiobutton(
            label="Nazwa",
            value="name",
            variable=self.sort_field_var,
            accelerator="Ctrl+1",
            command=lambda: self.apply_sort("name"),
        )
        m_sort.add_radiobutton(
            label="Rozmiar",
            value="size",
            variable=self.sort_field_var,
            accelerator="Ctrl+2",
            command=lambda: self.apply_sort("size"),
        )
        m_sort.add_radiobutton(
            label="Data modyfikacji",
            value="mtime",
            variable=self.sort_field_var,
            accelerator="Ctrl+3",
            command=lambda: self.apply_sort("mtime"),
        )
        m_sort.add_separator()
        m_sort.add_checkbutton(
            label="Malejąco",
            variable=self.sort_desc_var,
            command=lambda: self.apply_sort(self.active.sort_by, self.sort_desc_var.get()),
        )
        m_view.add_cascade(label="Sortuj według", menu=m_sort)

        m_view.add_separator()
        m_view.add_checkbutton(
            label="Jasny motyw",
            variable=self.light_mode_var,
            accelerator="Ctrl+T",
            command=lambda: self.apply_theme("light" if self.light_mode_var.get() else "dark"),
        )
        m_view.add_command(label="Odśwież oba panele", accelerator="Ctrl+R", command=self.refresh_both)
        menu_bar.add_cascade(label="Widok", menu=m_view)

        m_help = tk.Menu(menu_bar, **m_opts)
        m_help.add_command(label="Skróty klawiszowe", accelerator="F1", command=self.show_help)
        menu_bar.add_cascade(label="Pomoc", menu=m_help)

        self.configure(menu=menu_bar)

    # Skróty klawiszowe: <F5>, <Control-r>, <Alt-z> itd.
    def _bind_shortcuts(self):
        self.bind("<Tab>", self._switch_panel)
        self.bind("<F1>", lambda _e: self.show_help())
        self.bind("<F3>", lambda _e: self.view_selected())
        self.bind("<F4>", lambda _e: self.edit_selected())
        self.bind("<F5>", lambda _e: self.copy_or_move(False))
        self.bind("<F6>", lambda _e: self.copy_or_move(True))
        self.bind("<F7>", lambda _e: self.make_dir())
        self.bind("<F8>", lambda _e: self.delete_selected(False))
        self.bind("<Delete>", self._on_delete_key)
        self.bind("<F9>", lambda _e: self.start_url_download())
        self.bind("<F10>", lambda _e: self.show_queue())
        self.bind("<Escape>", self._clear_filter)
        self.bind("<Control-f>", lambda _e: self.focus_filter())
        self.bind("<Control-r>", lambda _e: self.refresh_both())
        self.bind("<Control-t>", lambda _e: self.toggle_theme())
        self.bind("<Control-q>", lambda _e: self.on_close())
        self.bind("<Control-Key-1>", lambda _e: self.apply_sort("name"))
        self.bind("<Control-Key-2>", lambda _e: self.apply_sort("size"))
        self.bind("<Control-Key-3>", lambda _e: self.apply_sort("mtime"))
        self.bind("<Alt-d>", lambda _e: self.choose_drive())
        self.bind("<Alt-c>", lambda _e: self.compare_dirs())
        self.bind("<Alt-z>", lambda _e: self.pack_selected())
        self.bind("<Alt-u>", lambda _e: self.unpack_selected())
        self.bind("<Alt-s>", lambda _e: self.cycle_sort())
        self.bind("+", lambda _e: self._if_not_entry(lambda: self.pattern_select(True)))
        self.bind("-", lambda _e: self._if_not_entry(lambda: self.pattern_select(False)))
        self.bind("*", lambda _e: self._if_not_entry(self.invert_select))

    # Gdy kursor jest w polu tekstowym, +, - i * mają być zwykłymi znakami.
    def _if_not_entry(self, fn):
        if not isinstance(self.focus_get(), tk.Entry):
            fn()

    def _on_delete_key(self, _event):
        if not isinstance(self.focus_get(), tk.Entry):
            self.delete_selected(True)

    def _sync_sort_menu(self, panel=None):
        target = panel or self.active
        if hasattr(self, "sort_field_var"):
            self.sort_field_var.set(target.sort_by)
            self.sort_desc_var.set(target.sort_desc)

    def apply_sort(self, field: str, desc=None):
        self.active.set_sort(field, desc=desc)
        labels = {"name": "Nazwa", "size": "Rozmiar", "mtime": "Data"}
        direction = "malejąco" if self.active.sort_desc else "rosnąco"
        self.status_var.set(f"Sortowanie: {labels[self.active.sort_by]} ({direction})")

    def open_network_path(self, panel: FilePanel):
        panel.open_network_view()
        self.status_var.set("Skanowanie otoczenia sieciowego w panelu…")

    def refresh_both(self):
        self.left.refresh(keep_name=self.left.current_name())
        self.right.refresh(keep_name=self.right.current_name())
        self.status_var.set("Odświeżono oba panele")

    def focus_filter(self):
        self.active.filter_entry.focus_set()
        self.active.filter_entry.select_range(0, "end")

    def other_panel(self) -> FilePanel:
        return self.right if self.active is self.left else self.left

    def set_active(self, panel: FilePanel):
        self.active = panel
        self.left.set_active_style(panel is self.left)
        self.right.set_active_style(panel is self.right)
        self._sync_sort_menu(panel)

    def _switch_panel(self, _event):
        target = self.other_panel()
        self.set_active(target)
        target.tree.focus_set()
        return "break"

    def _clear_filter(self, _event):
        if self.active.filter_text:
            self.active.set_filter_text("")
            self.active.tree.focus_set()
            self.status_var.set("Wyczyszczono filtr")

    def cycle_sort(self):
        nxt = VALID_SORTS[(VALID_SORTS.index(self.active.sort_by) + 1) % len(VALID_SORTS)]
        self.apply_sort(nxt)

    def pattern_select(self, select: bool):
        title = "Zaznacz wzorzec" if select else "Odznacz wzorzec"
        pat = simpledialog.askstring(title, "Wzorzec (np. *.pdf, *.zip):", initialvalue="*.*", parent=self)
        if not pat:
            return
        pat_l = pat.lower()
        changed = 0
        for iid in self.active.tree.get_children():
            if iid == "..":
                continue
            # Dopasowanie wzorców z * i ?; lower() ignoruje wielkość liter.
            if fnmatch.fnmatchcase(iid.lower(), pat_l):
                if select and iid not in self.active.marked:
                    self.active.marked.add(iid)
                    changed += 1
                elif not select and iid in self.active.marked:
                    self.active.marked.remove(iid)
                    changed += 1
        self.active.refresh(keep_name=self.active.current_name())
        self.status_var.set(f"{'Zaznaczono' if select else 'Odznaczono'}: {changed} ({pat})")

    def invert_select(self):
        visible = {iid for iid in self.active.tree.get_children() if iid != ".."}
        # Różnica zbiorów: widoczne minus zaznaczone.
        self.active.marked = visible - self.active.marked
        self.active.refresh(keep_name=self.active.current_name())
        self.status_var.set(f"Odwrócono zaznaczenie (zaznaczono: {len(self.active.marked)})")

    def compare_dirs(self):
        if not self._local_only(self.left, self.right):
            return
        l_files = {k: (v[1], v[2]) for k, v in self.left.rows_meta.items() if not v[0] and k != ".."}
        r_files = {k: (v[1], v[2]) for k, v in self.right.rows_meta.items() if not v[0] and k != ".."}
        self.left.marked.clear()
        self.right.marked.clear()
        # Tolerancja 2 s, bo systemy plików zapisują czas z różną dokładnością.
        tol = 2.0
        for name, (ls, lm) in l_files.items():
            if name not in r_files or lm > r_files[name][1] + tol or (abs(lm - r_files[name][1]) <= tol and ls != r_files[name][0]):
                self.left.marked.add(name)
        for name, (rs, rm) in r_files.items():
            if name not in l_files or rm > l_files[name][1] + tol or (abs(rm - l_files[name][1]) <= tol and rs != l_files[name][0]):
                self.right.marked.add(name)
        self.left.refresh(keep_name=self.left.current_name())
        self.right.refresh(keep_name=self.right.current_name())
        self.status_var.set(f"Porównanie — lewy: {len(self.left.marked)}, prawy: {len(self.right.marked)}")

    def choose_drive(self):
        c = self.colors
        # Toplevel to dodatkowe okno.
        win = tk.Toplevel(self)
        win.title("Wybierz dysk")
        win.configure(bg=c["BG_SURFACE"])
        win.transient(self)
        # Okno modalne: blokuje resztę programu do zamknięcia.
        win.grab_set()
        drives = list_drives()
        lb = tk.Listbox(
            win,
            width=48,
            height=min(10, max(4, len(drives))),
            bg=c["BG_PANEL"],
            fg=c["FG_MAIN"],
            selectbackground=c["BG_ACTIVE"],
            selectforeground="#FFFFFF",
            font=MONO_FONT,
            relief="flat",
        )
        lb.pack(padx=12, pady=12)
        for drv in drives:
            try:
                u = shutil.disk_usage(drv)
                row = f"{drv:<6} {u.free / (1024**3):6.1f} GB wolne / {u.total / (1024**3):6.1f} GB"
            except OSError:
                row = f"{drv:<6} niedostępny"
            lb.insert("end", row)
        lb.selection_set(0)

        def pick(_e=None):
            sel = lb.curselection()
            if sel:
                self.active.switch_drive(drives[sel[0]])
                self.status_var.set(f"Zmieniono dysk na: {drives[sel[0]]}")
            win.destroy()

        lb.bind("<Double-1>", pick)
        lb.bind("<Return>", pick)
        tk.Button(
            win,
            text="Wybierz",
            command=pick,
            bg=c["BG_ACTIVE"],
            fg="#FFFFFF",
            font=UI_BOLD,
            relief="flat",
            padx=16,
            pady=4,
        ).pack(pady=(0, 10))

    def _confirm_overwrite(self, count: int) -> bool:
        """Gdy coś miałoby zostać nadpisane, pyta o zgodę (domyślnie 'Nie')."""
        if not count:
            return True
        return messagebox.askyesno(
            "Nadpisywanie",
            f"Już istnieje: {count}. Nadpisać?",
            icon="warning",
            default="no",
            parent=self,
        )

    def _local_only(self, *panels) -> bool:
        """Blokuje operacje na plikach, gdy panel pokazuje listę zasobów sieciowych."""
        if any(p.virtual_mode is not None for p in panels):
            self.status_var.set("Najpierw otwórz folder w panelu (teraz widoczna jest lista sieciowa)")
            return False
        return True

    def copy_or_move(self, move: bool):
        if not self._local_only(self.left, self.right):
            return
        names = self.active.targets()
        if not names:
            return
        src_panel = self.active
        dst_panel = self.other_panel()
        label = f"{len(names)} elem." if len(names) > 1 else f"'{names[0]}'"
        verb_q = "Przenieść" if move else "Kopiować"
        if not messagebox.askyesno(verb_q, f"{verb_q} {label} do:\n{dst_panel.path}?", parent=self):
            return
        if src_panel.path != dst_panel.path and not self._confirm_overwrite(
            len(find_conflicts(dst_panel.path, names))
        ):
            return

        c = self.colors
        win = tk.Toplevel(self)
        win.title("Przenoszenie" if move else "Kopiowanie")
        win.geometry("540x185")
        win.configure(bg=c["BG_SURFACE"])
        win.transient(self)

        file_lbl = tk.Label(
            win, text="Przygotowywanie…", bg=c["BG_SURFACE"], fg=c["FG_MAIN"], font=UI_BOLD, anchor="w"
        )
        file_lbl.pack(fill="x", padx=14, pady=(12, 2))
        tk.Label(
            win, text=f"Cel: {dst_panel.path}", bg=c["BG_SURFACE"], fg=c["FG_MUTED"], font=UI_FONT, anchor="w"
        ).pack(fill="x", padx=14)
        pbar = ttk.Progressbar(win, maximum=100)
        pbar.pack(fill="x", padx=14, pady=12)
        info = tk.Label(
            win, text="0.0 / 0.0 MB", bg=c["BG_SURFACE"], fg=c["FG_MUTED"], font=MONO_SMALL, anchor="w"
        )
        info.pack(fill="x", padx=14)

        # Kopiowanie działa w wątku, a poll() co 120 ms odczytuje postęp.
        task = TransferTask(src_panel.path, dst_panel.path, names, move)
        tk.Button(
            win,
            text="Przerwij",
            width=12,
            command=lambda: setattr(task, "cancelled", True),
            bg=c["BG_BTN"],
            fg=c["FG_MAIN"],
            font=UI_BOLD,
            relief="flat",
            pady=4,
        ).pack(pady=10)
        # Zamknięcie okna krzyżykiem przerywa operację
        win.protocol("WM_DELETE_WINDOW", lambda: setattr(task, "cancelled", True))
        task.start()

        def poll():
            ratio = (task.copied_bytes / task.total_bytes) if task.total_bytes > 0 else 0.0
            pct = min(100.0, ratio * 100.0)
            pbar["value"] = pct
            rem = (
                (task.total_bytes - task.copied_bytes) / task.speed
                if (task.speed > 0 and task.total_bytes > 0)
                else 0
            )
            if task.current_file:
                file_lbl.configure(text=f"Plik: {task.current_file}")
            info.configure(
                text=f"{pct:5.1f}%   {task.copied_bytes / (1024**2):.1f} / {task.total_bytes / (1024**2):.1f} MB   "
                f"{task.speed / (1024**2):.1f} MB/s   Pozostało: {format_time(rem)}"
            )
            if task.done:
                src_panel.marked.clear()
                src_panel.refresh()
                dst_panel.refresh()
                verb = "Przeniesiono" if move else "Skopiowano"
                if task.cancelled:
                    self.status_var.set(f"Przerwano ({verb.lower()}: {task.done_items}/{len(names)})")
                elif task.error:
                    self.status_var.set(f"{verb}: {task.done_items}/{len(names)} (błąd: {task.error})")
                else:
                    self.status_var.set(f"{verb}: {task.done_items}")
                win.destroy()
            else:
                # after planuje wywołanie funkcji bez blokowania okna.
                win.after(120, poll)

        win.after(120, poll)

    def make_dir(self):
        if not self._local_only(self.active):
            return
        name = simpledialog.askstring("Nowy katalog", "Nazwa katalogu:", parent=self)
        if not name:
            return
        try:
            # F7: exist_ok=False zgłosi błąd, jeśli katalog już istnieje.
            os.makedirs(os.path.join(self.active.path, name), exist_ok=False)
            self.active.refresh(keep_name=name)
            self.status_var.set(f"Utworzono katalog: {name}")
        except OSError as exc:
            messagebox.showerror("Błąd", str(exc), parent=self)

    def delete_selected(self, use_trash: bool):
        names = self.active.targets()
        if not names:
            return
        label = f"{len(names)} elem." if len(names) > 1 else f"'{names[0]}'"
        prompt = f"Przenieść {label} do Kosza?" if use_trash else f"Usunąć trwale {label}?"
        if not messagebox.askyesno("Usuwanie", prompt, parent=self):
            return
        done = 0
        err = ""
        for name in names:
            target = os.path.join(self.active.path, name)
            try:
                if use_trash:
                    # Delete: do Kosza.
                    move_to_trash(target)
                elif os.path.isdir(target):
                    # F8: rmtree usuwa katalog z zawartością - bezpowrotnie!
                    shutil.rmtree(target)
                else:
                    os.remove(target)
                done += 1
            except OSError as exc:
                err = str(exc)
        self.active.marked.clear()
        self.active.refresh()
        verb = "Do Kosza" if use_trash else "Usunięto"
        self.status_var.set(f"{verb}: {done}" + (f" (błąd: {err})" if err else ""))

    def pack_selected(self):
        if not self._local_only(self.left, self.right):
            return
        names = self.active.targets()
        if not names:
            return
        default = (names[0] if len(names) == 1 else "archiwum") + ".zip"
        arch = simpledialog.askstring(
            "Pakowanie archiwum",
            "Nazwa (.zip / .tar.gz / .tar.xz):",
            initialvalue=default,
            parent=self,
        )
        if not arch:
            return
        lower = arch.lower()
        if not lower.endswith(ARCHIVE_SUFFIXES):
            arch += ".zip"
            lower = arch.lower()
        dst_panel = self.other_panel()
        archive_path = os.path.join(dst_panel.path, arch)
        # Archiwum nie może nadpisać pakowanego pliku ani powstać w pakowanym katalogu
        if any(is_inside(archive_path, os.path.join(self.active.path, n)) for n in names):
            messagebox.showerror(
                "Błąd pakowania", "Archiwum nie może powstać wewnątrz pakowanych danych.", parent=self
            )
            return
        if not self._confirm_overwrite(int(os.path.exists(archive_path))):
            return
        try:
            if lower.endswith(".zip"):
                # ZIP_DEFLATED włącza kompresję; os.walk przechodzi przez podkatalogi.
                with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                    for name in names:
                        full = os.path.join(self.active.path, name)
                        if os.path.isdir(full):
                            for root, _dirs, files in os.walk(full):
                                rel_root = os.path.relpath(root, self.active.path)
                                if not files:
                                    zf.write(root, rel_root)
                                for fname in files:
                                    fpath = os.path.join(root, fname)
                                    zf.write(fpath, os.path.relpath(fpath, self.active.path))
                        elif os.path.isfile(full):
                            zf.write(full, name)
            else:
                # Dla TAR wybieramy kompresję xz albo gzip.
                mode = "w:xz" if lower.endswith((".tar.xz", ".txz")) else "w:gz"
                with tarfile.open(archive_path, mode) as tf:
                    for name in names:
                        full = os.path.join(self.active.path, name)
                        if os.path.exists(full):
                            tf.add(full, arcname=name)
            self.active.marked.clear()
            self.active.refresh()
            dst_panel.refresh(keep_name=arch)
            self.status_var.set(f"Spakowano do: {arch}")
        except (OSError, zipfile.BadZipFile, tarfile.TarError) as exc:
            messagebox.showerror("Błąd pakowania", str(exc), parent=self)

    def unpack_selected(self):
        if not self._local_only(self.left, self.right):
            return
        cur = self.active.current_name()
        if (
            not cur
            or cur not in self.active.rows_meta
            or self.active.rows_meta[cur][0]
            or not is_supported_archive(cur)
        ):
            self.status_var.set("Zaznacz plik .zip, .tar.gz lub .tar.xz do rozpakowania")
            return
        dst_panel = self.other_panel()
        folder = archive_stem(cur)
        base_dir = os.path.realpath(os.path.join(dst_panel.path, folder))
        if not messagebox.askyesno("Rozpakowywanie", f"Rozpakować '{cur}' do:\n{base_dir}?", parent=self):
            return
        arch_path = os.path.join(self.active.path, cur)
        if not self._confirm_overwrite(count_unpack_conflicts(arch_path, dst_panel.path)):
            return
        try:
            os.makedirs(base_dir, exist_ok=True)
            if cur.lower().endswith(".zip"):
                with zipfile.ZipFile(arch_path, "r") as zf:
                    # Ochrona przed "Zip Slip": wpis typu ../../plik nie może wyjść poza katalog.
                    for member in zf.infolist():
                        target = os.path.realpath(os.path.join(base_dir, member.filename))
                        if os.path.commonpath([base_dir, target]) != base_dir:
                            raise ValueError(f"Niebezpieczna ścieżka: {member.filename}")
                    zf.extractall(base_dir)
            else:
                with tarfile.open(arch_path, "r:*") as tf:
                    for member in tf.getmembers():
                        # W TAR odrzucamy też dowiązania i pliki urządzeń.
                        if member.issym() or member.islnk() or member.isdev():
                            raise ValueError(f"Niedozwolony wpis: {member.name}")
                        target = os.path.realpath(os.path.join(base_dir, member.name))
                        if os.path.commonpath([base_dir, target]) != base_dir:
                            raise ValueError(f"Niebezpieczna ścieżka: {member.name}")
                    tf.extractall(base_dir)
            dst_panel.refresh(keep_name=folder)
            self.status_var.set(f"Rozpakowano do: {folder}")
        except (OSError, zipfile.BadZipFile, tarfile.TarError, ValueError) as exc:
            messagebox.showerror("Błąd rozpakowywania", str(exc), parent=self)

    # F3: podgląd tylko do odczytu.
    def view_selected(self):
        if self.active.virtual_mode is not None:
            return
        cur = self.active.current_name()
        if not cur or cur not in self.active.rows_meta or self.active.rows_meta[cur][0]:
            return
        filepath = os.path.join(self.active.path, cur)
        try:
            title, content = read_preview(filepath)
        except (OSError, zipfile.BadZipFile, tarfile.TarError, EOFError, ValueError) as exc:
            messagebox.showerror("Błąd odczytu", str(exc), parent=self)
            return
        c = self.colors
        win = tk.Toplevel(self)
        win.title(title)
        win.geometry("860x540")
        win.configure(bg=c["BG_PANEL"])
        txt = tk.Text(
            win,
            wrap="none",
            bg=c["BG_PANEL"],
            fg=c["FG_MAIN"],
            relief="flat",
            font=MONO_FONT,
            padx=10,
            pady=8,
        )
        txt.insert("1.0", content)
        txt.configure(state="disabled")
        txt.pack(fill="both", expand=True)
        win.bind("<Escape>", lambda _e: win.destroy())

    # F4: zewnętrzny edytor (zmienna EDITOR/VISUAL) albo wbudowane okno.
    def edit_selected(self):
        if self.active.virtual_mode is not None:
            return
        cur = self.active.current_name()
        if not cur or cur not in self.active.rows_meta or self.active.rows_meta[cur][0]:
            return
        filepath = os.path.join(self.active.path, cur)
        ext = os.environ.get("EDITOR") or os.environ.get("VISUAL")
        if ext:
            cmd = shlex.split(ext, posix=(os.name != "nt")) + [filepath]
            try:
                subprocess.Popen(cmd)
            except OSError as exc:
                messagebox.showerror("Błąd edytora", str(exc), parent=self)
            return
        try:
            with open(filepath, "rb") as f:
                raw = f.read(5 * 1024 * 1024 + 1)
            # Edytujemy tylko niewielkie pliki UTF-8, aby zapis niczego nie uszkodził
            if len(raw) > 5 * 1024 * 1024 or b"\x00" in raw:
                raise ValueError("Plik jest binarny lub większy niż 5 MB.")
            encoding = "utf-8-sig" if raw.startswith(b"\xef\xbb\xbf") else "utf-8"
            newline = "\r\n" if b"\r\n" in raw else "\n"
            content = raw.decode(encoding).replace("\r\n", "\n")
        except UnicodeDecodeError:
            messagebox.showerror("Edytor", "Plik nie jest w kodowaniu UTF-8.", parent=self)
            return
        except (OSError, ValueError) as exc:
            messagebox.showerror("Błąd odczytu", str(exc), parent=self)
            return
        c = self.colors
        win = tk.Toplevel(self)
        win.title(f"Edytor UTF-8: {cur}")
        win.geometry("860x540")
        win.configure(bg=c["BG_SURFACE"])
        txt = tk.Text(
            win,
            wrap="none",
            bg=c["BG_PANEL"],
            fg=c["FG_MAIN"],
            insertbackground=c["FG_MAIN"],
            relief="flat",
            font=MONO_FONT,
            padx=10,
            pady=8,
        )
        txt.configure(undo=True)
        txt.insert("1.0", content)
        txt.edit_reset()
        txt.edit_modified(False)
        txt.pack(fill="both", expand=True)

        def save(_e=None):
            try:
                with open(filepath, "w", encoding=encoding, newline=newline) as f:
                    f.write(txt.get("1.0", "end-1c"))
                txt.edit_modified(False)
                self.status_var.set(f"Zapisano: {cur}")
                self.left.refresh(keep_name=self.left.current_name())
                self.right.refresh(keep_name=self.right.current_name())
            except OSError as exc:
                messagebox.showerror("Błąd zapisu", str(exc), parent=win)
            return "break"

        tk.Button(
            win,
            text="Zapisz (Ctrl+S)",
            command=save,
            bg=c["BG_ACTIVE"],
            fg="#FFFFFF",
            font=UI_BOLD,
            relief="flat",
            pady=6,
        ).pack(fill="x")
        win.bind("<Control-s>", save)
        def close(_e=None):
            if txt.edit_modified():
                answer = messagebox.askyesnocancel("Edytor", "Zapisać zmiany?", parent=win)
                if answer is None:
                    return
                if answer:
                    save()
                    if txt.edit_modified():  # zapis się nie udał
                        return
            win.destroy()

        win.bind("<Escape>", close)
        win.protocol("WM_DELETE_WINDOW", close)

    # F9/F10: okno postępu pobierania z pauzą i przerwaniem.
    def _run_download(self, task: DownloadTask):
        if not self._confirm_overwrite(int(os.path.exists(task.dest_path))):
            return
        c = self.colors
        win = tk.Toplevel(self)
        win.title("Pobieranie")
        win.geometry("540x195")
        win.configure(bg=c["BG_SURFACE"])
        win.transient(self)
        tk.Label(
            win, text=f"Plik: {task.filename}", bg=c["BG_SURFACE"], fg=c["FG_MAIN"], font=UI_BOLD, anchor="w"
        ).pack(fill="x", padx=14, pady=(12, 2))
        tk.Label(
            win, text=f"Katalog: {task.dest_dir}", bg=c["BG_SURFACE"], fg=c["FG_MUTED"], font=UI_FONT, anchor="w"
        ).pack(fill="x", padx=14)
        pbar = ttk.Progressbar(win, maximum=100)
        pbar.pack(fill="x", padx=14, pady=12)
        info = tk.Label(win, text="Łączenie…", bg=c["BG_SURFACE"], fg=c["FG_MUTED"], font=MONO_SMALL, anchor="w")
        info.pack(fill="x", padx=14)

        btns = tk.Frame(win, bg=c["BG_SURFACE"])
        btns.pack(pady=12)
        pause_btn = tk.Button(
            btns, text="Wstrzymaj", width=12, bg=c["BG_BTN"], fg=c["FG_MAIN"], font=UI_BOLD, relief="flat", pady=4
        )
        pause_btn.pack(side="left", padx=6)

        def toggle_pause():
            task.paused = not task.paused
            pause_btn.configure(text="Wznów" if task.paused else "Wstrzymaj")

        pause_btn.configure(command=toggle_pause)
        tk.Button(
            btns,
            text="Przerwij",
            width=12,
            command=lambda: setattr(task, "cancelled", True),
            bg=c["BG_BTN"],
            fg=c["FG_MAIN"],
            font=UI_BOLD,
            relief="flat",
            pady=4,
        ).pack(side="left", padx=6)
        win.protocol("WM_DELETE_WINDOW", lambda: setattr(task, "cancelled", True))
        try:
            task.start()
        except OSError as exc:
            win.destroy()
            messagebox.showerror("Błąd pobierania", str(exc), parent=self)
            return

        def poll():
            ratio = (task.downloaded / task.total) if task.total > 0 else 0.0
            pbar["value"] = min(100.0, ratio * 100.0)
            rem = ((task.total - task.downloaded) / task.speed) if (task.speed > 0 and task.total > 0) else 0
            info.configure(
                text=f"{task.downloaded / (1024**2):.1f} / {task.total / (1024**2):.1f} MB   "
                f"Prędkość: {task.speed / (1024**2):.1f} MB/s   Pozostało: {format_time(rem)}"
            )
            if task.done:
                self.left.refresh()
                self.right.refresh()
                self.status_var.set(
                    f"Zapisano: {task.filename}"
                    if not task.error and not task.cancelled
                    else f"W kolejce (F10): {task.filename}"
                )
                win.destroy()
                if task.error and not task.cancelled:
                    messagebox.showerror("Błąd pobierania", task.error, parent=self)
            else:
                win.after(150, poll)

        win.after(150, poll)

    def start_url_download(self):
        if not self._local_only(self.active):
            return
        url = simpledialog.askstring("Pobieranie z URL", "Wklej adres URL:", parent=self)
        if url:
            self._run_download(DownloadTask(url, self.active.path))

    def show_queue(self):
        c = self.colors
        win = tk.Toplevel(self)
        win.title("Kolejka pobrań (JSON)")
        win.geometry("640x320")
        win.configure(bg=c["BG_SURFACE"])
        win.transient(self)
        lb = tk.Listbox(
            win,
            bg=c["BG_PANEL"],
            fg=c["FG_MAIN"],
            selectbackground=c["BG_ACTIVE"],
            selectforeground="#FFFFFF",
            font=MONO_FONT,
            relief="flat",
        )
        lb.pack(fill="both", expand=True, padx=12, pady=12)

        def reload_list():
            lb.delete(0, "end")
            items = load_queue()
            for entry in items:
                part = os.path.join(entry["dest_dir"], entry["filename"] + ".part")
                mb = (os.path.getsize(part) / (1024**2)) if os.path.exists(part) else 0.0
                lb.insert("end", f"{entry['filename']} ({mb:.1f} MB) -> {entry['dest_dir']}")
            return items

        reload_list()

        def resume():
            items_now = load_queue()
            sel = lb.curselection()
            if sel:
                e = items_now[sel[0]]
                win.destroy()
                self._run_download(DownloadTask(e["url"], e["dest_dir"], e.get("filename", "")))

        def remove():
            items_now = load_queue()
            sel = lb.curselection()
            if sel:
                e = items_now[sel[0]]
                remove_queue_entry(e["url"], e["dest_dir"])
                reload_list()

        row = tk.Frame(win, bg=c["BG_SURFACE"])
        row.pack(pady=(0, 10))
        tk.Button(
            row,
            text="Wznów",
            width=12,
            command=resume,
            bg=c["BG_ACTIVE"],
            fg="#FFFFFF",
            font=UI_BOLD,
            relief="flat",
            pady=4,
        ).pack(side="left", padx=6)
        tk.Button(
            row,
            text="Usuń wpis",
            width=12,
            command=remove,
            bg=c["BG_BTN"],
            fg=c["FG_MAIN"],
            font=UI_BOLD,
            relief="flat",
            pady=4,
        ).pack(side="left", padx=6)

    def show_help(self):
        messagebox.showinfo(
            "Pomoc — skróty",
            "TAB / klik: przełącz panel\n"
            "Enter / 2x klik: wejdź do katalogu / udziału SMB\n"
            "Backspace / przycisk ↑: poziom wyżej\n"
            "Insert / Spacja, +, -, *: zaznaczanie\n"
            "Ctrl+F / Esc: filtr panelu i czyszczenie\n"
            "Ctrl+T: przełącz jasny / ciemny motyw\n"
            "Alt+D / pasek dysków: zmiana dysku (Pulpit, Pobrane, Sieć)\n"
            "Alt+C: porównaj katalogi\n"
            "Ctrl+1 / Ctrl+2 / Ctrl+3: sortuj (Nazwa / Rozmiar / Data)\n"
            "Alt+S / klik w nagłówek: zmiana sortowania\n"
            "F3 / F4: podgląd (UTF-8, ZIP, TAR) / edycja\n"
            "F5 / F6 / F7: kopiuj / przenieś (z postępem) / nowy katalog\n"
            "Delete / F8: Kosz / usuń trwale\n"
            "Alt+Z / Alt+U: pakuj / rozpakuj do folderu o nazwie archiwum\n"
            "F9 / F10: pobieranie z URL / kolejka JSON\n"
            "Ctrl+R: odśwież oba panele   |   Ctrl+Q: wyjście",
            parent=self,
        )

    # Zapisz ścieżki, sortowanie i motyw, po czym zamknij okno.
    def on_close(self):
        save_config(self.left, self.right, self.theme_name)
        self.destroy()


if __name__ == "__main__":
    app = NCCloneApp()
    # mainloop czeka na zdarzenia i wywołuje powiązane funkcje.
    app.mainloop()
