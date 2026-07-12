"""PyQt6 GUI for the Wii Disc Image Converter."""
import os
import time
import threading

from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QTreeWidget, QTreeWidgetItem, QMenuBar,
    QMenu, QFileDialog, QMessageBox, QVBoxLayout, QHBoxLayout, QWidget,
    QProgressBar, QLabel, QDialog, QFormLayout, QComboBox, QSpinBox,
    QCheckBox, QLineEdit, QDialogButtonBox, QGroupBox, QHeaderView,
)
from PyQt6.QtCore import Qt, QTimer, pyqtSignal, QObject, QSettings
from PyQt6.QtGui import QAction, QColor, QKeySequence

from .converter import (detect_format, convert, convert_direct,
                        ConversionOptions, CONVERTERS)
from .discinfo import (get_region, get_game_name, get_disc_id, is_dual_layer,
                       format_template)
from .rvz import COMP_NONE, COMP_BZIP2, COMP_LZMA, COMP_ZSTD

SUPPORTED_EXTS = {'.iso', '.wbfs', '.rvz'}
FORMATS = ['ISO', 'WBFS', 'RVZ']
COMP_OPTIONS = {'none': COMP_NONE, 'bzip2': COMP_BZIP2,
                'lzma': COMP_LZMA, 'zstd': COMP_ZSTD}

TWITTER_DARK = """
QMainWindow, QWidget { background-color: #15202B; color: #E7E9EA; }
QMenuBar { background-color: #192734; color: #E7E9EA; border-bottom: 1px solid #38444D; }
QMenuBar::item:selected { background-color: #1DA1F2; color: #FFFFFF; }
QMenu { background-color: #192734; color: #E7E9EA; border: 1px solid #38444D; padding: 4px 0; }
QMenu::item { padding: 6px 24px 6px 12px; min-width: 160px; }
QMenu::item:selected { background-color: #1DA1F2; color: #FFFFFF; }
QMenu::item:disabled { color: #536471; }
QMenu::separator { background-color: #38444D; height: 1px; margin: 4px 8px; }
QTreeWidget { background-color: #192734; color: #E7E9EA; border: 1px solid #38444D;
              alternate-background-color: #1B2836; font-size: 13px; }
QTreeWidget::item { padding: 3px 0; }
QTreeWidget::item:selected { background-color: #253341; color: #FFFFFF; }
QTreeWidget::item:hover { background-color: #1E2D3D; }
QHeaderView::section { background-color: #1B2836; color: #8B98A5; border: none;
                        border-right: 1px solid #38444D; border-bottom: 1px solid #38444D;
                        padding: 5px 8px; font-weight: bold; font-size: 12px; }
QProgressBar { background-color: #192734; border: 1px solid #38444D; border-radius: 4px;
               height: 18px; text-align: center; color: #E7E9EA; font-size: 11px; }
QProgressBar::chunk { background-color: #1DA1F2; border-radius: 3px; }
QLabel { color: #E7E9EA; font-size: 13px; }
QLabel#status { color: #8B98A5; font-size: 12px; }
QLabel#header { color: #1DA1F2; font-size: 16px; font-weight: bold; }
QDialog { background-color: #15202B; color: #E7E9EA; }
QGroupBox { border: 1px solid #38444D; border-radius: 6px; margin-top: 8px;
            padding-top: 16px; color: #1DA1F2; font-weight: bold; }
QGroupBox::title { subcontrol-origin: margin; left: 12px; padding: 0 4px; }
QLineEdit, QComboBox { background-color: #192734; color: #E7E9EA;
    border: 1px solid #38444D; border-radius: 4px; padding: 4px 8px; }
QLineEdit:focus, QComboBox:focus { border-color: #1DA1F2; }
QComboBox::drop-down { border: none; }
QSpinBox { background-color: #192734; color: #E7E9EA;
    border: 1px solid #38444D; border-radius: 4px; padding: 4px 4px 4px 8px; }
QSpinBox:focus { border-color: #1DA1F2; }
QSpinBox::up-button { background-color: #253341; border: none; border-left: 1px solid #38444D;
    width: 20px; border-top-right-radius: 3px; }
QSpinBox::down-button { background-color: #253341; border: none; border-left: 1px solid #38444D;
    width: 20px; border-bottom-right-radius: 3px; }
QSpinBox::up-button:hover, QSpinBox::down-button:hover { background-color: #1DA1F2; }
QSpinBox::up-arrow { image: none; border-left: 4px solid transparent; border-right: 4px solid transparent;
    border-bottom: 5px solid #E7E9EA; width: 0; height: 0; }
QSpinBox::down-arrow { image: none; border-left: 4px solid transparent; border-right: 4px solid transparent;
    border-top: 5px solid #E7E9EA; width: 0; height: 0; }
QComboBox QAbstractItemView { background-color: #192734; color: #E7E9EA;
    selection-background-color: #1DA1F2; border: 1px solid #38444D; }
QCheckBox { color: #E7E9EA; spacing: 6px; }
QCheckBox::indicator { width: 16px; height: 16px; border: 2px solid #38444D;
    border-radius: 3px; background-color: #192734; }
QCheckBox::indicator:checked { background-color: #1DA1F2; border-color: #1DA1F2; }
QPushButton, QDialogButtonBox QPushButton { background-color: #192734; color: #E7E9EA;
    border: 1px solid #38444D; border-radius: 6px; padding: 6px 16px; font-weight: bold; }
QPushButton:hover { background-color: #253341; }
QPushButton:pressed { background-color: #1DA1F2; color: #FFFFFF; }
QScrollBar:vertical { background: #15202B; width: 10px; border: none; }
QScrollBar::handle:vertical { background: #38444D; border-radius: 5px; min-height: 30px; }
QScrollBar::handle:vertical:hover { background: #536471; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
"""

