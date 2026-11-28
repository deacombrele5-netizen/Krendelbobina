"""Главный запускаемый файл Codex Limit."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Пользовательская установка PySide6.
PYSIDE6_PATH = Path(r"E:\Program language\PySide6")
if PYSIDE6_PATH.is_dir() and str(PYSIDE6_PATH) not in sys.path:
    sys.path.insert(0, str(PYSIDE6_PATH))

from app.ui import run

if __name__ == "__main__":
    raise SystemExit(run())
