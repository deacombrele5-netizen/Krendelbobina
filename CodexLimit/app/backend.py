"""Codex App Server: запуск процесса, JSONL RPC и чтение аккаунта."""
from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

from PySide6.QtCore import QThread, Signal

from .config import APP_VERSION, CUSTOM_NPM_PREFIX, LOG_FILE, REFRESH_INTERVAL_SECONDS, RPC_TIMEOUT_SECONDS


def find_node() -> str | None:
    """Найти node.exe, включая типичные установки Windows и npm."""
    candidates = [
        shutil.which("node.exe"),
        shutil.which("node"),
        str(CUSTOM_NPM_PREFIX / "node.exe"),
        str(Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "nodejs" / "node.exe"),
        str(Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "nodejs" / "node.exe"),
    ]
    for item in candidates:
        if item and Path(item).is_file():
            return str(Path(item))
    return None


def find_codex_entrypoint() -> str | None:
    """Найти JS entrypoint пакета @openai/codex без запуска .cmd-обёртки."""
    prefixes = [
        CUSTOM_NPM_PREFIX,
        Path(os.environ["NPM_CONFIG_PREFIX"]) if os.environ.get("NPM_CONFIG_PREFIX") else None,
        Path(os.environ["npm_config_prefix"]) if os.environ.get("npm_config_prefix") else None,
        Path(os.environ["APPDATA"]) / "npm" if os.environ.get("APPDATA") else None,
        Path(os.environ["LOCALAPPDATA"]) / "npm" if os.environ.get("LOCALAPPDATA") else None,
    ]
    for prefix in prefixes:
        if not prefix:
            continue
        candidates = [
            prefix / "node_modules" / "@openai" / "codex" / "bin" / "codex.js",
            prefix / "node_modules" / "@openai" / "codex" / "bin" / "codex",
        ]
        for candidate in candidates:
            if candidate.is_file():
                return str(candidate)
    return None


def find_codex() -> str | None:
    candidates: list[str] = []
    for name in ("codex.cmd", "codex.exe", "codex"):
        found = shutil.which(name)
        if found:
            candidates.append(found)

    prefixes = [
        CUSTOM_NPM_PREFIX,
        Path(os.environ["NPM_CONFIG_PREFIX"]) if os.environ.get("NPM_CONFIG_PREFIX") else None,
        Path(os.environ["npm_config_prefix"]) if os.environ.get("npm_config_prefix") else None,
        Path(os.environ["APPDATA"]) / "npm" if os.environ.get("APPDATA") else None,
        Path(os.environ["LOCALAPPDATA"]) / "npm" if os.environ.get("LOCALAPPDATA") else None,
    ]
    for prefix in prefixes:
        if prefix:
            for name in ("codex.cmd", "codex.exe", "codex"):
                candidates.append(str(prefix / name))

    seen: set[str] = set()
    for item in candidates:
        normalized = os.path.normcase(os.path.abspath(item))
        if normalized in seen:
            continue
        seen.add(normalized)
        if Path(item).is_file():
            return str(Path(item))
    return None


