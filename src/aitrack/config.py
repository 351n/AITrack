"""User configuration in <data dir>/config.toml. Everything personal lives here, not in the code."""
import json
import os
import tomllib
from . import paths

DEFAULT_KEYWORDS_PL = {
    "testy": r"test|qa\b|weryfik|recenz|review|walidac|sprawdz|odbi[oó]r",
    "animacje": r"anim",
    "dokumentacja": r"dokument|readme|devlog|\bdocs?\b|opis|notat|instrukc|lokaliz",
    "diagnostyka": r"diagno|debug|napraw|\bfix|\bbug|błęd|bled",
    "planowanie": r"plan|roadmap|harmonogram|backlog",
    "projektowanie": r"makiet|mockup|design|koncep",
    "3d": r"\b3d\b|model|mesh|tekstur|mebl|asset|prefab|materia",
    "2d": r"\bui\b|\bhud\b|ikon|sprite|\b2d\b|grafik",
    "narzedzia": r"tracker|token|narzęd|narzedz|skrypt|\bcli\b|\btool|hook",
}
DEFAULT_KEYWORDS_EN = {
    "tests": r"test|qa\b|verif|review|validat|check|accept",
    "animation": r"anim",
    "docs": r"\bdocs?\b|document|readme|devlog|notes?\b|instruction|locali[sz]",
    "diagnostics": r"diagnos|debug|\bfix|\bbug|error|crash|broken",
    "planning": r"plan|roadmap|schedule|backlog",
    "design": r"mockup|design|concept|wireframe",
    "3d": r"\b3d\b|model|mesh|texture|furniture|asset|prefab|material",
    "2d": r"\bui\b|\bhud\b|icon|sprite|\b2d\b|graphic",
    "tools": r"tracker|token|tooling|script|\bcli\b|\btool|hook",
}
DEFAULT_KEYWORDS = DEFAULT_KEYWORDS_PL  # kept for callers that import the old name
DEFAULTS = {
    "language": "en",
    "sources": {"codex": True, "claude": True, "opencode": True},
    "tasks": {"vault": "", "folder": "Brain/Tasks"},
    "auto_append": False,
    "releases": {},
    "keywords": DEFAULT_KEYWORDS_EN,
}

TEMPLATE = '''# AITrack configuration. Edit freely; run `aitrack doctor` to check it.

# Interface language: "en", "pl" or "auto" (follow the system language).
language = "en"

# Show the per-task Codex report after each task (costs a few extra tokens).
auto_append = false

# Which tools to import usage from.
[sources]
codex = true
claude = true
opencode = true

# Optional: a folder of markdown task cards (for example an Obsidian vault).
# Without it, usage is still grouped by project and category.
[tasks]
vault = ""                 # e.g. "C:/Users/you/Notes"
folder = "Brain/Tasks"     # cards live in <vault>/<folder>/<title> - task-<uuid>.md

# Named release phases per project: [["from date", "name"], ...]. Optional.
# [releases]
# MyGame = [["2026-01-01", "MyGame Alpha"], ["2026-06-01", "MyGame Beta"]]

# Keywords that suggest a work category in the editor queue (regular expressions).
# Without this table the built-in defaults for your language are used.
# [keywords]
# code = "code|refactor|implement"
'''


def load() -> dict:
    cfg = json.loads(json.dumps(DEFAULTS))
    path = paths.config_file()
    user_keys = set()
    if path.is_file():
        with path.open("rb") as src:
            user = tomllib.load(src)
        user_keys = set(user)
        for key, value in user.items():
            if isinstance(value, dict) and isinstance(cfg.get(key), dict):
                cfg[key] = {**cfg[key], **value} if key == "sources" or key == "tasks" else value
            else:
                cfg[key] = value
    if "keywords" not in user_keys:  # defaults follow the language unless the user wrote their own
        code = os.environ.get("AITRACK_LANG") or cfg.get("language")
        if code == "auto":
            from .i18n import _detect
            code = _detect()
        cfg["keywords"] = DEFAULT_KEYWORDS_PL if code == "pl" else DEFAULT_KEYWORDS_EN
    return cfg


def source_enabled(name: str) -> bool:
    return bool(load()["sources"].get(name, True))


def write_default() -> bool:
    path = paths.config_file()
    if path.exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(TEMPLATE, encoding="utf-8")
    return True