COL_FILE = 0
COL_FORMAT = 1
COL_TITLEID = 2
COL_TITLE = 3
COL_REGION = 4
COL_DISC_SIZE = 5
COL_FILE_SIZE = 6
COL_STATUS = 7
COLUMNS = ['File', 'Fmt', 'Title ID', 'Game Title', 'Region', 'Disc Size', 'File Size', 'Status']


def _fmt_size(n):
    if n >= 1024 ** 3:
        return f"{n / (1024 ** 3):.2f} GB"
    elif n >= 1024 ** 2:
        return f"{n / (1024 ** 2):.1f} MB"
    elif n >= 1024:
        return f"{n / 1024:.0f} KB"
    return f"{n} B"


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
        self.file_size = 0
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
            self.file_size = os.path.getsize(self.path)
        except Exception as e:
            self.error = str(e)
            self.supported = False

    @property
    def disc_size_str(self):
        return _fmt_size(self.disc_size)

    @property
    def file_size_str(self):
        return _fmt_size(self.file_size)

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


class SettingsDialog(QDialog):
    def __init__(self, parent, settings):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.setMinimumWidth(420)
        self.settings = dict(settings)

        layout = QVBoxLayout(self)

        # Output format
        fmt_group = QGroupBox("Default Output")
        fmt_layout = QFormLayout()
        self.fmt_combo = QComboBox()
        self.fmt_combo.addItems(FORMATS)
        self.fmt_combo.setCurrentText(self.settings.get('output_format', 'WBFS'))
        fmt_layout.addRow("Default format:", self.fmt_combo)

        self.folder_tmpl = QLineEdit(self.settings.get('folder_template',
                                     '{GAMENAME} ({REGION}) [{TITLEID}]'))
        fmt_layout.addRow("Folder template:", self.folder_tmpl)
        self.file_tmpl = QLineEdit(self.settings.get('file_template',
                                   '{TITLEID}.{FORMAT}'))
        fmt_layout.addRow("File template:", self.file_tmpl)
        fmt_group.setLayout(fmt_layout)
        layout.addWidget(fmt_group)

        # Conversion
        conv_group = QGroupBox("Conversion")
        conv_layout = QFormLayout()
        self.junk_check = QCheckBox("Regenerate junk data (ISO output)")
        self.junk_check.setChecked(self.settings.get('regen_junk', False))
        conv_layout.addRow(self.junk_check)

        self.comp_combo = QComboBox()
        self.comp_combo.addItems(list(COMP_OPTIONS.keys()))
        self.comp_combo.setCurrentText(self.settings.get('compression', 'zstd'))
        conv_layout.addRow("RVZ Compression:", self.comp_combo)

        self.level_spin = QSpinBox()
        self.level_spin.setRange(1, 22)
        self.level_spin.setValue(self.settings.get('comp_level', 5))
        conv_layout.addRow("Compression level:", self.level_spin)
        conv_group.setLayout(conv_layout)
        layout.addWidget(conv_group)

        # Scanning
        scan_group = QGroupBox("Folder Scanning")
        scan_layout = QFormLayout()
        self.depth_spin = QSpinBox()
        self.depth_spin.setRange(0, 99)
        self.depth_spin.setSpecialValueText("No subfolders")
        self.depth_spin.setValue(self.settings.get('scan_depth', 0))
        scan_layout.addRow("Nesting depth:", self.depth_spin)
        scan_group.setLayout(scan_layout)
        layout.addWidget(scan_group)

        # Buttons
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok |
            QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def get_settings(self):
        return {
            'output_format': self.fmt_combo.currentText(),
            'folder_template': self.folder_tmpl.text(),
            'file_template': self.file_tmpl.text(),
            'regen_junk': self.junk_check.isChecked(),
            'compression': self.comp_combo.currentText(),
            'comp_level': self.level_spin.value(),
            'scan_depth': self.depth_spin.value(),
        }


