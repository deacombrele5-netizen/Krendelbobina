"""Графический интерфейс Codex Limit на PySide6."""
from __future__ import annotations

import json
import sys
import webbrowser
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QLabel, QPushButton, QLineEdit, QTabWidget, QTextEdit, QProgressBar,
    QMessageBox, QFrame, QScrollArea,
)

from .backend import CodexBackend
from .config import APP_NAME, APP_VERSION


STYLE = """
QWidget { background: #17191d; color: #e7e9ed; font-family: "Segoe UI"; font-size: 10pt; }
QMainWindow { background: #17191d; }
QFrame#Panel { background: #202329; border: 1px solid #30343c; border-radius: 9px; }
QLabel#Heading { font-size: 17pt; font-weight: 600; }
QLabel#Muted { color: #a4aab4; }
QPushButton { background: #303640; border: 1px solid #454c58; border-radius: 6px; padding: 8px 13px; }
QPushButton:hover { background: #3a424e; }
QPushButton:disabled { color: #777e88; background: #24282e; }
QLineEdit { background: #20242a; border: 1px solid #424955; border-radius: 6px; padding: 9px; }
QTextEdit { background: #1d2025; border: 1px solid #303640; border-radius: 6px; padding: 7px; }
QProgressBar { background: #30343b; border: 0; border-radius: 5px; height: 10px; text-align: center; }
QProgressBar::chunk { background: #6b9bd2; border-radius: 5px; }
QTabWidget::pane { border: 1px solid #303640; border-radius: 7px; }
QTabBar::tab { background: #202329; padding: 9px 15px; margin-right: 3px; }
QTabBar::tab:selected { background: #343b46; }
"""

def pretty(value: Any) -> str:
    if value is None:
        return "Нет данных"
    try:
        return json.dumps(value, ensure_ascii=False, indent=2)
    except TypeError:
        return str(value)


def get_nested(data: dict, *keys: str) -> Any:
    current: Any = data
    for key in keys:
        if not isinstance(current, dict):
            return None
        current = current.get(key)
    return current


def timestamp_text(value: Any) -> str:
    if not isinstance(value, (int, float)):
        return "Нет данных"
    try:
        if value > 10_000_000_000:
            value /= 1000
        return datetime.fromtimestamp(value).astimezone().strftime("%d.%m.%Y %H:%M:%S")
    except (ValueError, OSError, OverflowError):
        return "Нет данных"


