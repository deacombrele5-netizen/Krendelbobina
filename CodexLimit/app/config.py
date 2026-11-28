from pathlib import Path
import os

APP_NAME = "Codex Limit"
APP_VERSION = "1.0.0"
ROOT_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "CodexLimit"
LOG_DIR = DATA_DIR / "logs"
LOG_FILE = LOG_DIR / "codex-limit.log"

CUSTOM_NPM_PREFIX = Path(r"E:\Program language\Codex\npm")
REFRESH_INTERVAL_SECONDS = 30
RPC_TIMEOUT_SECONDS = 25