class ConvertDialog(QDialog):
    def __init__(self, parent, target_fmt, n_files, first_entry, settings, out_dir):
        super().__init__(parent)
        self.setWindowTitle("Confirm Conversion")
        self.setMinimumWidth(500)
        self._first = first_entry
        self._out_dir = out_dir

        layout = QVBoxLayout(self)

        summary = QLabel(f"Converting {n_files} file{'s' if n_files > 1 else ''}")
        summary.setStyleSheet("font-size: 14px; font-weight: bold; color: #1DA1F2;")
        layout.addWidget(summary)

        # Format
        fmt_group = QGroupBox("Format")
        fmt_layout = QFormLayout()
        self.fmt_combo = QComboBox()
        self.fmt_combo.addItems(FORMATS)
        self.fmt_combo.setCurrentText(target_fmt)
        self.fmt_combo.currentTextChanged.connect(self._update_preview)
        fmt_layout.addRow("Output format:", self.fmt_combo)
        fmt_group.setLayout(fmt_layout)
        layout.addWidget(fmt_group)

        # Output naming
        name_group = QGroupBox("Output Naming")
        name_layout = QFormLayout()
        self.folder_tmpl = QLineEdit(settings.get('folder_template',
                                     '{GAMENAME} ({REGION}) [{TITLEID}]'))
        self.folder_tmpl.textChanged.connect(self._update_preview)
        name_layout.addRow("Folder:", self.folder_tmpl)
        self.file_tmpl = QLineEdit(settings.get('file_template',
                                   '{TITLEID}.{FORMAT}'))
        self.file_tmpl.textChanged.connect(self._update_preview)
        name_layout.addRow("File:", self.file_tmpl)

        self.preview_label = QLabel()
        self.preview_label.setStyleSheet("color: #00BA7C; font-size: 12px;")
        name_layout.addRow("Preview:", self.preview_label)
        name_group.setLayout(name_layout)
        layout.addWidget(name_group)

        # ISO options
        self._iso_group = QGroupBox("ISO Options")
        iso_layout = QFormLayout()
        self.junk_check = QCheckBox("Regenerate junk data")
        self.junk_check.setChecked(settings.get('regen_junk', False))
        iso_layout.addRow(self.junk_check)
        self._iso_group.setLayout(iso_layout)
        layout.addWidget(self._iso_group)

        # RVZ options
        self._rvz_group = QGroupBox("RVZ Options")
        rvz_layout = QFormLayout()
        self.comp_combo = QComboBox()
        self.comp_combo.addItems(list(COMP_OPTIONS.keys()))
        self.comp_combo.setCurrentText(settings.get('compression', 'zstd'))
        rvz_layout.addRow("Compression:", self.comp_combo)
        self.level_spin = QSpinBox()
        self.level_spin.setRange(1, 22)
        self.level_spin.setValue(settings.get('comp_level', 5))
        rvz_layout.addRow("Level:", self.level_spin)
        self._rvz_group.setLayout(rvz_layout)
        layout.addWidget(self._rvz_group)

        # Output dir display
        dir_label = QLabel(f"Output directory: {out_dir}")
        dir_label.setStyleSheet("color: #8B98A5; font-size: 11px;")
        dir_label.setWordWrap(True)
        layout.addWidget(dir_label)

        # Buttons
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok |
            QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Convert")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._update_preview()

    def _update_preview(self):
        fmt = self.fmt_combo.currentText().lower()
        folder = format_template(self.folder_tmpl.text(),
                                 self._first.disc_id, self._first.game_name,
                                 self._first.region, fmt)
        fname = format_template(self.file_tmpl.text(),
                                self._first.disc_id, self._first.game_name,
                                self._first.region, fmt)
        self.preview_label.setText(f"{folder}/{fname}")

        self._iso_group.setVisible(self.fmt_combo.currentText() == 'ISO')
        self._rvz_group.setVisible(self.fmt_combo.currentText() == 'RVZ')

    def get_result(self):
        return {
            'target_fmt': self.fmt_combo.currentText(),
            'folder_template': self.folder_tmpl.text(),
            'file_template': self.file_tmpl.text(),
            'regen_junk': self.junk_check.isChecked(),
            'compression': self.comp_combo.currentText(),
            'comp_level': self.level_spin.value(),
        }


