""""Современный графический интерфейс Codex Limit."""
from __future__ import annotations

import json
import sys
import webbrowser
from datetime import datetime
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QGridLayout, QLabel, QPushButton, QLineEdit, QProgressBar,
    QMessageBox, QFrame, QStackedWidget, QSizePolicy,
)

from .backend import CodexBackend
from .config import APP_NAME, APP_VERSION


STYLE = """
* { font-family: "Segoe UI"; font-size: 10pt; }
QWidget { background: #17191e; color: #e8eaf0; }
QMainWindow { background: #17191e; }
QLabel#Heading { font-size: 23pt; font-weight: 650; color: #f4f6fa; }
QLabel#Section { font-size: 14pt; font-weight: 600; color: #f0f2f6; }
QLabel#Muted { color: #9da5b2; }
QFrame#Surface { background: #20242b; border: 1px solid #303641; border-radius: 16px; }
QPushButton { background: #343c49; color: #f4f6fa; border: 1px solid #465163; border-radius: 12px; padding: 11px 17px; }
QPushButton:hover { background: #414c5c; border-color: #65758b; }
QPushButton:pressed { background: #29313d; }
QPushButton:disabled { color: #747d8a; background: #252a32; border-color: #303641; }
QPushButton#Primary { background: #d7e5fa; color: #172231; border: 0; font-weight: 650; }
QPushButton#Primary:hover { background: #e7effb; }
QLineEdit { background: #171b21; border: 1px solid #3b4552; border-radius: 11px; padding: 12px 13px; selection-background-color: #526b8b; }
QLineEdit:focus { border: 1px solid #8eadd6; }
QProgressBar { background: #343b46; border: 0; border-radius: 6px; min-height: 12px; max-height: 12px; text-align: center; }
QProgressBar::chunk { background: #91b6e5; border-radius: 6px; }
"""


def timestamp_text(value: Any) -> str:
    if not isinstance(value, (int, float)):
        return ""
    try:
        if value > 10_000_000_000:
            value /= 1000
        return datetime.fromtimestamp(value).astimezone().strftime("%d.%m.%Y %H:%M")
    except (ValueError, OSError, OverflowError):
        return ""


class Surface(QFrame):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("Surface")


class LoginPage(QWidget):
    def __init__(self, backend: CodexBackend):
        super().__init__()
        self.backend = backend
        outer = QVBoxLayout(self)
        outer.setContentsMargins(34, 30, 34, 30)
        outer.addStretch(1)

        card = Surface()
        card.setMaximumWidth(560)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(34, 32, 34, 34)
        layout.setSpacing(14)

        eyebrow = QLabel("CODEX APP")
        eyebrow.setObjectName("Muted")
        title = QLabel("Codex Limit")
        title.setObjectName("Heading")
        subtitle = QLabel("Просмотр лимитов и использования Codex")
        subtitle.setObjectName("Muted")
        subtitle.setWordWrap(True)

        self.chatgpt_button = QPushButton("Войти в Codex")
        self.chatgpt_button.setObjectName("Primary")
        self.chatgpt_button.setMinimumHeight(46)
        self.chatgpt_button.clicked.connect(self.backend.start_chatgpt_login)

        separator = QLabel("или используйте API Key")
        separator.setObjectName("Muted")
        self.api_key = QLineEdit()
        self.api_key.setPlaceholderText("OpenAI API Key")
        self.api_key.setEchoMode(QLineEdit.Password)
        self.api_key.returnPressed.connect(self._api_login)
        self.api_button = QPushButton("Продолжить с API Key")
        self.api_button.setMinimumHeight(44)
        self.api_button.clicked.connect(self._api_login)

        note = QLabel("Вход выполняется через установленный Codex CLI. API Key использует отдельный API-биллинг и не показывает лимиты подписки.")
        note.setObjectName("Muted")
        note.setWordWrap(True)

        for widget in (eyebrow, title, subtitle):
            layout.addWidget(widget)
        layout.addSpacing(10)
        layout.addWidget(self.chatgpt_button)
        layout.addWidget(separator)
        layout.addWidget(self.api_key)
        layout.addWidget(self.api_button)
        layout.addSpacing(4)
        layout.addWidget(note)

        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(card)
        row.addStretch(1)
        outer.addLayout(row)
        outer.addStretch(1)

    def _api_login(self) -> None:
        key = self.api_key.text().strip()
        if not key:
            QMessageBox.information(self, "Codex Limit", "Введите API Key.")
            return
        self.api_key.clear()
        self.backend.start_api_login(key)

    def set_connected(self, connected: bool) -> None:
        self.chatgpt_button.setEnabled(connected)
        self.api_button.setEnabled(connected)


