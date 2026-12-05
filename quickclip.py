from __future__ import annotations

import ctypes
import os
import re
import sys
import sqlite3
from ctypes import wintypes
from pathlib import Path
from typing import Callable

from PySide6.QtCore import Qt, Signal, QAbstractNativeEventFilter, QTimer, QSettings
from PySide6.QtGui import QFont, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QAbstractItemView,
    QComboBox,
    QCheckBox,
    QSpinBox,
    QSlider,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

APP_NAME = "QuickClip"
APP_VERSION = "0.3.1"


def data_directory() -> Path:
    """Return a per-user writable directory for the local database."""
    root = Path(os.environ.get("LOCALAPPDATA", str(Path.home())))
    path = root / APP_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


DB_PATH = data_directory() / "quickclip.db"


class ClipStore:
    """Small SQLite-backed store. Every mutation is committed immediately."""

    def __init__(self, path: Path = DB_PATH) -> None:
        self.connection = sqlite3.connect(str(path))
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA journal_mode=WAL")
        self.connection.execute("PRAGMA foreign_keys=ON")
        self.connection.execute(
            """
            CREATE TABLE IF NOT EXISTS clips (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                content TEXT NOT NULL,
                done INTEGER NOT NULL DEFAULT 0,
                sort_order INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        self.connection.commit()

    def all(self) -> list[sqlite3.Row]:
        return list(
            self.connection.execute(
                "SELECT id, content, done, sort_order FROM clips "
                "ORDER BY sort_order ASC, id ASC"
            )
        )

    def add_many(self, contents: list[str]) -> None:
        cleaned = [item for item in contents if item and item.strip()]
        if not cleaned:
            return
        next_order = self.connection.execute(
            "SELECT COALESCE(MAX(sort_order), -1) + 1 FROM clips"
        ).fetchone()[0]
        self.connection.executemany(
            "INSERT INTO clips(content, done, sort_order) VALUES (?, 0, ?)",
            [(content, next_order + index) for index, content in enumerate(cleaned)],
        )
        self.connection.commit()

    def update(self, clip_id: int, content: str) -> None:
        self.connection.execute(
            "UPDATE clips SET content=? WHERE id=?", (content, clip_id)
        )
        self.connection.commit()

    def mark_done(self, clip_id: int) -> None:
        self.connection.execute(
            "UPDATE clips SET done=1 WHERE id=?", (clip_id,)
        )
        self.connection.commit()

    def delete(self, clip_id: int) -> None:
        self.connection.execute("DELETE FROM clips WHERE id=?", (clip_id,))
        self.normalize_order()

    def clear_completed(self) -> None:
        self.connection.execute("DELETE FROM clips WHERE done=1")
        self.normalize_order()

    def clear_all(self) -> None:
        self.connection.execute("DELETE FROM clips")
        self.connection.commit()

    def reorder(self, ids: list[int]) -> None:
        with self.connection:
            self.connection.executemany(
                "UPDATE clips SET sort_order=? WHERE id=?",
                [(index, clip_id) for index, clip_id in enumerate(ids)],
            )

    def normalize_order(self) -> None:
        rows = self.all()
        with self.connection:
            self.connection.executemany(
                "UPDATE clips SET sort_order=? WHERE id=?",
                [(index, int(row["id"])) for index, row in enumerate(rows)],
            )

    def close(self) -> None:
        self.connection.close()


class BatchImportDialog(QDialog):
    """Paste a block of text, choose a split rule, and preview the result."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("批量导入")
        self.resize(560, 560)
        self.setModal(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        intro = QLabel("一次粘贴多段内容，选择拆分方式后检查预览。")
        intro.setObjectName("dialogIntro")
        layout.addWidget(intro)

        self.editor = QPlainTextEdit()
        self.editor.setPlaceholderText(
            "把多条文本粘贴到这里……\n\n"
            "例如：\n第一条内容\n第二条内容\n第三条内容"
        )
        self.editor.setMinimumHeight(170)
        layout.addWidget(self.editor)

        rule_row = QHBoxLayout()
        rule_label = QLabel("拆分规则")
        rule_label.setObjectName("fieldLabel")
        self.rule = QComboBox()
        self.rule.addItems(["按换行拆分", "按空行拆分", "自定义分隔符"])
        self.separator = QLineEdit()
        self.separator.setPlaceholderText("例如：###")
        self.separator.setEnabled(False)
        rule_row.addWidget(rule_label)
        rule_row.addWidget(self.rule, 1)
        rule_row.addWidget(self.separator, 1)
        layout.addLayout(rule_row)

        preview_header = QHBoxLayout()
        preview_title = QLabel("导入预览")
        preview_title.setObjectName("sectionTitle")
        self.count_label = QLabel("0 条")
        self.count_label.setObjectName("mutedLabel")
        preview_header.addWidget(preview_title)
        preview_header.addStretch(1)
        preview_header.addWidget(self.count_label)
        layout.addLayout(preview_header)

        self.preview = QListWidget()
        self.preview.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        layout.addWidget(self.preview, 1)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Cancel
        )
        self.import_button = self.buttons.addButton(
            "导入内容", QDialogButtonBox.ButtonRole.AcceptRole
        )
        self.import_button.setObjectName("primaryButton")
        self.import_button.clicked.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)

        self.editor.textChanged.connect(self.refresh_preview)
        self.rule.currentIndexChanged.connect(self.refresh_preview)
        self.separator.textChanged.connect(self.refresh_preview)
        self.refresh_preview()

    def split_contents(self) -> list[str]:
        raw = self.editor.toPlainText()
        if not raw.strip():
            return []

        if self.rule.currentIndex() == 0:
            pieces = raw.splitlines()
        elif self.rule.currentIndex() == 1:
            pieces = re.split(r"\n[\t ]*\n+", raw.strip("\r\n"))
        else:
            delimiter = self.separator.text()
            if not delimiter:
                return [raw] if raw.strip() else []
            pieces = raw.split(delimiter)

        # Ignore empty separators, but preserve the text inside each item.
        return [piece.strip("\r\n") for piece in pieces if piece.strip()]

    def refresh_preview(self) -> None:
        self.separator.setEnabled(self.rule.currentIndex() == 2)
        items = self.split_contents()
        self.preview.clear()
        for index, content in enumerate(items, start=1):
            one_line = content.replace("\r\n", " ↵ ").replace("\n", " ↵ ")
            if len(one_line) > 115:
                one_line = one_line[:112] + "…"
            self.preview.addItem(f"{index:02d}   {one_line}")
        self.count_label.setText(f"{len(items)} 条")
        self.import_button.setEnabled(bool(items))

    def imported_contents(self) -> list[str]:
        return self.split_contents()