class InfoPanel(QFrame):
    def __init__(self, title: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("Panel")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(15, 13, 15, 13)
        self.title = QLabel(title)
        self.title.setStyleSheet("font-weight: 600; color: #cbd2dc;")
        self.value = QLabel("Нет данных")
        self.value.setWordWrap(True)
        self.value.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.value.setStyleSheet("font-size: 15pt;")
        layout.addWidget(self.title)
        layout.addWidget(self.value)


class LimitPanel(QFrame):
    def __init__(self, title: str):
        super().__init__()
        self.setObjectName("Panel")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(15, 13, 15, 13)
        self.heading = QLabel(title)
        self.heading.setStyleSheet("font-weight: 600;")
        self.percent = QLabel("Нет данных")
        self.percent.setStyleSheet("font-size: 19pt;")
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.reset = QLabel("Сброс: Нет данных")
        self.window = QLabel("Окно: Нет данных")
        self.remaining = QLabel("Остаток: Нет данных")
        for widget in (self.heading, self.percent, self.progress, self.reset, self.window, self.remaining):
            layout.addWidget(widget)

    def update_limit(self, data: Any) -> None:
        if not isinstance(data, dict):
            self.percent.setText("Нет данных")
            self.progress.setValue(0)
            self.reset.setText("Сброс: Нет данных")
            self.window.setText("Окно: Нет данных")
            self.remaining.setText("Остаток: Нет данных")
            return
        used = data.get("usedPercent")
        if isinstance(used, (int, float)):
            used = max(0, min(100, float(used)))
            self.percent.setText(f"Использовано: {used:.0f}%")
            self.progress.setValue(round(used))
            self.remaining.setText(f"Остаток: {100-used:.0f}%")
        else:
            self.percent.setText("Использовано: Нет данных")
            self.progress.setValue(0)
            self.remaining.setText("Остаток: Нет данных")
        reset = timestamp_text(data.get("resetsAt"))
        self.reset.setText(f"Сброс: {reset}")
        mins = data.get("windowDurationMins")
        self.window.setText(f"Окно: {mins} мин." if isinstance(mins, (int, float)) else "Окно: Нет данных")


class LoginPage(QWidget):
    def __init__(self, backend: CodexBackend):
        super().__init__()
        self.backend = backend
        layout = QVBoxLayout(self)
        layout.setContentsMargins(45, 35, 45, 35)
        layout.addStretch()
        title = QLabel("Codex Limit")
        title.setObjectName("Heading")
        subtitle = QLabel("Подключение к установленному Codex CLI")
        subtitle.setObjectName("Muted")
        layout.addWidget(title)
        layout.addWidget(subtitle)
        layout.addSpacing(20)
        self.chatgpt_button = QPushButton("Войти через ChatGPT")
        self.chatgpt_button.clicked.connect(self.backend.start_chatgpt_login)
        layout.addWidget(self.chatgpt_button)
        layout.addSpacing(10)
        self.api_key = QLineEdit()
        self.api_key.setPlaceholderText("OpenAI API Key")
        self.api_key.setEchoMode(QLineEdit.Password)
        layout.addWidget(self.api_key)
        self.api_button = QPushButton("Войти с помощью API Key")
        self.api_button.clicked.connect(self._api_login)
        layout.addWidget(self.api_button)
        self.note = QLabel(
            "API Key использует API-биллинг и не открывает лимиты подписки ChatGPT. "
            "Ключ передаётся локальному Codex CLI и не показывается в журнале."
        )
        self.note.setWordWrap(True)
        self.note.setObjectName("Muted")
        layout.addWidget(self.note)
        self.state = QLabel("Подключение к Codex App Server…")
        self.state.setObjectName("Muted")
        layout.addWidget(self.state)
        layout.addStretch()

    def _api_login(self) -> None:
        key = self.api_key.text().strip()
        if not key:
            QMessageBox.warning(self, "Codex Limit", "Сначала введите API Key.")
            return
        self.backend.start_api_login(key)
        self.api_key.clear()


class Dashboard(QWidget):
    def __init__(self, backend: CodexBackend):
        super().__init__()
        self.backend = backend
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        top = QHBoxLayout()
        heading = QLabel("Обзор аккаунта")
        heading.setObjectName("Heading")
        self.refresh_button = QPushButton("Обновить")
        self.refresh_button.clicked.connect(backend.request_refresh)
        self.logout_button = QPushButton("Выйти")
        self.logout_button.clicked.connect(backend.logout)
        top.addWidget(heading)
        top.addStretch()
        top.addWidget(self.refresh_button)
        top.addWidget(self.logout_button)
        root.addLayout(top)

        grid = QGridLayout()
        self.email = InfoPanel("Аккаунт")
        self.plan = InfoPanel("План")
        self.auth = InfoPanel("Способ входа")
        self.status = InfoPanel("Состояние")
        grid.addWidget(self.email, 0, 0)
        grid.addWidget(self.plan, 0, 1)
        grid.addWidget(self.auth, 1, 0)
        grid.addWidget(self.status, 1, 1)
        root.addLayout(grid)

        limits_title = QLabel("Лимиты ChatGPT")
        limits_title.setStyleSheet("font-size: 13pt; font-weight: 600;")
        root.addWidget(limits_title)
        limits_grid = QGridLayout()
        self.primary = LimitPanel("Основной лимит")
        self.secondary = LimitPanel("Дополнительный лимит")
        limits_grid.addWidget(self.primary, 0, 0)
        limits_grid.addWidget(self.secondary, 0, 1)
        root.addLayout(limits_grid)

        self.extra = QTextEdit()
        self.extra.setReadOnly(True)
        self.extra.setMinimumHeight(90)
        root.addWidget(QLabel("Дополнительные сведения"))
        root.addWidget(self.extra)

    def set_account(self, data: dict) -> None:
        account = data.get("account") if isinstance(data.get("account"), dict) else {}
        email = account.get("email") or data.get("email") or account.get("emailAddress") or "Нет данных"
        plan = data.get("planType") or account.get("planType") or "Нет данных"
        mode = data.get("authMode") or account.get("type") or "Нет данных"
        labels = {
            "chatgpt": "ChatGPT",
            "apikey": "API Key",
            "apiKey": "API Key",
            "chatgptAuthTokens": "ChatGPT (внешний токен)",
            "personalAccessToken": "Personal Access Token",
        }
        self.email.value.setText(str(email))
        self.plan.value.setText(str(plan))
        self.auth.value.setText(labels.get(str(mode), str(mode)))
        self.status.value.setText("Авторизован" if mode not in (None, "", "Нет данных") else "Нет подтверждённой авторизации")

    def set_limits(self, data: dict) -> None:
        limits = data.get("rateLimits") if isinstance(data.get("rateLimits"), dict) else data
        self.primary.update_limit(limits.get("primary"))
        self.secondary.update_limit(limits.get("secondary"))
        extras = {}
        for key in ("credits", "individualLimit", "spendControlReached", "planType"):
            if key in data:
                extras[key] = data[key]
            elif key in limits:
                extras[key] = limits[key]
        self.extra.setPlainText(pretty(extras) if extras else "Дополнительные сведения от сервера не поступили.")

    def set_usage(self, data: dict) -> None:
        if data:
            self.extra.setPlainText(pretty(data))


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} {APP_VERSION}")
        self.resize(980, 720)
        self.backend = CodexBackend()
        self.tabs = QTabWidget()
        self.login_page = LoginPage(self.backend)
        self.dashboard = Dashboard(self.backend)
        self.tabs.addTab(self.login_page, "Вход")
        self.tabs.addTab(self.dashboard, "Панель")
        self.tabs.setTabEnabled(1, False)

        self.log_view = QTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMinimumHeight(130)
        self.log_view.setPlaceholderText("Журнал подключения и диагностики")
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.addWidget(self.tabs, 1)
        layout.addWidget(QLabel("Журнал"))
        layout.addWidget(self.log_view)
        self.setCentralWidget(container)

        self.backend.status.connect(self._status)
        self.backend.log.connect(self._append_log)
        self.backend.account_changed.connect(self.dashboard.set_account)
        self.backend.limits_changed.connect(self.dashboard.set_limits)
        self.backend.usage_changed.connect(self.dashboard.set_usage)
        self.backend.login_url.connect(self._open_login)
        self.backend.login_finished.connect(self._login_finished)
        self.backend.auth_changed.connect(self._auth_changed)
        self.backend.connected_changed.connect(self._connected_changed)
        self.backend.error.connect(self._show_error)

        self.backend.start()

    def _status(self, message: str) -> None:
        self.login_page.state.setText(message)
        self.statusBar().showMessage(message)

    def _append_log(self, message: str) -> None:
        self.log_view.append(message)

    def _open_login(self, url: str) -> None:
        self._append_log("Открываю страницу авторизации в браузере.")
        webbrowser.open(url)

    def _login_finished(self, success: bool, message: str) -> None:
        if success:
            self.tabs.setTabEnabled(1, True)
            self.tabs.setCurrentWidget(self.dashboard)
            self.statusBar().showMessage(message)
        else:
            QMessageBox.warning(self, "Авторизация Codex", message)

    def _auth_changed(self, authenticated: bool) -> None:
        self.tabs.setTabEnabled(1, authenticated)
        if authenticated:
            self.tabs.setCurrentWidget(self.dashboard)
        elif self.backend.connected:
            self.tabs.setCurrentWidget(self.login_page)

    def _connected_changed(self, connected: bool) -> None:
        self.login_page.chatgpt_button.setEnabled(connected)
        self.login_page.api_button.setEnabled(connected)
        self.dashboard.refresh_button.setEnabled(connected)
        self.dashboard.logout_button.setEnabled(connected)
        if not connected:
            self.login_page.state.setText("Нет подключения к Codex App Server")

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
