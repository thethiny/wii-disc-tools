"""Tkinter GUI for the Wii Disc Image Converter."""
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import threading
import os
import time

from .converter import (detect_format, convert, ConversionOptions, CONVERTERS)
from .discinfo import (get_region, get_game_name, get_disc_id, is_dual_layer,
                       format_template)
from .rvz import COMP_NONE, COMP_BZIP2, COMP_LZMA, COMP_ZSTD

SUPPORTED_EXTS = {'.iso', '.wbfs', '.rvz'}
FORMATS = ['ISO', 'WBFS', 'RVZ']
COMP_OPTIONS = {'none': COMP_NONE, 'bzip2': COMP_BZIP2,
                'lzma': COMP_LZMA, 'zstd': COMP_ZSTD}


class DiscEntry:
    def __init__(self, path):
        self.path = path
        self.filename = os.path.basename(path)
        self.folder = os.path.dirname(path)
        self.ext = os.path.splitext(path)[1].lower()
        self.format = detect_format(path) or '?'
        self.disc_id = ''
        self.game_name = ''
        self.region = ''
        self.disc_size = 0
        self.dual_layer = False
        self.multi_disc = False
        self.supported = True
        self.error = ''
        self._read_header()

    def _read_header(self):
        try:
            if self.format == 'WBFS':
                from .wbfs import WbfsReader
                with WbfsReader(self.path) as r:
                    self.disc_id = r.disc_id
                    self.game_name = r.disc_name
                    self.disc_size = r.disc_size
                    self.dual_layer = is_dual_layer(r.disc_size)
                    # Multi-disc: check if file has >1 disc slot occupied
                    # For now, single-disc files are all we see
            elif self.format == 'ISO':
                from .iso import IsoReader
                with IsoReader(self.path) as r:
                    self.disc_id = r.disc_id
                    self.game_name = r.disc_name
                    self.disc_size = r.disc_size
                    self.dual_layer = is_dual_layer(r.disc_size)
            elif self.format == 'RVZ':
                from .rvz import RvzReader
                with RvzReader(self.path) as r:
                    self.disc_id = r.disc_id
                    self.game_name = r.disc_name
                    self.disc_size = r.disc_size
                    self.dual_layer = is_dual_layer(r.disc_size)
            self.region = get_region(self.disc_id)
        except Exception as e:
            self.error = str(e)
            self.supported = False

    @property
    def size_str(self):
        gb = self.disc_size / (1024 ** 3)
        return f"{gb:.2f} GB"

    @property
    def status_str(self):
        parts = [self.format]
        if self.dual_layer:
            parts.append('DL')
        if self.multi_disc:
            parts.append('MULTI-DISC')
        if not self.supported:
            parts.append('UNSUPPORTED')
        return ' | '.join(parts)