class EditClipDialog(QDialog):
    def __init__(self, content: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("编辑内容")
        self.resize(500, 300)
        layout = QVBoxLayout(self)
        self.editor = QPlainTextEdit()
        self.editor.setPlainText(content)
        layout.addWidget(self.editor, 1)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def content(self) -> str:
        return self.editor.toPlainText()


class ClipRow(QWidget):
    def __init__(
        self,
        clip: sqlite3.Row,
        index: int,
        copy_callback: Callable[[int], None],
        edit_callback: Callable[[int], None],
        delete_callback: Callable[[int], None],
    ) -> None:
        super().__init__()
        self.clip_id = int(clip["id"])
        self.setObjectName("clipRow")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 7, 10, 7)
        layout.setSpacing(9)

        number = QLabel(f"{index:02d}")
        number.setObjectName("clipNumber")
        number.setFixedWidth(25)
        number.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(number)

        text_column = QVBoxLayout()
        text_column.setSpacing(4)
        content = str(clip["content"])
        preview = content.replace("\r\n", " ↵ ").replace("\n", " ↵ ")
        if len(preview) > 145:
            preview = preview[:142] + "…"
        text = QLabel(preview)
        text.setObjectName("clipText")
        text.setWordWrap(True)
        text.setToolTip(content)
        text.setMaximumHeight(36)
        text_column.addWidget(text)

        state = QLabel("已复制" if clip["done"] else "待复制")
        state.setObjectName("doneState" if clip["done"] else "pendingState")
        text_column.addWidget(state)
        layout.addLayout(text_column, 1)

        actions = QHBoxLayout()
        actions.setSpacing(3)
        copy_button = QPushButton("复制")
        copy_button.setObjectName("copyButton")
        copy_button.clicked.connect(lambda: copy_callback(self.clip_id))
        copy_button.setFixedSize(54, 30)
        more_button = QPushButton("⋯")
        more_button.setObjectName("quietButton")
        more_button.setAccessibleName("更多操作")
        more_button.setFixedSize(30, 30)
        menu = QMenu(more_button)
        menu.addAction("编辑", lambda: edit_callback(self.clip_id))
        menu.addAction("删除", lambda: delete_callback(self.clip_id))
        more_button.setMenu(menu)
        actions.addWidget(copy_button)
        actions.addWidget(more_button)
        layout.addLayout(actions)

        self.setMinimumHeight(66)
        self.setToolTip(content)


