"""Optional task-card source. Cards are markdown files named '<title> - task-<uuid>.md'.

Without a configured folder every function returns empty results and the tracker works on
projects and categories alone. Only file names and front matter are read, never card bodies.
"""
import os
from pathlib import Path
from . import config, paths


def vault_root():
    if os.environ.get("AITRACK_NO_CARDS"):  # demo mode must never read the user's real cards
        return None
    value = config.load()["tasks"].get("vault", "")
    if value:
        return Path(value).expanduser()
    # Pre-package setups published the vault path in a small file next to each tool's config.
    for base in (paths.codex_home(), paths.claude_home()):
        try:
            return Path((base / "obsidian-brain-path").read_text(encoding="utf-8-sig").strip())
        except OSError:
            continue
    return None


def card_folder():
    root = vault_root()
    if root is None:
        return None, None
    folder = root / Path(config.load()["tasks"].get("folder") or "Brain/Tasks")
    return (root, folder) if folder.is_dir() else (None, None)