class WiiToolsGUI:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("Wii Disc Image Converter")
        self.root.geometry("900x620")
        self.root.minsize(750, 500)
        self.root.configure(bg='#15202B')

        self._style = ttk.Style()
        self._style.theme_use('clam')
        self._configure_theme()

        self.entries = {}       # tree item id -> DiscEntry
        self.folders = {}       # tree item id -> folder path
        self.checked = set()    # set of tree item ids that are checked
        self._cancel_flag = False
        self._thread = None
        self._last_output_dir = ''
        self._last_load_dir = ''

        self._build_menu()
        self._build_ui()

    # ---- Theme ----

    def _configure_theme(self):
        s = self._style
        bg = '#15202B'
        fg = '#E7E9EA'
        fg_dim = '#8B98A5'
        accent = '#1DA1F2'
        surface = '#192734'
        border = '#38444D'
        green = '#00BA7C'
        yellow = '#FFAD1F'
        red = '#F4212E'

        s.configure('.', background=bg, foreground=fg, fieldbackground=surface,
                    bordercolor=border, troughcolor=surface)
        s.configure('TFrame', background=bg)
        s.configure('TLabel', background=bg, foreground=fg, font=('Segoe UI', 10))
        s.configure('TButton', background=surface, foreground=fg,
                    font=('Segoe UI', 10, 'bold'), padding=(12, 6),
                    bordercolor=border)
        s.map('TButton',
              background=[('active', accent), ('disabled', '#1B2836')],
              foreground=[('active', '#FFFFFF'), ('disabled', '#536471')])
        s.configure('Accent.TButton', background=accent, foreground='#FFFFFF')
        s.map('Accent.TButton',
              background=[('active', '#1A8CD8'), ('disabled', '#1B2836')],
              foreground=[('active', '#FFFFFF'), ('disabled', '#536471')])
        s.configure('TCheckbutton', background=bg, foreground=fg,
                    font=('Segoe UI', 10))
        s.configure('TCombobox', fieldbackground=surface, foreground=fg)
        s.configure('TEntry', fieldbackground=surface, foreground=fg)
        s.configure('TLabelframe', background=bg, foreground=accent,
                    font=('Segoe UI', 10, 'bold'))
        s.configure('TLabelframe.Label', background=bg, foreground=accent)
        s.configure('Header.TLabel', font=('Segoe UI', 13, 'bold'),
                    foreground=accent)
        s.configure('Info.TLabel', foreground=fg_dim, font=('Segoe UI', 9))
        s.configure('Preview.TLabel', foreground=green, font=('Segoe UI', 9))
        s.configure('Status.TLabel', foreground=yellow, font=('Segoe UI', 9))
        s.configure('green.Horizontal.TProgressbar',
                    troughcolor=surface, background=accent)

        s.configure('Treeview', background=surface, foreground=fg,
                    fieldbackground=surface, font=('Segoe UI', 10),
                    rowheight=24)
        s.configure('Treeview.Heading', background='#1B2836', foreground=fg_dim,
                    font=('Segoe UI', 10, 'bold'))
        s.map('Treeview', background=[('selected', '#253341')],
              foreground=[('selected', '#FFFFFF')])

    # ---- Menu Bar ----

    def _build_menu(self):
        menubar = tk.Menu(self.root, bg='#192734', fg='#E7E9EA',
                          activebackground='#1DA1F2', activeforeground='#FFFFFF',
                          relief='flat')

        file_menu = tk.Menu(menubar, tearoff=0, bg='#192734', fg='#E7E9EA',
                            activebackground='#1DA1F2', activeforeground='#FFFFFF')
        file_menu.add_command(label="Load File...", command=self._load_file,
                              accelerator="Ctrl+O")
        file_menu.add_command(label="Load Folder...", command=self._load_folder,
                              accelerator="Ctrl+Shift+O")
        file_menu.add_separator()
        file_menu.add_command(label="Exit", command=self.root.quit)
        menubar.add_cascade(label="File", menu=file_menu)

        edit_menu = tk.Menu(menubar, tearoff=0, bg='#192734', fg='#E7E9EA',
                            activebackground='#1DA1F2', activeforeground='#FFFFFF')
        edit_menu.add_command(label="Select All", command=self._select_all,
                              accelerator="Ctrl+A")
        edit_menu.add_command(label="Deselect All", command=self._deselect_all)
        edit_menu.add_separator()
        edit_menu.add_command(label="Remove Selected", command=self._remove_selected,
                              accelerator="Del")
        menubar.add_cascade(label="Edit", menu=edit_menu)

        convert_menu = tk.Menu(menubar, tearoff=0, bg='#313244', fg='#cdd6f4',
                               activebackground='#89b4fa', activeforeground='#1e1e2e')
        for fmt in FORMATS:
            convert_menu.add_command(label=f"Convert to {fmt}",
                                     command=lambda f=fmt: self._start_convert(f))
        menubar.add_cascade(label="Convert", menu=convert_menu)

        self.root.config(menu=menubar)

        self.root.bind('<Control-o>', lambda e: self._load_file())
        self.root.bind('<Control-O>', lambda e: self._load_folder())
        self.root.bind('<Control-a>', lambda e: self._select_all())
        self.root.bind('<Delete>', lambda e: self._remove_selected())

    # ---- Main UI ----

    def _build_ui(self):
        # Title
        ttk.Label(self.root, text="Wii Disc Image Converter",
                  style='Header.TLabel').pack(pady=(10, 4))

        # Tree frame
        tree_frame = ttk.Frame(self.root)
        tree_frame.pack(fill='both', expand=True, padx=12, pady=(4, 4))

        cols = ('format', 'title', 'region', 'size', 'status')
        self.tree = ttk.Treeview(tree_frame, columns=cols, show='tree headings',
                                 selectmode='extended')
        self.tree.heading('#0', text='File', anchor='w')
        self.tree.heading('format', text='Format', anchor='w')
        self.tree.heading('title', text='Game Title', anchor='w')
        self.tree.heading('region', text='Region', anchor='center')
        self.tree.heading('size', text='Size', anchor='e')
        self.tree.heading('status', text='Status', anchor='w')

        self.tree.column('#0', width=280, minwidth=150)
        self.tree.column('format', width=55, minwidth=45)
        self.tree.column('title', width=200, minwidth=100)
        self.tree.column('region', width=55, minwidth=45, anchor='center')
        self.tree.column('size', width=70, minwidth=50, anchor='e')
        self.tree.column('status', width=130, minwidth=80)

        vsb = ttk.Scrollbar(tree_frame, orient='vertical', command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.pack(side='left', fill='both', expand=True)
        vsb.pack(side='right', fill='y')

        self.tree.bind('<Button-1>', self._on_tree_click)
        self.tree.bind('<Button-3>', self._on_right_click)

        self.tree.tag_configure('checked', foreground='#00BA7C')
        self.tree.tag_configure('unchecked', foreground='#E7E9EA')
        self.tree.tag_configure('unsupported', foreground='#536471')
        self.tree.tag_configure('dual_layer', foreground='#FFAD1F')
        self.tree.tag_configure('folder', foreground='#1DA1F2')

        # Bottom panel
        bot = ttk.Frame(self.root)
        bot.pack(fill='x', padx=12, pady=(0, 4))

        # Output options
        opts_frame = ttk.LabelFrame(bot, text=" Output ")
        opts_frame.pack(fill='x', pady=(0, 4))

        row1 = ttk.Frame(opts_frame)
        row1.pack(fill='x', padx=8, pady=2)
        ttk.Label(row1, text="Folder:").pack(side='left')
        self.folder_tmpl_var = tk.StringVar(
            value='{GAMENAME} ({REGION}) [{TITLEID}]')
        self.folder_tmpl_entry = ttk.Entry(row1, textvariable=self.folder_tmpl_var,
                                           width=40)
        self.folder_tmpl_entry.pack(side='left', padx=(4, 8))
        ttk.Label(row1, text="File:").pack(side='left')
        self.file_tmpl_var = tk.StringVar(value='{TITLEID}.{FORMAT}')
        self.file_tmpl_entry = ttk.Entry(row1, textvariable=self.file_tmpl_var,
                                         width=24)
        self.file_tmpl_entry.pack(side='left', padx=(4, 0))

        self.folder_tmpl_var.trace_add('write', lambda *a: self._update_preview())
        self.file_tmpl_var.trace_add('write', lambda *a: self._update_preview())

        row2 = ttk.Frame(opts_frame)
        row2.pack(fill='x', padx=8, pady=(0, 2))
        ttk.Label(row2, text="Preview:").pack(side='left')
        self.preview_var = tk.StringVar(value='')
        ttk.Label(row2, textvariable=self.preview_var,
                  style='Preview.TLabel').pack(side='left', padx=4)

        row3 = ttk.Frame(opts_frame)
        row3.pack(fill='x', padx=8, pady=(0, 4))
        self.junk_var = tk.BooleanVar(value=False)
        self.junk_check = ttk.Checkbutton(row3,
                                          text="Regenerate junk data (for ISO output)",
                                          variable=self.junk_var)
        self.junk_check.pack(side='left')

        ttk.Label(row3, text="Compression:").pack(side='left', padx=(16, 0))
        self.comp_var = tk.StringVar(value='zstd')
        self.comp_combo = ttk.Combobox(row3, textvariable=self.comp_var,
                                       values=list(COMP_OPTIONS.keys()),
                                       state='readonly', width=7)
        self.comp_combo.pack(side='left', padx=4)
        ttk.Label(row3, text="Lvl:").pack(side='left')
        self.level_var = tk.IntVar(value=5)
        self.level_spin = ttk.Spinbox(row3, from_=1, to=22,
                                      textvariable=self.level_var, width=3)
        self.level_spin.pack(side='left', padx=4)

        # Progress
        self.progress_var = tk.DoubleVar(value=0.0)
        self.progress_bar = ttk.Progressbar(
            bot, variable=self.progress_var, maximum=100,
            style='green.Horizontal.TProgressbar')
        self.progress_bar.pack(fill='x', pady=(4, 2))

        self.status_var = tk.StringVar(value="Ready — load files via File menu")
        ttk.Label(bot, textvariable=self.status_var,
                  style='Status.TLabel').pack(anchor='w')

    # ---- Right-click context menu ----

    def _menu_kwargs(self):
        return dict(tearoff=0, bg='#192734', fg='#E7E9EA',
                    activebackground='#1DA1F2', activeforeground='#FFFFFF')

    def _on_right_click(self, event):
        iid = self.tree.identify_row(event.y)

        # Select the row under cursor if not already selected
        if iid and iid not in self.tree.selection():
            self.tree.selection_set(iid)

        menu = tk.Menu(self.root, **self._menu_kwargs())

        has_items = bool(self.entries)
        has_selection = bool(self.tree.selection()) or bool(self.checked)
        on_entry = iid in self.entries if iid else False
        on_folder = iid in self.folders if iid else False
        entry = self.entries.get(iid) if on_entry else None

        # -- File section --
        menu.add_command(label="Load File...", command=self._load_file)
        menu.add_command(label="Load Folder...", command=self._load_folder)
        menu.add_separator()

        # -- Selection section --
        menu.add_command(label="Select All", command=self._select_all,
                         state='normal' if has_items else 'disabled')
        menu.add_command(label="Deselect All", command=self._deselect_all,
                         state='normal' if self.checked else 'disabled')

        if on_entry and entry:
            if iid in self.checked:
                menu.add_command(label=f"Deselect \"{entry.game_name}\"",
                                 command=lambda: self._toggle_item(iid) or
                                         self._update_folder_checks() or
                                         self._update_preview())
            elif entry.supported and not entry.multi_disc:
                menu.add_command(label=f"Select \"{entry.game_name}\"",
                                 command=lambda: self._toggle_item(iid) or
                                         self._update_folder_checks() or
                                         self._update_preview())
        elif on_folder:
            folder_name = os.path.basename(self.folders[iid])
            menu.add_command(label=f"Toggle \"{folder_name}\"",
                             command=lambda: self._toggle_folder(iid) or
                                     self._update_folder_checks() or
                                     self._update_preview())

        menu.add_separator()

        # -- Convert section --
        convert_sub = tk.Menu(menu, **self._menu_kwargs())
        n_selected = len(self._get_selected_entries())
        for fmt in FORMATS:
            label = f"to {fmt}"
            if n_selected > 0:
                label += f"  ({n_selected} file{'s' if n_selected > 1 else ''})"
            convert_sub.add_command(
                label=label,
                command=lambda f=fmt: self._start_convert(f),
                state='normal' if n_selected > 0 else 'disabled')
        menu.add_cascade(label="Convert", menu=convert_sub,
                         state='normal' if n_selected > 0 else 'disabled')

        menu.add_separator()

        # -- Remove section --
        if on_entry and entry:
            menu.add_command(label=f"Remove \"{entry.game_name}\"",
                             command=self._remove_selected)
        elif on_folder:
            folder_name = os.path.basename(self.folders[iid])
            menu.add_command(label=f"Remove \"{folder_name}\" and contents",
                             command=self._remove_selected)
        else:
            menu.add_command(label="Remove Selected",
                             command=self._remove_selected,
                             state='normal' if has_selection else 'disabled')

        # -- Info section (context-aware) --
        if on_entry and entry:
            menu.add_separator()
            info_sub = tk.Menu(menu, **self._menu_kwargs())
            info_sub.add_command(label=f"ID: {entry.disc_id}", state='disabled')
            info_sub.add_command(label=f"Title: {entry.game_name}", state='disabled')
            info_sub.add_command(label=f"Region: {entry.region}", state='disabled')
            info_sub.add_command(label=f"Format: {entry.format}", state='disabled')
            info_sub.add_command(label=f"Size: {entry.size_str}", state='disabled')
            if entry.dual_layer:
                info_sub.add_command(label="Dual Layer", state='disabled')
            if entry.multi_disc:
                info_sub.add_command(label="Multi-Disc (unsupported)",
                                     state='disabled')
            menu.add_cascade(label="Info", menu=info_sub)

        menu.tk_popup(event.x_root, event.y_root)

    # ---- Loading ----

    def _load_file(self):
        paths = filedialog.askopenfilenames(
            title="Select disc images",
            filetypes=[("Wii images", "*.iso;*.wbfs;*.rvz"),
                       ("All files", "*.*")],
            initialdir=self._last_load_dir or None)
        if paths:
            self._last_load_dir = os.path.dirname(paths[0])
            for p in paths:
                self._add_entry(p, parent='')

    def _load_folder(self):
        folder = filedialog.askdirectory(
            title="Select folder to scan",
            initialdir=self._last_load_dir or None)
        if folder:
            self._last_load_dir = folder
            self._scan_folder(folder)

    def _scan_folder(self, folder):
        found = []
        for root, dirs, files in os.walk(folder):
            for f in files:
                if os.path.splitext(f)[1].lower() in SUPPORTED_EXTS:
                    found.append(os.path.join(root, f))

        if not found:
            messagebox.showinfo("No files", "No ISO, WBFS, or RVZ files found.")
            return

        folder_name = os.path.basename(folder)
        folder_id = self.tree.insert('', 'end', text=f'☐ {folder_name}',
                                      values=('', '', '', '', f'{len(found)} files'),
                                      tags=('folder', 'unchecked'))
        self.folders[folder_id] = folder

        self.status_var.set(f"Scanning {len(found)} files...")
        self.root.update()

        for p in sorted(found):
            self._add_entry(p, parent=folder_id)

        self.status_var.set(f"Loaded {len(found)} files from {folder_name}")

    def _add_entry(self, path, parent=''):
        for iid, entry in self.entries.items():
            if entry.path == path:
                return

        entry = DiscEntry(path)

        if not entry.supported:
            tag = 'unsupported'
        elif entry.dual_layer:
            tag = 'dual_layer'
        else:
            tag = 'unchecked'

        display_name = entry.filename
        status = entry.status_str
        if entry.multi_disc:
            status += ' ⚠'
        if entry.error:
            status = f'ERR: {entry.error[:30]}'

        iid = self.tree.insert(parent, 'end',
                                text=f'☐ {display_name}',
                                values=(entry.format,
                                        entry.game_name,
                                        entry.region,
                                        entry.size_str,
                                        status),
                                tags=(tag,))
        self.entries[iid] = entry

        if entry.supported and not entry.multi_disc:
            self.checked.add(iid)
            self.tree.item(iid, text=f'☑ {display_name}', tags=('checked',))
            if entry.dual_layer:
                self.tree.item(iid, tags=('checked', 'dual_layer'))

        self._update_folder_checks()
        self._update_preview()

    # ---- Check/uncheck ----

    def _on_tree_click(self, event):
        region = self.tree.identify_region(event.x, event.y)
        if region != 'tree':
            return

        iid = self.tree.identify_row(event.y)
        if not iid:
            return

        if iid in self.folders:
            self._toggle_folder(iid)
        elif iid in self.entries:
            entry = self.entries[iid]
            if not entry.supported or entry.multi_disc:
                return
            self._toggle_item(iid)

        self._update_folder_checks()
        self._update_preview()

    def _toggle_item(self, iid):
        entry = self.entries[iid]
        if iid in self.checked:
            self.checked.discard(iid)
            tag = 'dual_layer' if entry.dual_layer else 'unchecked'
            self.tree.item(iid, text=f'☐ {entry.filename}', tags=(tag,))
        else:
            self.checked.add(iid)
            tags = ['checked']
            if entry.dual_layer:
                tags.append('dual_layer')
            self.tree.item(iid, text=f'☑ {entry.filename}', tags=tuple(tags))

    def _toggle_folder(self, folder_id):
        children = self.tree.get_children(folder_id)
        selectable = [c for c in children
                      if c in self.entries and self.entries[c].supported
                      and not self.entries[c].multi_disc]
        all_checked = all(c in self.checked for c in selectable)

        if all_checked:
            for c in selectable:
                self.checked.discard(c)
                e = self.entries[c]
                tag = 'dual_layer' if e.dual_layer else 'unchecked'
                self.tree.item(c, text=f'☐ {e.filename}', tags=(tag,))
        else:
            for c in selectable:
                self.checked.add(c)
                e = self.entries[c]
                tags = ['checked']
                if e.dual_layer:
                    tags.append('dual_layer')
                self.tree.item(c, text=f'☑ {e.filename}', tags=tuple(tags))

    def _update_folder_checks(self):
        for fid in self.folders:
            children = self.tree.get_children(fid)
            selectable = [c for c in children
                          if c in self.entries and self.entries[c].supported]
            if not selectable:
                continue
            n_checked = sum(1 for c in selectable if c in self.checked)
            folder_name = os.path.basename(self.folders[fid])
            if n_checked == 0:
                sym = '☐'
            elif n_checked == len(selectable):
                sym = '☑'
            else:
                sym = '▣'
            self.tree.item(fid, text=f'{sym} {folder_name}')

    # ---- Select/deselect/remove ----

    def _select_all(self):
        for iid, entry in self.entries.items():
            if entry.supported and not entry.multi_disc:
                self.checked.add(iid)
                tags = ['checked']
                if entry.dual_layer:
                    tags.append('dual_layer')
                self.tree.item(iid, text=f'☑ {entry.filename}',
                               tags=tuple(tags))
        self._update_folder_checks()
        self._update_preview()

    def _deselect_all(self):
        for iid in list(self.checked):
            if iid in self.entries:
                e = self.entries[iid]
                tag = 'dual_layer' if e.dual_layer else 'unchecked'
                self.tree.item(iid, text=f'☐ {e.filename}', tags=(tag,))
        self.checked.clear()
        self._update_folder_checks()
        self._update_preview()

    def _remove_selected(self):
        sel = list(self.tree.selection())
        if not sel:
            sel = [iid for iid in self.checked]

        to_delete = set()
        for iid in sel:
            if iid in self.folders:
                for child in self.tree.get_children(iid):
                    to_delete.add(child)
                    self.entries.pop(child, None)
                    self.checked.discard(child)
                to_delete.add(iid)
                self.folders.pop(iid, None)
            elif iid in self.entries:
                to_delete.add(iid)
                self.entries.pop(iid, None)
                self.checked.discard(iid)

        for iid in to_delete:
            if self.tree.exists(iid):
                self.tree.delete(iid)

        self._update_preview()

    # ---- Output preview ----

    def _update_preview(self, target_fmt=None):
        first = self._first_checked_entry()
        if not first:
            self.preview_var.set('')
            return

        fmt = target_fmt or 'wbfs'
        folder = format_template(self.folder_tmpl_var.get(),
                                 first.disc_id, first.game_name,
                                 first.region, fmt)
        fname = format_template(self.file_tmpl_var.get(),
                                first.disc_id, first.game_name,
                                first.region, fmt)
        self.preview_var.set(f'{folder}/{fname}')

    def _first_checked_entry(self):
        for iid in self.checked:
            if iid in self.entries:
                return self.entries[iid]
        return None

    # ---- Conversion ----

    def _get_selected_entries(self):
        return [(iid, self.entries[iid]) for iid in self.checked
                if iid in self.entries and self.entries[iid].supported]

    def _start_convert(self, target_fmt):
        selected = self._get_selected_entries()
        if not selected:
            messagebox.showinfo("Nothing selected",
                                "No files selected for conversion.")
            return

        if self._thread and self._thread.is_alive():
            messagebox.showinfo("Busy", "A conversion is already running.")
            return

        # Determine output directory
        if self._last_output_dir and os.path.isdir(self._last_output_dir):
            default_dir = self._last_output_dir
        elif self._last_load_dir:
            default_dir = os.path.join(self._last_load_dir, 'output')
        else:
            default_dir = os.path.join(os.getcwd(), 'output')

        out_dir = filedialog.askdirectory(
            title="Select output directory",
            initialdir=default_dir)
        if not out_dir:
            return
        self._last_output_dir = out_dir

        # Build output paths and check collisions
        jobs = []
        collisions = []
        fmt_lower = target_fmt.lower()

        for iid, entry in selected:
            folder_name = format_template(self.folder_tmpl_var.get(),
                                          entry.disc_id, entry.game_name,
                                          entry.region, fmt_lower)
            file_name = format_template(self.file_tmpl_var.get(),
                                        entry.disc_id, entry.game_name,
                                        entry.region, fmt_lower)
            out_folder = os.path.join(out_dir, folder_name)
            out_path = os.path.join(out_folder, file_name)

            if os.path.exists(out_path):
                collisions.append(out_path)

            jobs.append((entry, out_folder, out_path))

        if collisions:
            n = len(collisions)
            msg = f"{n} output file{'s' if n > 1 else ''} already exist"
            if n <= 5:
                msg += ":\n\n" + "\n".join(os.path.basename(c) for c in collisions)
            msg += "\n\nOverwrite?"
            if not messagebox.askyesno("Files exist", msg):
                return

        # Build options
        opts = ConversionOptions()
        opts.comp_type = COMP_OPTIONS.get(self.comp_var.get(), COMP_ZSTD)
        opts.comp_level = self.level_var.get()
        opts.regen_junk = self.junk_var.get()

        self._cancel_flag = False
        self.progress_var.set(0)
        self._set_converting(True)

        self._thread = threading.Thread(
            target=self._run_batch, args=(jobs, target_fmt, opts),
            daemon=True)
        self._thread.start()

    def _run_batch(self, jobs, target_fmt, opts):
        total_jobs = len(jobs)
        t0 = time.time()

        for ji, (entry, out_folder, out_path) in enumerate(jobs):
            if self._cancel_flag:
                self.root.after(0, self._done, "Cancelled", True)
                return

            self.root.after(0, self._update_status,
                            f"[{ji+1}/{total_jobs}] {entry.game_name}...")

            os.makedirs(out_folder, exist_ok=True)

            try:
                src_fmt = entry.format
                if src_fmt == target_fmt:
                    # Same-to-same: rebuild/repair
                    self._rebuild(entry, out_path, target_fmt, opts)
                else:
                    for done, total, msg in convert(
                            entry.path, out_path, target_fmt, opts,
                            cancel=lambda: self._cancel_flag):
                        pct = ((ji + done / max(total, 1)) / total_jobs) * 100
                        self.root.after(0, self._update_progress, pct, msg)
            except Exception as e:
                self.root.after(0, self._update_status,
                                f"Error on {entry.filename}: {e}")
                time.sleep(2)
                continue

            pct = ((ji + 1) / total_jobs) * 100
            self.root.after(0, self._update_progress, pct, "")

        elapsed = time.time() - t0
        self.root.after(0, self._done,
                        f"Converted {total_jobs} file{'s' if total_jobs > 1 else ''} "
                        f"in {elapsed:.1f}s", False)

    def _rebuild(self, entry, out_path, fmt, opts):
        if fmt == 'WBFS':
            # Read WBFS, rewrite clean
            from .native import get_native
            native = get_native()
            native.convert_wbfs_to_iso(entry.path, out_path + '.tmp',
                                       False, None)
            native.convert_iso_to_wbfs(out_path + '.tmp', out_path,
                                       0, opts.sec_shift, None)
            os.remove(out_path + '.tmp')
        elif fmt == 'ISO':
            import shutil
            shutil.copy2(entry.path, out_path)
        elif fmt == 'RVZ':
            # Re-compress with potentially different settings
            for _ in convert(entry.path, out_path + '.tmp', 'ISO', opts):
                pass
            for _ in convert(out_path + '.tmp', out_path, 'RVZ', opts):
                pass
            os.remove(out_path + '.tmp')

    def _update_progress(self, pct, msg):
        self.progress_var.set(pct)
        if msg:
            self.status_var.set(msg)

    def _update_status(self, msg):
        self.status_var.set(msg)

    def _done(self, msg, is_error):
        self.status_var.set(msg)
        self._set_converting(False)
        if is_error and "Cancelled" not in msg:
            messagebox.showerror("Error", msg)
        elif not is_error:
            self.progress_var.set(100)
            messagebox.showinfo("Complete", msg)

    def _set_converting(self, active):
        pass

    def run(self):
        self.root.mainloop()