class ReorderList(QListWidget):
    order_changed = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setSpacing(5)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)

    def dropEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().dropEvent(event)
        self.order_changed.emit()


class QuickClipWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.store = ClipStore()
        self.settings = QSettings(str(data_directory() / "settings.ini"), QSettings.Format.IniFormat)
        self.setWindowTitle(f"{APP_NAME} · {APP_VERSION}")
        self.setMinimumSize(420, 460)
        self.resize(max(420, min(1000, self.settings.value("window/width", 455, type=int))),
                    max(460, min(1200, self.settings.value("window/height", 620, type=int))))
        self.setWindowOpacity(max(0.5, min(1.0, self.settings.value("window/opacity", 100, type=int) / 100)))
        self.setWindowFlags(
            self.windowFlags() | Qt.WindowType.WindowStaysOnTopHint
        )

        central = QWidget()
        central.setObjectName("central")
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(18, 16, 18, 14)
        root.setSpacing(10)

        # Header
        header = QHBoxLayout()
        title = QLabel("QuickClip")
        title.setObjectName("appTitle")
        header.addWidget(title)
        header.addStretch(1)
        settings_button = QPushButton("设置")
        settings_button.setObjectName("quietButton")
        settings_button.setCheckable(True)
        header.addWidget(settings_button)
        root.addLayout(header)

        # Keep infrequent display preferences out of the daily workflow.
        self.settings_panel = QWidget()
        settings_row = QHBoxLayout(self.settings_panel)
        settings_row.setContentsMargins(0, 0, 0, 0)
        width_label = QLabel("宽度")
        width_label.setObjectName("mutedLabel")
        self.width_control = QSpinBox()
        self.width_control.setRange(420, 1000)
        self.width_control.setSuffix(" px")
        self.width_control.setValue(self.width())
        self.width_control.valueChanged.connect(self.change_width)
        opacity_label = QLabel("透明度")
        opacity_label.setObjectName("mutedLabel")
        self.opacity_control = QSlider(Qt.Orientation.Horizontal)
        self.opacity_control.setRange(50, 100)
        self.opacity_control.setFixedWidth(75)
        self.opacity_control.setValue(round(self.windowOpacity() * 100))
        self.opacity_value = QLabel(f"{self.opacity_control.value()}%")
        self.opacity_value.setObjectName("mutedLabel")
        self.opacity_control.valueChanged.connect(self.change_opacity)
        self.startup_control = QCheckBox("开机启动")
        self.startup_control.setEnabled(sys.platform == "win32" and getattr(sys, "frozen", False))
        self.startup_control.setToolTip("开启后，登录 Windows 时自动启动此程序。请勿移动 EXE。")
        self.startup_control.setChecked(self.is_startup_enabled())
        self.startup_control.toggled.connect(self.set_startup_enabled)
        for widget in (width_label, self.width_control, opacity_label, self.opacity_control, self.opacity_value):
            settings_row.addWidget(widget)
        settings_row.addStretch(1)
        settings_row.addWidget(self.startup_control)
        root.addWidget(self.settings_panel)
        self.settings_panel.hide()
        settings_button.toggled.connect(self.settings_panel.setVisible)

        # Clipboard text is only staged here; saving requires a button click.
        self.preview_panel = QWidget()
        preview_layout = QVBoxLayout(self.preview_panel)
        preview_layout.setContentsMargins(0, 0, 0, 0)
        preview_layout.setSpacing(6)
        preview_header = QHBoxLayout()
        preview_title = QLabel("待添加")
        preview_title.setObjectName("sectionTitle")
        self.preview_state = QLabel("等待复制文本")
        self.preview_state.setObjectName("mutedLabel")
        preview_header.addWidget(preview_title)
        preview_header.addStretch(1)
        preview_header.addWidget(self.preview_state)
        preview_layout.addLayout(preview_header)

        preview_row = QHBoxLayout()
        self.clipboard_preview = QPlainTextEdit()
        self.clipboard_preview.setReadOnly(True)
        self.clipboard_preview.setPlaceholderText("复制文字后将在这里预览")
        self.clipboard_preview.setFixedHeight(76)
        self.preview_add_button = QPushButton("添加")
        self.preview_add_button.setObjectName("primaryButton")
        self.preview_add_button.setFixedWidth(66)
        self.preview_add_button.setEnabled(False)
        self.preview_add_button.clicked.connect(self.add_preview)
        preview_row.addWidget(self.clipboard_preview, 1)
        preview_row.addWidget(self.preview_add_button)
        preview_layout.addLayout(preview_row)
        root.addWidget(self.preview_panel)
        self.preview_panel.hide()
        self._pending_clipboard_text = None
        QApplication.clipboard().dataChanged.connect(self.clipboard_changed)

        # Single-item input
        add_row = QHBoxLayout()
        self.input = QLineEdit()
        self.input.setPlaceholderText("输入或粘贴内容，按 Enter 添加…")
        self.input.returnPressed.connect(self.add_one)
        add_button = QPushButton("添加")
        add_button.setObjectName("primaryButton")
        add_button.setFixedWidth(66)
        add_button.clicked.connect(self.add_one)
        add_row.addWidget(self.input, 1)
        add_row.addWidget(add_button)
        root.addLayout(add_row)

        tools_row = QHBoxLayout()
        batch_button = QPushButton("＋ 批量导入")
        batch_button.setObjectName("secondaryButton")
        batch_button.clicked.connect(self.batch_import)
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索暂存内容…")
        self.search.textChanged.connect(self.refresh_list)
        tools_row.addWidget(batch_button)
        tools_row.addWidget(self.search, 1)
        root.addLayout(tools_row)

        section_row = QHBoxLayout()
        section = QLabel("暂存列表")
        section.setObjectName("sectionTitle")
        self.count_label = QLabel("0 条")
        self.count_label.setObjectName("mutedLabel")
        section_row.addWidget(section)
        section_row.addStretch(1)
        section_row.addWidget(self.count_label)
        root.addLayout(section_row)

        self.list_widget = ReorderList()
        self.list_widget.setObjectName("clipList")
        self.list_widget.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list_widget.order_changed.connect(self.save_order)
        root.addWidget(self.list_widget, 1)

        footer = QHBoxLayout()
        self.status_label = QLabel("就绪")
        self.status_label.setObjectName("mutedLabel")
        clear_menu = QMenu(self)
        clear_menu.addAction("清除已复制", self.clear_completed)
        clear_menu.addAction("清空全部", self.clear_all)
        clear_button = QPushButton("清理")
        clear_button.setObjectName("quietButton")
        clear_button.setMenu(clear_menu)
        footer.addWidget(self.status_label, 1)
        footer.addWidget(clear_button)
        root.addLayout(footer)

        self._install_local_shortcuts()
        self.refresh_list()
        self.setStyleSheet(STYLESHEET)

    @staticmethod
    def startup_command() -> str:
        # Quoting is essential when the installed path contains spaces.
        return f'"{sys.executable}"'

    def is_startup_enabled(self) -> bool:
        if sys.platform != "win32" or not getattr(sys, "frozen", False):
            return False
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as key:
                value, _ = winreg.QueryValueEx(key, APP_NAME)
            return value == self.startup_command()
        except OSError:
            return False

    def set_startup_enabled(self, enabled: bool) -> None:
        import winreg
        try:
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_READ | winreg.KEY_WRITE) as key:
                if enabled:
                    winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, self.startup_command())
                else:
                    try:
                        current, _ = winreg.QueryValueEx(key, APP_NAME)
                        if current == self.startup_command():
                            winreg.DeleteValue(key, APP_NAME)
                    except FileNotFoundError:
                        pass
        except OSError as exc:
            self.startup_control.blockSignals(True)
            self.startup_control.setChecked(not enabled)
            self.startup_control.blockSignals(False)
            QMessageBox.warning(self, "设置失败", f"无法更新开机启动设置：{exc}")

    def change_width(self, width: int) -> None:
        self.resize(width, self.height())

    def change_opacity(self, value: int) -> None:
        self.setWindowOpacity(value / 100)
        self.opacity_value.setText(f"{value}%")
        self.settings.setValue("window/opacity", value)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        if hasattr(self, "width_control"):
            self.width_control.blockSignals(True)
            self.width_control.setValue(self.width())
            self.width_control.blockSignals(False)
            self.settings.setValue("window/width", self.width())
            self.settings.setValue("window/height", self.height())

    def _install_local_shortcuts(self) -> None:
        # On Windows these are also registered globally below. These local
        # shortcuts provide a fallback on other platforms.
        toggle = QShortcut(QKeySequence("Ctrl+Shift+Space"), self)
        toggle.setContext(Qt.ShortcutContext.ApplicationShortcut)
        toggle.activated.connect(self.toggle_visibility)
        self._shortcuts = [toggle]
        for number in range(1, 10):
            shortcut = QShortcut(QKeySequence(f"Alt+{number}"), self)
            shortcut.setContext(Qt.ShortcutContext.ApplicationShortcut)
            shortcut.activated.connect(
                lambda n=number: self.copy_by_index(n - 1)
            )
            self._shortcuts.append(shortcut)

    def refresh_list(self, *_args, select_id: int | None = None) -> None:
        clips = self.store.all()
        query = self.search.text().strip().casefold() if hasattr(self, "search") else ""
        self.list_widget.clear()
        visible = [
            clip for clip in clips
            if not query or query in str(clip["content"]).casefold()
        ]

        for index, clip in enumerate(visible, start=1):
            item = QListWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, int(clip["id"]))
            row = ClipRow(
                clip, index, self.copy_clip, self.edit_clip, self.delete_clip
            )
            if select_id is not None and int(clip["id"]) == select_id:
                row.setObjectName("clipRowSelected")
            item.setSizeHint(row.sizeHint())
            self.list_widget.addItem(item)
            self.list_widget.setItemWidget(item, row)
            if select_id is not None and int(clip["id"]) == select_id:
                self.list_widget.setCurrentItem(item)

        total = len(clips)
        done = sum(int(clip["done"]) for clip in clips)
        self.count_label.setText(f"{total} 条 · 已复制 {done}")
        if not visible:
            self.status_label.setText("没有匹配内容" if query else "列表为空，先添加一条内容")
        else:
            self.status_label.setText("拖动可排序")

    def clipboard_changed(self) -> None:
        clipboard = QApplication.clipboard()
        mime = clipboard.mimeData()
        # File and image clipboard data may also expose a textual representation.
        if mime is None or mime.hasUrls() or mime.hasImage() or not mime.hasText():
            return
        text = mime.text()
        if not text or not text.strip():
            return
        self._pending_clipboard_text = text
        self.clipboard_preview.setPlainText(text)
        self.preview_state.setText("待添加")
        self.preview_add_button.setEnabled(True)
        self.preview_panel.show()

    def add_preview(self) -> None:
        content = self._pending_clipboard_text
        if content is None:
            return
        self.store.add_many([content])
        self._pending_clipboard_text = None
        self.preview_add_button.setEnabled(False)
        self.preview_state.setText("已添加")
        self.preview_panel.hide()
        latest = self.store.all()[-1]
        self.refresh_list(select_id=int(latest["id"]))

    def add_one(self) -> None:
        content = self.input.text()
        if not content.strip():
            return
        self.store.add_many([content])
        self.input.clear()
        latest = self.store.all()[-1]
        self.refresh_list(select_id=int(latest["id"]))
        self.input.setFocus()

    def batch_import(self) -> None:
        dialog = BatchImportDialog(self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            contents = dialog.imported_contents()
            self.store.add_many(contents)
            self.refresh_list()
            self.status_label.setText(f"已导入 {len(contents)} 条内容")

    def copy_clip(self, clip_id: int) -> None:
        clips = self.store.all()
        current_index = next(
            (i for i, clip in enumerate(clips) if int(clip["id"]) == clip_id),
            None,
        )
        if current_index is None:
            return
        content = str(clips[current_index]["content"])
        QApplication.clipboard().setText(content)
        self.store.mark_done(clip_id)

        next_id = None
        if current_index + 1 < len(clips):
            next_id = int(clips[current_index + 1]["id"])
        self.refresh_list(select_id=next_id if not self.search.text().strip() else clip_id)
        self.status_label.setText("已复制到系统剪贴板")

    def copy_by_index(self, index: int) -> None:
        clips = self.store.all()
        if 0 <= index < min(9, len(clips)):
            self.copy_clip(int(clips[index]["id"]))

    def edit_clip(self, clip_id: int) -> None:
        clip = next((c for c in self.store.all() if int(c["id"]) == clip_id), None)
        if clip is None:
            return
        dialog = EditClipDialog(str(clip["content"]), self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            new_content = dialog.content()
            if not new_content.strip():
                QMessageBox.warning(self, "内容不能为空", "请保留至少一个字符。")
                return
            self.store.update(clip_id, new_content)
            self.refresh_list(select_id=clip_id)

    def delete_clip(self, clip_id: int) -> None:
        self.store.delete(clip_id)
        self.refresh_list()

    def save_order(self) -> None:
        ids = [
            int(self.list_widget.item(index).data(Qt.ItemDataRole.UserRole))
            for index in range(self.list_widget.count())
        ]
        # If a search filter is active, preserve the relative order of hidden
        # rows and only apply a full reorder when every item is visible.
        if len(ids) == len(self.store.all()):
            self.store.reorder(ids)
        else:
            self.status_label.setText("请清除搜索条件后再调整完整列表顺序")
            self.refresh_list()

    def clear_completed(self) -> None:
        clips = self.store.all()
        completed = sum(int(clip["done"]) for clip in clips)
        if completed == 0:
            return
        answer = QMessageBox.question(
            self,
            "清除已复制内容",
            f"确定删除已复制的 {completed} 条内容吗？",
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.store.clear_completed()
            self.refresh_list()

    def clear_all(self) -> None:
        if not self.store.all():
            return
        answer = QMessageBox.question(
            self,
            "清空全部内容",
            "确定删除所有暂存内容吗？此操作无法撤销。",
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.store.clear_all()
            self.refresh_list()

    def toggle_visibility(self) -> None:
        if self.isVisible():
            self.hide()
        else:
            self.show()
            self.raise_()
            self.activateWindow()
            self.input.setFocus()

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt override
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
            event.accept()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt override
        # There is no tray icon in this MVP, so closing exits the application.
        event.accept()


class WindowsGlobalHotkeys(QAbstractNativeEventFilter):
    """Register Ctrl+Shift+Space and Alt+1..9 globally on Windows."""

    WM_HOTKEY = 0x0312
    MOD_ALT = 0x0001
    MOD_CONTROL = 0x0002
    MOD_SHIFT = 0x0004
    MOD_NOREPEAT = 0x4000
    VK_SPACE = 0x20

    def __init__(self, window: QuickClipWindow) -> None:
        super().__init__()
        self.window = window
        self.registered_ids: list[int] = []
        self.failed: list[str] = []
        self.user32 = None

        if sys.platform != "win32":
            return

        self.user32 = ctypes.windll.user32
        self.user32.RegisterHotKey.argtypes = [
            wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT
        ]
        self.user32.RegisterHotKey.restype = wintypes.BOOL
        self.user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
        self.user32.UnregisterHotKey.restype = wintypes.BOOL
        self._register(1, self.MOD_CONTROL | self.MOD_SHIFT, self.VK_SPACE, "Ctrl+Shift+Space")
        for number in range(1, 10):
            self._register(10 + number, self.MOD_ALT, ord(str(number)), f"Alt+{number}")

    def _register(self, hotkey_id: int, modifiers: int, vk: int, label: str) -> None:
        if self.user32.RegisterHotKey(None, hotkey_id, modifiers | self.MOD_NOREPEAT, vk):
            self.registered_ids.append(hotkey_id)
        else:
            self.failed.append(label)

    def nativeEventFilter(self, event_type, message):  # noqa: N802 - Qt override
        if self.user32 is None:
            return False, 0
        try:
            msg = wintypes.MSG.from_address(int(message))
        except (TypeError, ValueError, OSError):
            return False, 0
        if msg.message != self.WM_HOTKEY:
            return False, 0

        hotkey_id = int(msg.wParam)
        if hotkey_id == 1:
            QTimer.singleShot(0, self.window.toggle_visibility)
        elif 11 <= hotkey_id <= 19:
            number = hotkey_id - 10
            QTimer.singleShot(0, lambda n=number: self.window.copy_by_index(n - 1))
        return True, 0

    def unregister_all(self) -> None:
        if self.user32 is not None:
            for hotkey_id in self.registered_ids:
                self.user32.UnregisterHotKey(None, hotkey_id)
            self.registered_ids.clear()


STYLESHEET = """
QMainWindow, QDialog { background: #101825; }
QMenu { background: #1a2230; color: #e8edf5; border: 1px solid #344154; padding: 5px; }
QMenu::item { padding: 7px 18px; }
QMenu::item:selected { background: #2b394c; }
QWidget#central { background: #101825; color: #e8edf5; }
QLabel { color: #e8edf5; }
QLabel#appTitle { font-size: 23px; font-weight: 700; color: #f4f7fb; }
QLabel#mutedLabel, QLabel#dialogIntro { color: #8995a7; font-size: 11px; }
QLabel#topmostLabel { color: #72d6b1; background: #18352f; border-radius: 10px; padding: 5px 9px; font-size: 11px; }
QLabel#sectionTitle { color: #dce4ef; font-size: 13px; font-weight: 650; }
QLabel#fieldLabel { color: #b7c2d2; font-weight: 600; }
QLineEdit, QPlainTextEdit, QComboBox, QSpinBox {
    background: #1a2230; color: #edf2f8; border: 1px solid #2b3748;
    border-radius: 9px; padding: 9px 11px; selection-background-color: #3b82f6;
}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus { border: 1px solid #548ce8; }
QCheckBox { color: #b7c8de; spacing: 6px; font-size: 11px; }
QCheckBox::indicator { width: 15px; height: 15px; border-radius: 4px; border: 1px solid #526783; background: #1b2839; }
QCheckBox::indicator:checked { background: #4a89f5; border-color: #4a89f5; }
QSlider::groove:horizontal { height: 4px; background: #34465f; border-radius: 2px; }
QSlider::handle:horizontal { background: #76a9ff; width: 13px; margin: -5px 0; border-radius: 6px; }
QSpinBox { padding: 4px 5px; min-width: 64px; }
QComboBox::drop-down { border: 0; width: 22px; }
QPushButton {
    background: #222c3b; color: #dce5f1; border: 1px solid #344154;
    border-radius: 8px; padding: 7px 10px; font-size: 11px;
}
QPushButton:hover { background: #2b394c; border-color: #4b5d76; }
QPushButton:pressed { background: #182231; }
QPushButton#primaryButton { background: #427ff0; color: white; border: 1px solid #427ff0; font-weight: 650; }
QPushButton#primaryButton:hover { background: #4a89f5; }
QPushButton#primaryButton:disabled { background: #293546; color: #8290a3; border: 1px solid #344154; }
QPushButton#secondaryButton { background: #1d2a3c; color: #a9c9ff; border: 1px solid #304665; }
QPushButton#copyButton { background: #214b43; color: #9de6cb; border: 1px solid #2d6658; font-weight: 650; }
QPushButton#copyButton:hover { background: #286052; }
QPushButton#quietButton { background: transparent; color: #9aa7b9; border: 1px solid transparent; padding: 4px; }
QPushButton#quietButton:hover { background: #263244; color: #e8edf5; }
QPushButton#dangerButton { background: transparent; color: #e39a9a; border: 1px solid #54333a; }
QPushButton#dangerButton:hover { background: #38232a; }
QListWidget#clipList, QListWidget {
    background: #151c27; border: 1px solid #263244; border-radius: 12px;
    padding: 6px; outline: 0;
}
QListWidget::item { background: transparent; border: 0; }
QListWidget::item:selected { background: transparent; }
QWidget#clipRow { background: #1c2a3d; border: 1px solid #2a3749; border-radius: 10px; }
QWidget#clipRow:hover { background: #202d3e; border-color: #40516a; }
QWidget#clipRowSelected { background: #202f43; border: 1px solid #4a78b8; border-radius: 10px; }
QLabel#clipNumber { color: #71829a; font-size: 11px; font-weight: 700; }
QLabel#clipText { color: #e0e7f0; font-size: 12px; }
QLabel#pendingState { color: #8293a9; font-size: 10px; }
QLabel#doneState { color: #6ed2ad; font-size: 10px; }
QScrollBar:vertical { background: transparent; width: 9px; margin: 3px; }
QScrollBar::handle:vertical { background: #35445a; border-radius: 4px; min-height: 25px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QDialogButtonBox { button-layout: 0; }
"""


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)
    app.setFont(QFont("Microsoft YaHei UI", 9))
    app.setStyle("Fusion")

    window = QuickClipWindow()
    window.show()

    hotkeys = WindowsGlobalHotkeys(window)
    app.installNativeEventFilter(hotkeys)
    if hotkeys.failed:
        window.status_label.setText(
            "部分全局快捷键注册失败：" + ", ".join(hotkeys.failed)
        )

    app.aboutToQuit.connect(hotkeys.unregister_all)
    app.aboutToQuit.connect(window.store.close)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())