class LimitPanel(Surface):
    def __init__(self, title: str):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(9)

        self.heading = QLabel(title)
        self.heading.setObjectName("Section")
        self.percent = QLabel("")
        self.percent.setStyleSheet("font-size: 21pt; font-weight: 650;")
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.reset = QLabel("")
        self.reset.setObjectName("Muted")
        self.window = QLabel("")
        self.window.setObjectName("Muted")
        self.remaining = QLabel("")
        self.remaining.setObjectName("Muted")

        for widget in (self.heading, self.percent, self.progress, self.remaining, self.reset, self.window):
            layout.addWidget(widget)
        self.hide()

    def update_limit(self, data: Any) -> None:
        if not isinstance(data, dict):
            self.hide()
            return

        used = data.get("usedPercent")
        if not isinstance(used, (int, float)):
            self.hide()
            return

        used = max(0.0, min(100.0, float(used)))
        self.percent.setText(f"{used:.0f}% использовано")
        self.progress.setValue(round(used))
        self.remaining.setText(f"Осталось {100 - used:.0f}%")
        reset = timestamp_text(data.get("resetsAt"))
        self.reset.setText(f"Сброс: {reset}" if reset else "")
        mins = data.get("windowDurationMins")
        self.window.setText(f"Период: {mins:g} мин." if isinstance(mins, (int, float)) else "")
        self.show()


class Dashboard(QWidget):
    def __init__(self, backend: CodexBackend):
        super().__init__()
        self.backend = backend
        root = QVBoxLayout(self)
        root.setContentsMargins(26, 22, 26, 22)
        root.setSpacing(18)

        top = QHBoxLayout()
        title = QLabel("Лимиты Codex")
        title.setObjectName("Heading")
        self.refresh_button = QPushButton("Обновить")
        self.refresh_button.clicked.connect(backend.request_refresh)
        self.logout_button = QPushButton("Выйти")
        self.logout_button.clicked.connect(backend.logout)
        top.addWidget(title)
        top.addStretch(1)
        top.addWidget(self.refresh_button)
        top.addWidget(self.logout_button)
        root.addLayout(top)

        self.account_line = QLabel("")
        self.account_line.setObjectName("Muted")
        root.addWidget(self.account_line)

        self.waiting = QLabel("Здесь появятся данные об использовании, когда Codex их предоставит.")
        self.waiting.setObjectName("Muted")
        self.waiting.setWordWrap(True)
        root.addWidget(self.waiting)

        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(14)
        self.primary = LimitPanel("Основной лимит")
        self.secondary = LimitPanel("Дополнительный лимит")
        grid.addWidget(self.primary, 0, 0)
        grid.addWidget(self.secondary, 0, 1)
        root.addLayout(grid)
        root.addStretch(1)

    def set_account(self, data: dict) -> None:
        account = data.get("account") if isinstance(data.get("account"), dict) else {}
        email = account.get("email") or data.get("email") or account.get("emailAddress") or ""
        plan = data.get("planType") or account.get("planType") or ""
        parts = [str(x) for x in (email, plan) if x]
        self.account_line.setText("   ·   ".join(parts))

    def set_limits(self, data: dict) -> None:
        limits = data.get("rateLimits") if isinstance(data.get("rateLimits"), dict) else data
        self.primary.update_limit(limits.get("primary"))
        self.secondary.update_limit(limits.get("secondary"))
        has_limits = not self.primary.isHidden() or not self.secondary.isHidden()
        self.waiting.setVisible(not has_limits)

    def set_usage(self, data: dict) -> None:
        # Usage payload can vary by Codex CLI version. Keep unsupported fields hidden.
        if not isinstance(data, dict):
            return


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} {APP_VERSION}")
        self.resize(960, 680)
        self.setMinimumSize(720, 520)

        self.backend = CodexBackend()
        self.stack = QStackedWidget()
        self.login_page = LoginPage(self.backend)
        self.dashboard = Dashboard(self.backend)
        self.stack.addWidget(self.login_page)
        self.stack.addWidget(self.dashboard)
        self.stack.setCurrentWidget(self.login_page)
        self.setCentralWidget(self.stack)

        self._login_confirmed = False
        self.backend.account_changed.connect(self.dashboard.set_account)
        self.backend.limits_changed.connect(self.dashboard.set_limits)
        self.backend.usage_changed.connect(self.dashboard.set_usage)
        self.backend.login_url.connect(self._open_login)
        self.backend.login_finished.connect(self._login_finished)
        self.backend.auth_changed.connect(self._auth_changed)
        self.backend.connected_changed.connect(self._connected_changed)
        self.backend.error.connect(self._show_error)
        self.backend.start()

    def _open_login(self, url: str) -> None:
        webbrowser.open(url)

    def _login_finished(self, success: bool, message: str) -> None:
        if success:
            self._login_confirmed = True
            self.stack.setCurrentWidget(self.dashboard)
            self.backend.request_refresh()
        else:
            QMessageBox.warning(self, "Вход в Codex", message)

    def _auth_changed(self, authenticated: bool) -> None:
        # A cached CLI session must not silently open the dashboard.
        if not authenticated and self._login_confirmed:
            self._login_confirmed = False
            self.stack.setCurrentWidget(self.login_page)

    def _connected_changed(self, connected: bool) -> None:
        self.login_page.set_connected(connected)
        self.dashboard.refresh_button.setEnabled(connected)
        self.dashboard.logout_button.setEnabled(connected)

    def _show_error(self, message: str) -> None:
        QMessageBox.critical(self, "Codex Limit", message)

    def closeEvent(self, event) -> None:
        self.backend.stop()
        event.accept()


def run() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setFont(QFont("Segoe UI", 10))
    app.setStyleSheet(STYLE)
    window = MainWindow()
    window.show()
    return app.exec()