class ProgressSignals(QObject):
    progress = pyqtSignal(float, str)
    finished = pyqtSignal(str, bool)


class WiiToolsGUI(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Wii Disc Image Converter")
        self.resize(1000, 640)
        self.setMinimumSize(800, 500)

        self.entries = {}
        self.folders = {}
        self.checked = set()
        self._cancel_flag = False
        self._thread = None

        self._qsettings = QSettings('WiiTools', 'WiiDiscConverter')
        self._load_settings()

        self._signals = ProgressSignals()
        self._signals.progress.connect(self._on_progress)
        self._signals.finished.connect(self._on_finished)

        self._build_menu()
        self._build_ui()

    def _load_settings(self):
        qs = self._qsettings
        self._last_output_dir = qs.value('last_output_dir', '', str)
        self._last_load_dir = qs.value('last_load_dir', '', str)
        self.settings = {
            'output_format': qs.value('output_format', 'WBFS', str),
            'folder_template': qs.value('folder_template',
                                        '{GAMENAME} ({REGION}) [{TITLEID}]', str),
            'file_template': qs.value('file_template', '{TITLEID}.{FORMAT}', str),
            'regen_junk': qs.value('regen_junk', False, bool),
            'compression': qs.value('compression', 'zstd', str),
            'comp_level': qs.value('comp_level', 5, int),
            'scan_depth': qs.value('scan_depth', 0, int),
        }
        geo = qs.value('geometry')
        if geo:
            self.restoreGeometry(geo)

    def _save_settings(self):
        qs = self._qsettings
        qs.setValue('last_output_dir', self._last_output_dir)
        qs.setValue('last_load_dir', self._last_load_dir)
        for k, v in self.settings.items():
            qs.setValue(k, v)
        qs.setValue('geometry', self.saveGeometry())

    def closeEvent(self, event):
        self._save_settings()
        super().closeEvent(event)

    def _build_menu(self):
        mb = self.menuBar()

        file_menu = mb.addMenu("&File")
        a = file_menu.addAction("Load File...")
        a.setShortcut(QKeySequence("Ctrl+O"))
        a.triggered.connect(self._load_file)
        a = file_menu.addAction("Load Folder...")
        a.setShortcut(QKeySequence("Ctrl+Shift+O"))
        a.triggered.connect(self._load_folder)
        file_menu.addSeparator()
        file_menu.addAction("Exit", self.close)

        edit_menu = mb.addMenu("&Edit")
        a = edit_menu.addAction("Select All")
        a.setShortcut(QKeySequence("Ctrl+A"))
        a.triggered.connect(self._select_all)
        edit_menu.addAction("Deselect All", self._deselect_all)
        edit_menu.addSeparator()
        a = edit_menu.addAction("Remove Selected")
        a.setShortcut(QKeySequence.StandardKey.Delete)
        a.triggered.connect(self._remove_selected)

        convert_menu = mb.addMenu("&Convert")
        for fmt in FORMATS:
            convert_menu.addAction(f"Convert to {fmt}",
                                   lambda f=fmt: self._start_convert(f))
        convert_menu.addSeparator()
        self._cancel_action = convert_menu.addAction("Cancel", self._cancel_convert)
        self._cancel_action.setShortcut(QKeySequence("Escape"))
        self._cancel_action.setEnabled(False)

        settings_menu = mb.addMenu("&Settings")
        settings_menu.addAction("Preferences...", self._open_settings)

    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        header = QLabel("Wii Disc Image Converter")
        header.setObjectName("header")
        layout.addWidget(header)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(COLUMNS)
        self.tree.setAlternatingRowColors(True)
        self.tree.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection)
        self.tree.setRootIsDecorated(True)
        self.tree.setIndentation(20)

        hdr = self.tree.header()
        hdr.setStretchLastSection(True)
        hdr.resizeSection(COL_FILE, 220)
        hdr.resizeSection(COL_FORMAT, 45)
        hdr.resizeSection(COL_TITLE, 180)
        hdr.resizeSection(COL_REGION, 50)
        hdr.resizeSection(COL_DISC_SIZE, 70)
        hdr.resizeSection(COL_FILE_SIZE, 70)
        hdr.resizeSection(COL_STATUS, 100)

        self.tree.itemChanged.connect(self._on_item_changed)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._on_right_click)

        layout.addWidget(self.tree, stretch=1)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        layout.addWidget(self.progress)

        self.status = QLabel("Ready — load files via File menu")
        self.status.setObjectName("status")
        layout.addWidget(self.status)

    # ---- Right-click ----

    def _on_right_click(self, pos):
        item = self.tree.itemAt(pos)

        # Ensure the item under cursor is part of the selection (like Windows Explorer)
        if item:
            if item not in self.tree.selectedItems():
                self.tree.clearSelection()
                item.setSelected(True)

        highlighted = self.tree.selectedItems()
        highlighted_entries = []
        for hi in highlighted:
            hiid = id(hi)
            if hiid in self.entries and self.entries[hiid].supported:
                highlighted_entries.append((hiid, self.entries[hiid]))
            elif hiid in self.folders:
                for child in self._get_folder_children(hi):
                    ciid = id(child)
                    if ciid in self.entries and self.entries[ciid].supported:
                        highlighted_entries.append((ciid, self.entries[ciid]))

        menu = QMenu(self)

        menu.addAction("Load File...", self._load_file)
        menu.addAction("Load Folder...", self._load_folder)
        menu.addSeparator()

        menu.addAction("Select All", self._select_all)
        menu.addAction("Deselect All", self._deselect_all)

        iid = id(item) if item else None
        entry = self.entries.get(iid)

        if entry:
            if iid in self.checked:
                menu.addAction(f'Deselect "{entry.game_name}"',
                               lambda: self._toggle_item(item))
            elif entry.supported and not entry.multi_disc:
                menu.addAction(f'Select "{entry.game_name}"',
                               lambda: self._toggle_item(item))

        menu.addSeparator()

        convert_sub = menu.addMenu("Convert")
        n_ctx = len(highlighted_entries)
        for fmt in FORMATS:
            label = f"to {fmt}"
            if n_ctx:
                label += f"  ({n_ctx})"
            a = convert_sub.addAction(
                label,
                lambda f=fmt, hl=highlighted_entries: self._start_convert(f, hl))
            a.setEnabled(n_ctx > 0)

        menu.addSeparator()

        if len(highlighted) == 1 and entry:
            menu.addAction(f'Remove "{entry.game_name}"',
                           self._remove_selected)
        elif len(highlighted) == 1 and iid in self.folders:
            fname = self.folders[iid]
            menu.addAction(f'Remove "{os.path.basename(fname)}" and contents',
                           self._remove_selected)
        elif highlighted:
            menu.addAction(f"Remove {len(highlighted)} items",
                           self._remove_selected)
        else:
            a = menu.addAction("Remove Selected", self._remove_selected)
            a.setEnabled(False)

        if entry:
            menu.addSeparator()
            info_sub = menu.addMenu("Info")
            for label in [f"ID: {entry.disc_id}", f"Title: {entry.game_name}",
                          f"Region: {entry.region}", f"Format: {entry.format}",
                          f"Disc: {entry.disc_size_str}",
                          f"File: {entry.file_size_str}"]:
                a = info_sub.addAction(label)
                a.setEnabled(False)
            if entry.dual_layer:
                a = info_sub.addAction("Dual Layer")
                a.setEnabled(False)
            if entry.multi_disc:
                a = info_sub.addAction("Multi-Disc (unsupported)")
                a.setEnabled(False)

        menu.addSeparator()
        menu.addAction("Settings...", self._open_settings)

        menu.exec(self.tree.viewport().mapToGlobal(pos))

    # ---- Settings ----

    def _open_settings(self):
        dlg = SettingsDialog(self, self.settings)
        if dlg.exec():
            self.settings = dlg.get_settings()
            self._save_settings()

    # ---- Loading ----

    def _load_file(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Select disc images",
            self._last_load_dir,
            "Wii images (*.iso *.wbfs *.rvz);;All files (*)")
        if paths:
            self._last_load_dir = os.path.dirname(paths[0])
            for p in paths:
                self._add_entry(p, parent=None)

    def _load_folder(self):
        folder = QFileDialog.getExistingDirectory(
            self, "Select folder to scan", self._last_load_dir)
        if folder:
            self._last_load_dir = folder
            self._scan_folder(folder)

    def _scan_folder(self, folder):
        max_depth = self.settings.get('scan_depth', 0)
        found = []
        base_depth = folder.rstrip(os.sep).count(os.sep)

        for root, dirs, files in os.walk(folder):
            current_depth = root.rstrip(os.sep).count(os.sep) - base_depth
            if current_depth > max_depth:
                dirs.clear()
                continue
            for f in files:
                if os.path.splitext(f)[1].lower() in SUPPORTED_EXTS:
                    found.append(os.path.join(root, f))

        if not found:
            QMessageBox.information(self, "No files",
                                    "No ISO, WBFS, or RVZ files found.")
            return

        # Build tree mirroring subdirectory structure
        folder_name = os.path.basename(folder)
        root_item = QTreeWidgetItem(self.tree)
        root_item.setText(COL_FILE, folder_name)
        root_item.setText(COL_STATUS, f'{len(found)} files')
        root_item.setCheckState(COL_FILE, Qt.CheckState.Unchecked)
        root_item.setForeground(COL_FILE, QColor('#1DA1F2'))
        root_item.setExpanded(True)
        self.folders[id(root_item)] = folder

        # Map relative subdirs to tree items
        subdir_items = {'': root_item}

        self.status.setText(f"Scanning {len(found)} files...")
        QApplication.processEvents()
        self.tree.blockSignals(True)

        for p in sorted(found):
            rel = os.path.relpath(os.path.dirname(p), folder)
            if rel == '.':
                rel = ''

            parent_item = subdir_items.get(rel)
            if parent_item is None:
                # Create intermediate folder nodes
                parts = rel.split(os.sep)
                built = ''
                for part in parts:
                    built = os.path.join(built, part) if built else part
                    if built not in subdir_items:
                        par = subdir_items.get(
                            os.path.dirname(built) if os.sep in built else '', root_item)
                        sub_item = QTreeWidgetItem(par)
                        sub_item.setText(COL_FILE, part)
                        sub_item.setCheckState(COL_FILE, Qt.CheckState.Unchecked)
                        sub_item.setForeground(COL_FILE, QColor('#1DA1F2'))
                        sub_item.setExpanded(True)
                        self.folders[id(sub_item)] = os.path.join(folder, built)
                        subdir_items[built] = sub_item
                parent_item = subdir_items[rel]

            self._add_entry(p, parent=parent_item)

        self._update_folder_checks()
        self._update_folder_counts()
        self.tree.blockSignals(False)
        self.status.setText(f"Loaded {len(found)} files from {folder_name}")

    def _update_folder_counts(self):
        for fid in self.folders:
            item = self._find_item_by_id(fid)
            if not item:
                continue
            n = len(self._get_folder_children(item))
            if n > 0:
                item.setText(COL_STATUS, f'{n} image{"s" if n != 1 else ""}')

    def _add_entry(self, path, parent=None):
        for iid, entry in self.entries.items():
            if entry.path == path:
                return

        entry = DiscEntry(path)
        parent_widget = parent if parent else self.tree

        item = QTreeWidgetItem(parent_widget) if parent else QTreeWidgetItem(self.tree)
        if parent and not isinstance(parent_widget, QTreeWidget):
            pass  # already added as child

        iid = id(item)
        self.entries[iid] = entry

        item.setText(COL_FILE, entry.filename)
        item.setText(COL_FORMAT, entry.format)
        item.setText(COL_TITLE, entry.game_name)
        item.setText(COL_REGION, entry.region)
        item.setText(COL_TITLEID, entry.disc_id)
        item.setText(COL_DISC_SIZE, entry.disc_size_str)
        item.setText(COL_FILE_SIZE, entry.file_size_str)
        item.setText(COL_STATUS, entry.status_str)

        if not entry.supported or entry.multi_disc:
            item.setCheckState(COL_FILE, Qt.CheckState.Unchecked)
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsUserCheckable)
            for col in range(len(COLUMNS)):
                item.setForeground(col, QColor('#536471'))
        else:
            item.setCheckState(COL_FILE, Qt.CheckState.Unchecked)
            if entry.dual_layer:
                for col in range(len(COLUMNS)):
                    item.setForeground(col, QColor('#FFAD1F'))

    # ---- Check/uncheck ----

    def _on_item_changed(self, item, column):
        if column != COL_FILE:
            return
        iid = id(item)
        if iid not in self.entries:
            # Folder checkbox clicked — toggle children
            if iid in self.folders:
                state = item.checkState(COL_FILE)
                if state == Qt.CheckState.PartiallyChecked:
                    return
                self.tree.blockSignals(True)
                children = self._get_folder_children(item)
                for c in children:
                    ciid = id(c)
                    if ciid in self.entries and self.entries[ciid].supported:
                        c.setCheckState(COL_FILE, state)
                        if state == Qt.CheckState.Checked:
                            self.checked.add(ciid)
                        else:
                            self.checked.discard(ciid)
                self.tree.blockSignals(False)
            return

        entry = self.entries[iid]
        if not entry.supported or entry.multi_disc:
            return

        state = item.checkState(COL_FILE)
        if state == Qt.CheckState.Checked:
            self.checked.add(iid)
        else:
            self.checked.discard(iid)

        self.tree.blockSignals(True)
        self._update_folder_checks()
        self.tree.blockSignals(False)

    def _toggle_item(self, item):
        iid = id(item)
        entry = self.entries.get(iid)
        if not entry:
            return

        self.tree.blockSignals(True)
        if iid in self.checked:
            self.checked.discard(iid)
            item.setCheckState(COL_FILE, Qt.CheckState.Unchecked)
        else:
            self.checked.add(iid)
            item.setCheckState(COL_FILE, Qt.CheckState.Checked)
        self._update_folder_checks()
        self.tree.blockSignals(False)

    def _toggle_folder(self, folder_item):
        children = self._get_folder_children(folder_item)
        selectable = [(c, self.entries[id(c)]) for c in children
                      if id(c) in self.entries and self.entries[id(c)].supported
                      and not self.entries[id(c)].multi_disc]
        all_checked = all(id(c) in self.checked for c, _ in selectable)

        self.tree.blockSignals(True)
        for c, e in selectable:
            ciid = id(c)
            if all_checked:
                self.checked.discard(ciid)
                c.setCheckState(COL_FILE, Qt.CheckState.Unchecked)
            else:
                self.checked.add(ciid)
                c.setCheckState(COL_FILE, Qt.CheckState.Checked)
        self._update_folder_checks()
        self.tree.blockSignals(False)

    def _get_folder_children(self, item):
        children = []
        for i in range(item.childCount()):
            child = item.child(i)
            if id(child) in self.entries:
                children.append(child)
            if id(child) in self.folders:
                children.extend(self._get_folder_children(child))
        return children

    def _update_folder_checks(self):
        for fid, fpath in list(self.folders.items()):
            item = self._find_item_by_id(fid)
            if not item:
                continue
            children = self._get_folder_children(item)
            selectable = [c for c in children
                          if id(c) in self.entries and self.entries[id(c)].supported]
            if not selectable:
                continue
            n = sum(1 for c in selectable if id(c) in self.checked)
            if n == 0:
                item.setCheckState(COL_FILE, Qt.CheckState.Unchecked)
            elif n == len(selectable):
                item.setCheckState(COL_FILE, Qt.CheckState.Checked)
            else:
                item.setCheckState(COL_FILE, Qt.CheckState.PartiallyChecked)

    def _find_item_by_id(self, target_id):
        def search(parent):
            for i in range(parent.childCount() if hasattr(parent, 'childCount')
                           else self.tree.topLevelItemCount()):
                item = (parent.child(i) if hasattr(parent, 'child')
                        else self.tree.topLevelItem(i))
                if id(item) == target_id:
                    return item
                found = search(item)
                if found:
                    return found
            return None
        return search(self.tree)

    # ---- Select/deselect/remove ----

    def _select_all(self):
        for iid, entry in self.entries.items():
            if entry.supported and not entry.multi_disc:
                self.checked.add(iid)
                item = self._find_item_by_id(iid)
                if item:
                    item.setCheckState(COL_FILE, Qt.CheckState.Checked)
        self._update_folder_checks()

    def _deselect_all(self):
        for iid in list(self.checked):
            item = self._find_item_by_id(iid)
            if item:
                item.setCheckState(COL_FILE, Qt.CheckState.Unchecked)
        self.checked.clear()
        self._update_folder_checks()

    def _remove_selected(self):
        selected_items = self.tree.selectedItems()
        if not selected_items:
            selected_items = [self._find_item_by_id(iid) for iid in self.checked]
            selected_items = [i for i in selected_items if i]

        for item in selected_items:
            iid = id(item)
            # Remove children first
            for i in range(item.childCount() - 1, -1, -1):
                child = item.child(i)
                ciid = id(child)
                self.entries.pop(ciid, None)
                self.checked.discard(ciid)
                self.folders.pop(ciid, None)

            self.entries.pop(iid, None)
            self.checked.discard(iid)
            self.folders.pop(iid, None)

            parent = item.parent()
            if parent:
                parent.removeChild(item)
            else:
                idx = self.tree.indexOfTopLevelItem(item)
                if idx >= 0:
                    self.tree.takeTopLevelItem(idx)

    # ---- Output preview ----

    # ---- Conversion ----

    def _get_selected_entries(self):
        return [(iid, self.entries[iid]) for iid in self.checked
                if iid in self.entries and self.entries[iid].supported]

    def _start_convert(self, target_fmt, explicit_entries=None):
        selected = explicit_entries if explicit_entries else self._get_selected_entries()
        if not selected:
            QMessageBox.information(self, "Nothing selected",
                                     "No files selected for conversion.")
            return

        if self._thread and self._thread.is_alive():
            QMessageBox.information(self, "Busy",
                                     "A conversion is already running.")
            return

        if self._last_output_dir and os.path.isdir(self._last_output_dir):
            default_dir = self._last_output_dir
        elif self._last_load_dir:
            default_dir = self._last_load_dir
        else:
            default_dir = os.getcwd()

        out_dir = QFileDialog.getExistingDirectory(
            self, "Select output directory", default_dir)
        if not out_dir:
            return
        self._last_output_dir = out_dir

        # Show convert dialog with editable settings
        first = selected[0][1]
        dlg = ConvertDialog(self, target_fmt, len(selected), first,
                            self.settings, out_dir)
        if not dlg.exec():
            return

        result = dlg.get_result()
        target_fmt = result['target_fmt']
        fmt_lower = target_fmt.lower()

        jobs = []
        collisions = []

        for _, entry in selected:
            folder_name = format_template(result['folder_template'],
                                          entry.disc_id, entry.game_name,
                                          entry.region, fmt_lower)
            file_name = format_template(result['file_template'],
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
            if QMessageBox.question(self, "Files exist", msg) != \
                    QMessageBox.StandardButton.Yes:
                return

        opts = ConversionOptions()
        opts.comp_type = COMP_OPTIONS.get(result['compression'], COMP_ZSTD)
        opts.comp_level = result['comp_level']
        opts.regen_junk = result['regen_junk']

        self._cancel_flag = False
        self._current_out_path = ''
        self.progress.setValue(0)
        self._cancel_action.setEnabled(True)

        self._thread = threading.Thread(
            target=self._run_batch, args=(jobs, target_fmt, opts), daemon=True)
        self._thread.start()

    def _run_batch(self, jobs, target_fmt, opts):
        total_jobs = len(jobs)
        completed = 0
        t0 = time.time()

        for ji, (entry, out_folder, out_path) in enumerate(jobs):
            if self._cancel_flag:
                break

            self._signals.progress.emit(
                ji / total_jobs * 100,
                f"[{ji+1}/{total_jobs}] {entry.game_name}...")

            os.makedirs(out_folder, exist_ok=True)
            self._current_out_path = out_path

            try:
                src_fmt = entry.format
                if src_fmt == target_fmt:
                    self._rebuild(entry, out_path, target_fmt, opts)
                else:
                    def on_progress(done, total):
                        if self._cancel_flag:
                            return
                        pct = ((ji + done / max(total, 1)) / total_jobs) * 100
                        self._signals.progress.emit(pct, f"Sector {done}/{total}")

                    convert_direct(entry.path, out_path, target_fmt, opts,
                                   on_progress)

                completed += 1
            except Exception as e:
                # Clean up failed/partial output
                if os.path.exists(out_path):
                    try:
                        os.remove(out_path)
                    except OSError:
                        pass
                self._signals.progress.emit(
                    (ji + 1) / total_jobs * 100,
                    f"Error on {entry.filename}: {e}")
                time.sleep(1)

        self._current_out_path = ''
        elapsed = time.time() - t0

        if self._cancel_flag:
            # Clean up the in-progress file
            if os.path.exists(out_path):
                try:
                    os.remove(out_path)
                except OSError:
                    pass
            self._signals.finished.emit(
                f"Cancelled — {completed}/{total_jobs} completed", True)
        else:
            self._signals.finished.emit(
                f"Converted {completed} file{'s' if completed > 1 else ''} "
                f"in {elapsed:.1f}s", False)

    def _rebuild(self, entry, out_path, fmt, opts):
        if fmt == 'WBFS':
            from .native import get_native
            native = get_native()
            native.convert_wbfs_to_iso(entry.path, out_path + '.tmp', False, None)
            native.convert_iso_to_wbfs(out_path + '.tmp', out_path,
                                       0, opts.sec_shift, None)
            os.remove(out_path + '.tmp')
        elif fmt == 'ISO':
            import shutil
            shutil.copy2(entry.path, out_path)
        elif fmt == 'RVZ':
            for _ in convert(entry.path, out_path + '.tmp', 'ISO', opts):
                pass
            for _ in convert(out_path + '.tmp', out_path, 'RVZ', opts):
                pass
            os.remove(out_path + '.tmp')

    def _cancel_convert(self):
        self._cancel_flag = True
        self.status.setText("Cancelling...")

    def _on_progress(self, pct, msg):
        self.progress.setValue(int(pct))
        if msg:
            self.status.setText(msg)

    def _on_finished(self, msg, is_error):
        self._cancel_action.setEnabled(False)
        self.status.setText(msg)
        if is_error and "Cancelled" not in msg:
            QMessageBox.critical(self, "Error", msg)
        elif not is_error:
            self.progress.setValue(100)
            QMessageBox.information(self, "Complete", msg)

    def run(self):
        self.show()
        return QApplication.instance().exec()