class CodexBackend(QThread):
    status = Signal(str)
    log = Signal(str)
    account_changed = Signal(dict)
    limits_changed = Signal(dict)
    usage_changed = Signal(dict)
    workspace_changed = Signal(dict)
    login_url = Signal(str)
    login_finished = Signal(bool, str)
    connected_changed = Signal(bool)
    auth_changed = Signal(bool)
    error = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.commands: queue.Queue = queue.Queue()
        self.incoming: queue.Queue = queue.Queue()
        self.process: subprocess.Popen | None = None
        self.alive = True
        self.connected = False
        self.next_id = 1
        self.last_stderr = ""
        self.last_stdout = ""
        self.account: dict[str, Any] = {}
        self.limits: dict[str, Any] = {}
        self.usage: dict[str, Any] = {}
        self.workspace: dict[str, Any] = {}
        self.active_login_id: str | None = None
        self._write_lock = threading.Lock()

    def request_refresh(self) -> None:
        self.commands.put(("refresh", None))

    def start_chatgpt_login(self) -> None:
        self.commands.put(("login_chatgpt", None))

    def start_api_login(self, api_key: str) -> None:
        self.commands.put(("login_api", api_key))

    def logout(self) -> None:
        self.commands.put(("logout", None))

    def stop(self) -> None:
        self.alive = False
        self.commands.put(("stop", None))
        if self.isRunning():
            self.wait(6000)

    def _log(self, message: str) -> None:
        line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {message}"
        self.log.emit(line)
        # Keep diagnostics after the window closes, but never write API keys.
        try:
            LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
            with LOG_FILE.open("a", encoding="utf-8") as stream:
                stream.write(line + "\n")
        except OSError:
            pass

    def _launch(self) -> None:
        executable = find_codex()
        node_executable = find_node()
        codex_entrypoint = find_codex_entrypoint()
        direct_node_available = bool(node_executable and codex_entrypoint)
        if not executable and not direct_node_available:
            raise RuntimeError(
                "Codex CLI не найден. Не найден ни codex.cmd в PATH/папке npm, "
                "ни пакет @openai/codex с доступным node.exe. "
                r"Ожидаемая папка npm: E:\Program language\Codex\npm"
            )

        if executable:
            self._log(f"Найден Codex CLI: {executable}")
        else:
            self._log("Codex найден по JS entrypoint; cmd-обёртка отсутствует.")
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        options = dict(
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            cwd=str(Path.home()),
            creationflags=creationflags,
        )

        # Prefer direct Node.js invocation. npm's Windows .cmd shim can fail
        # under redirected stdio and hides the real process exit diagnostics.
        if direct_node_available:
            command = [node_executable, codex_entrypoint, "app-server"]
            self._log(f"Запуск Codex напрямую через Node.js: {node_executable}")
            self._log(f"Точка входа Codex: {codex_entrypoint}")
            self.process = subprocess.Popen(command, **options)
        elif Path(executable).suffix.lower() in (".cmd", ".bat"):
            # Fallback for installations where the npm package layout differs.
            comspec = os.environ.get("COMSPEC") or "cmd.exe"
            command_line = f'call "{executable}" app-server'
            self._log("Прямой JS entrypoint не найден; используется npm .cmd fallback.")
            self.process = subprocess.Popen(
                [comspec, "/d", "/c", command_line],
                **options,
            )
        else:
            self.process = subprocess.Popen([executable, "app-server"], **options)

        threading.Thread(target=self._read_stdout, daemon=True, name="CodexStdout").start()
        threading.Thread(target=self._read_stderr, daemon=True, name="CodexStderr").start()
        self._log(f"Codex App Server запущен. PID: {self.process.pid}")

        init_result = self._rpc(
            "initialize",
            {
                "clientInfo": {
                    "name": "codex_limit",
                    "title": "Codex Limit",
                    "version": APP_VERSION,
                },
                "capabilities": {
                    "experimentalApi": True,
                },
            },
            timeout=45,
        )
        self._send({"method": "initialized", "params": {}})
        self.connected = True
        self.connected_changed.emit(True)
        self.status.emit("Подключено к Codex App Server")
        self._log("Handshake initialize → initialized выполнен")
        if init_result:
            self._log("Сервер вернул данные инициализации")

    def _read_stdout(self) -> None:
        assert self.process and self.process.stdout
        try:
            for raw in self.process.stdout:
                line = raw.strip()
                if not line:
                    continue
                self.last_stdout = line[-1500:]
                try:
                    self.incoming.put(json.loads(line))
                except json.JSONDecodeError:
                    self._log(f"Получена не-JSON строка stdout: {line[:250]}")
        except Exception as exc:
            self.incoming.put({"_reader_error": str(exc)})

    def _read_stderr(self) -> None:
        assert self.process and self.process.stderr
        try:
            for raw in self.process.stderr:
                line = raw.strip()
                if line:
                    self.last_stderr = line[-1800:]
                    self._log(f"Codex stderr: {line}")
        except Exception as exc:
            self._log(f"Ошибка чтения stderr: {exc}")

    def _send(self, payload: dict[str, Any]) -> None:
        if not self.process or not self.process.stdin:
            raise RuntimeError("stdin Codex App Server не создан")
        if self.process.poll() is not None:
            raise RuntimeError(self._diagnostic("Codex App Server уже завершился"))
        data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n"
        with self._write_lock:
            try:
                self.process.stdin.write(data)
                self.process.stdin.flush()
            except (BrokenPipeError, OSError) as exc:
                raise RuntimeError(self._diagnostic(f"Ошибка записи в сервер: {exc}")) from exc

    def _rpc(self, method: str, params: dict | None = None, timeout: int = RPC_TIMEOUT_SECONDS) -> dict:
        request_id = self.next_id
        self.next_id += 1
        self._send({"id": request_id, "method": method, "params": params or {}})
        deadline = time.monotonic() + timeout

        while time.monotonic() < deadline:
            try:
                # Consume a response already emitted by the server before checking
                # its exit status; stdout and process termination can race on Windows.
                message = self.incoming.get(timeout=0.2)
            except queue.Empty:
                if not self.process or self.process.poll() is not None:
                    time.sleep(0.15)
                    raise RuntimeError(self._diagnostic(f"Процесс завершился во время {method}"))
                continue
            if message.get("_reader_error"):
                raise RuntimeError(message["_reader_error"])
            if message.get("id") == request_id:
                if "error" in message:
                    error = message["error"]
                    raise RuntimeError(f"{method}: {error.get('message', error)}")
                result = message.get("result", {})
                return result if isinstance(result, dict) else {"value": result}
            self._dispatch(message)

        raise TimeoutError(self._diagnostic(f"Тайм-аут метода {method}, ожидание {timeout} сек."))

    def _diagnostic(self, title: str) -> str:
        code = self.process.poll() if self.process else "процесс не создан"
        parts = [title, f"Код завершения процесса: {code}"]
        if self.last_stderr:
            parts.append("Последний stderr: " + self.last_stderr)
        if self.last_stdout:
            parts.append("Последний stdout: " + self.last_stdout)
        return "\n".join(parts)

    @staticmethod
    def _merge(old: dict, new: dict) -> dict:
        result = dict(old)
        for key, value in new.items():
            if isinstance(value, dict) and isinstance(result.get(key), dict):
                result[key] = CodexBackend._merge(result[key], value)
            else:
                result[key] = value
        return result

    @staticmethod
    def _authenticated(data: dict) -> bool:
        mode = data.get("authMode")
        account = data.get("account") if isinstance(data.get("account"), dict) else {}
        # account/read may return only {account: {type: "apiKey"}} before
        # account/updated has supplied authMode.
        return bool(
            mode
            or account.get("type")
            or account.get("email")
            or account.get("id")
            or data.get("email")
        )

    def _dispatch(self, message: dict) -> None:
        method = message.get("method", "")
        params = message.get("params") or {}

        if method == "account/updated":
            self.account = self._merge(self.account, params)
            self.account_changed.emit(self.account)
            self.auth_changed.emit(self._authenticated(self.account))
        elif method == "account/rateLimits/updated":
            value = params.get("rateLimits", params)
            if isinstance(value, dict):
                self.limits = self._merge(self.limits, value)
                self.limits_changed.emit(self.limits)
        elif method == "account/login/completed":
            login_id = params.get("loginId")
            if self.active_login_id and login_id and login_id != self.active_login_id:
                return
            success = bool(params.get("success"))
            message_text = str(params.get("error") or ("Вход выполнен" if success else "Вход не выполнен"))
            self.login_finished.emit(success, message_text)
            self.active_login_id = None
            if success:
                self.commands.put(("refresh", None))
        elif method:
            self._log(f"Уведомление сервера: {method}")

        # Отвечаем на server-initiated RPC, чтобы не оставлять запрос без ответа.
        if "id" in message and method:
            try:
                self._send({
                    "id": message["id"],
                    "error": {"code": -32601, "message": "Client-initiated method only"},
                })
            except Exception as exc:
                self._log(f"Не удалось ответить серверному запросу: {exc}")

    def _read_account(self) -> None:
        result = self._rpc("account/read", {"refreshToken": True})
        self.account = self._merge(self.account, result)
        self.account_changed.emit(self.account)
        self.auth_changed.emit(self._authenticated(self.account))

    def _read_optional(self, method: str, signal: Signal, attr: str) -> None:
        try:
            result = self._rpc(method, {})
            current = getattr(self, attr)
            updated = self._merge(current, result)
            setattr(self, attr, updated)
            signal.emit(updated)
        except Exception as exc:
            self._log(f"{method}: endpoint недоступен или данных нет: {exc}")

    def _refresh(self) -> None:
        if not self.connected:
            return
        self.status.emit("Обновление данных…")
        try:
            self._read_account()
        except Exception as exc:
            self._log(f"account/read: {exc}")
        self._read_optional("account/rateLimits/read", self.limits_changed, "limits")
        self._read_optional("account/usage/read", self.usage_changed, "usage")
        self._read_optional("account/workspaceMessages/read", self.workspace_changed, "workspace")
        self.status.emit("Обновление завершено")
        self._last_refresh = time.monotonic()

    def _login_chatgpt(self) -> None:
        result = self._rpc(
            "account/login/start",
            {"type": "chatgpt"},
            timeout=30,
        )
        self.active_login_id = result.get("loginId")
        url = result.get("authUrl") or result.get("authorizationUrl") or result.get("url")
        if url:
            self.login_url.emit(str(url))
            self.status.emit("Откройте страницу входа ChatGPT в браузере")
        else:
            self._log("Ответ account/login/start: " + json.dumps(result, ensure_ascii=False))
            self.error.emit("Сервер не вернул ссылку авторизации. Подробности есть в журнале.")

    def _login_api(self, api_key: str) -> None:
        if not api_key.strip():
            self.error.emit("Введите API Key.")
            return
        result = self._rpc(
            "account/login/start",
            {"type": "apiKey", "apiKey": api_key.strip()},
            timeout=45,
        )
        self.active_login_id = result.get("loginId")
        self._log("Запрос авторизации API Key отправлен. Секретный ключ не записывается в журнал.")
        try:
            self._read_account()
        except Exception as exc:
            self._log(f"Проверка результата API-входа: {exc}")
        if self._authenticated(self.account):
            self.login_finished.emit(True, "Codex подтвердил авторизацию API Key")
            self.commands.put(("refresh", None))
        elif not self.active_login_id:
            self.login_finished.emit(False, "Codex не подтвердил авторизацию API Key.")

    def _logout(self) -> None:
        self._rpc("account/logout", {}, timeout=20)
        self.account = {}
        self.limits = {}
        self.usage = {}
        self.workspace = {}
        self.account_changed.emit({})
        self.limits_changed.emit({})
        self.usage_changed.emit({})
        self.workspace_changed.emit({})
        self.auth_changed.emit(False)
        self.status.emit("Вы вышли из Codex")

    def _handle_command(self, command: str, payload: Any) -> None:
        try:
            if command == "refresh":
                self._refresh()
            elif command == "login_chatgpt":
                self._login_chatgpt()
            elif command == "login_api":
                self._login_api(str(payload or ""))
            elif command == "logout":
                self._logout()
        except Exception as exc:
            self._log(f"{command}: {exc}")
            self.error.emit(str(exc))

    def run(self) -> None:
        try:
            self._launch()
            self._refresh()
            self._last_refresh = time.monotonic()
            while self.alive:
                try:
                    command, payload = self.commands.get(timeout=0.5)
                    if command == "stop":
                        break
                    self._handle_command(command, payload)
                except queue.Empty:
                    pass

                if self.process and self.process.poll() is not None:
                    raise RuntimeError(self._diagnostic("Codex App Server неожиданно завершился"))
                if self.connected and time.monotonic() - self._last_refresh >= REFRESH_INTERVAL_SECONDS:
                    self._refresh()
        except Exception as exc:
            self._log(f"Критическая ошибка подключения: {exc}")
            self.status.emit("Нет подключения к Codex App Server")
            self.error.emit(str(exc))
        finally:
            self.connected = False
            self.connected_changed.emit(False)
            if self.process and self.process.poll() is None:
                try:
                    self.process.stdin.close() if self.process.stdin else None
                except Exception:
                    pass
                self.process.terminate()
                try:
                    self.process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait(timeout=2)
            self._log("Фоновый процесс Codex остановлен")
