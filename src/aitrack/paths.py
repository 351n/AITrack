"""Every filesystem location the tracker uses, resolved on demand so tests and demo mode can redirect them."""
import os
import sys
from pathlib import Path


def data_dir() -> Path:
    """Where the database, config and generated reports live. Kept apart from the code."""
    for var in ("AITRACK_HOME", "CODEX_TOKEN_TRACKER_HOME"):  # the second is the pre-package name
        if os.environ.get(var):
            return Path(os.environ[var]).expanduser()
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "aitrack"


def config_file() -> Path:
    return data_dir() / "config.toml"


def codex_home() -> Path:
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser()


def claude_home() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude").expanduser()


def opencode_config_dir() -> Path:
    return Path(os.environ.get("OPENCODE_CONFIG_DIR") or Path.home() / ".config" / "opencode").expanduser()


def opencode_db() -> Path:
    if os.environ.get("OPENCODE_DB"):
        return Path(os.environ["OPENCODE_DB"]).expanduser()
    share = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return share / "opencode" / "opencode.db"
