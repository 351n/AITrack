"""Install, inspect and remove the hooks that feed the tracker. Every change is backed up and reversible.

Our entries are recognised by the text '-m aitrack' in their command, so uninstall only removes what
setup added and leaves the user's other hooks alone."""
from __future__ import annotations

import json
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

from . import brain, paths
from .i18n import tr

MARK = "-m aitrack"
TOOLS = ("codex", "claude", "opencode")
LEGACY_MARK = "token-tracker"  # the pre-package tracker.py hooks; they would double-count


def python_exe() -> str:
    return str(Path(sys.executable).resolve())


def command(sub: str, shell: str) -> str:
    exe = python_exe()
    if shell == "powershell":  # Codex runs hooks through PowerShell on Windows
        return f'& "{exe}" -X utf8 {MARK} {sub}'
    if sys.platform == "win32":  # Claude Code runs hooks through Git Bash, which wants forward slashes
        exe = exe.replace("\\", "/")
    return f'"{exe}" -X utf8 {MARK} {sub}'


def _backup(path: Path) -> Path | None:
    if not path.exists():
        return None
    target = path.with_name(f"{path.name}.aitrack-backup-{datetime.now():%Y%m%d-%H%M%S}")
    shutil.copy2(path, target)
    return target


def _load(path: Path) -> dict:
    if not path.exists():
        return {}
    text = path.read_text(encoding="utf-8-sig").strip()
    return json.loads(text) if text else {}


def _save(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def _ours(group: dict) -> bool:
    return any(MARK in (h.get("command") or "") for h in group.get("hooks", []))


def _strip(hooks: dict) -> int:
    removed = 0
    for event in list(hooks):
        kept = [g for g in hooks[event] if not _ours(g)]
        removed += len(hooks[event]) - len(kept)
        if kept:
            hooks[event] = kept
        else:
            del hooks[event]
    return removed


def _json_hooks(path: Path, wanted: list[tuple], dry_run: bool) -> str:
    """wanted: (event, matcher|None, command, timeout, message|None)."""
    data = _load(path)
    before = json.dumps(data, sort_keys=True)
    hooks = data.setdefault("hooks", {})
    _strip(hooks)
    for event, matcher, cmd, timeout, message in wanted:
        entry = {"type": "command", "command": cmd, "timeout": timeout}
        if message:
            entry["statusMessage"] = message
        group = {"hooks": [entry]}
        if matcher:
            group = {"matcher": matcher, **group}
        hooks.setdefault(event, []).append(group)
    if json.dumps(data, sort_keys=True) == before:
        return tr("unchanged: {path}", path=path)
    if not dry_run:
        backup = _backup(path)
        _save(path, data)
        return tr("saved {path}", path=path) + (tr(" (backup: {name})", name=backup.name) if backup else "")
    return tr("would save {path}", path=path)


def _json_remove(path: Path, dry_run: bool) -> str:
    if not path.exists():
        return tr("no file {path}", path=path)
    data = _load(path)
    removed = _strip(data.get("hooks", {}))
    if not removed:
        return tr("nothing to remove in {path}", path=path)
    if "hooks" in data and not data["hooks"]:
        del data["hooks"]
    if not dry_run:
        _backup(path)
        _save(path, data)
    return tr("removed {removed} entries from {path}", removed=removed, path=path)


# --- Codex ---------------------------------------------------------------------------------

def codex_file() -> Path:
    return paths.codex_home() / "hooks.json"


def codex_wanted(with_cards: bool) -> list[tuple]:
    cmd = command("hook", "powershell" if sys.platform == "win32" else "sh")
    rows = [("PostModelRequest", None, cmd, 20, "AITrack: usage"),
            ("Stop", None, cmd, 20, "AITrack: usage")]
    if with_cards:
        rows.append(("PostToolUse", "^mcp__brain__task_set_status$", cmd, 10, "AITrack: task allocation"))
    return rows


def codex_feature_enabled() -> bool | None:
    try:
        text = (paths.codex_home() / "config.toml").read_text(encoding="utf-8-sig")
    except OSError:
        return None
    return bool(re.search(r"^\s*codex_hooks\s*=\s*true\b", text, re.M))


def enable_codex_feature(dry_run: bool) -> str:
    """Turn on the hooks feature flag in Codex's config.toml with a minimal text edit (backed up)."""
    path = paths.codex_home() / "config.toml"
    text = path.read_text(encoding="utf-8-sig") if path.exists() else ""
    if codex_feature_enabled():
        return tr("Codex: hooks are already enabled")
    if re.search(r"^\s*codex_hooks\s*=", text, re.M):
        new = re.sub(r"^(\s*codex_hooks\s*=\s*)\w+", r"\1true", text, count=1, flags=re.M)
    elif re.search(r"^\[features\]\s*$", text, re.M):
        new = re.sub(r"^(\[features\]\s*)$", r"\1\ncodex_hooks = true", text, count=1, flags=re.M)
    else:
        new = text.rstrip("\n") + ("\n\n" if text.strip() else "") + "[features]\ncodex_hooks = true\n"
    if not dry_run:
        _backup(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(new, encoding="utf-8", newline="\n")
    return (tr("enabled codex_hooks in {path}", path=path) if not dry_run else tr("would enable codex_hooks in {path}", path=path))


# --- Claude Code ---------------------------------------------------------------------------

def claude_file() -> Path:
    return paths.claude_home() / "settings.json"


def claude_wanted() -> list[tuple]:
    cmd = command("claude-hook", "sh")
    return [(event, None, cmd, 15, None) for event in ("Stop", "SubagentStop", "SessionEnd")]


# --- OpenCode ------------------------------------------------------------------------------

def opencode_plugin() -> Path:
    return paths.opencode_config_dir() / "plugins" / "aitrack" / "index.ts"


def opencode_source() -> str:
    return f'''// Generated by `aitrack setup`. Remove with `aitrack uninstall`.
import {{ Plugin }} from "@opencode/plugin"
import {{ execFile }} from "node:child_process"

export default Plugin.define({{
  id: "aitrack",
  async setup(ctx) {{
    let timer: ReturnType<typeof setTimeout> | undefined
    const schedule = () => {{
      clearTimeout(timer)
      timer = setTimeout(() => {{
        execFile({json.dumps(python_exe())}, ["-X", "utf8", "-m", "aitrack", "opencode-sync"],
          {{ windowsHide: true, timeout: 30000 }}, (err) => {{
            if (err) console.warn("AITrack sync failed. It will retry on the next event.")
          }})
      }}, 1200)
    }}
    const prompt = await ctx.session.hook("prompt", async () => {{ schedule() }})
    let idle
    try {{
      idle = await ctx.session.hook("experimental.idle", async () => {{ schedule() }})
    }} catch {{ /* Older versions have no idle event; prompt sync is enough. */ }}
    return async () => {{
      clearTimeout(timer)
      await prompt.dispose()
      await idle?.dispose()
    }}
  }},
}})
'''


# --- public API ----------------------------------------------------------------------------

def detect() -> dict[str, bool]:
    return {"codex": paths.codex_home().is_dir(),
            "claude": paths.claude_home().is_dir(),
            "opencode": paths.opencode_config_dir().is_dir() or paths.opencode_db().is_file()}


def install(tool: str, dry_run: bool = False) -> list[str]:
    if tool == "codex":
        notes = [_json_hooks(codex_file(), codex_wanted(brain.vault_root() is not None), dry_run)]
        if codex_feature_enabled() is not True:
            notes.append(enable_codex_feature(dry_run))
        notes.append(tr("In Codex open Settings → Hooks and approve the new AITrack entries."))
        return notes
    if tool == "claude":
        return [_json_hooks(claude_file(), claude_wanted(), dry_run)]
    if tool == "opencode":
        path = opencode_plugin()
        text = opencode_source()
        if path.exists() and path.read_text(encoding="utf-8") == text:
            return [tr("unchanged: {path}", path=path)]
        if not dry_run:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")
        return [tr("saved {path}", path=path) if not dry_run else tr("would save {path}", path=path)]
    raise ValueError(tr("Unknown tool: {tool}", tool=tool))


def uninstall(tool: str, dry_run: bool = False) -> list[str]:
    if tool == "codex":
        return [_json_remove(codex_file(), dry_run)]
    if tool == "claude":
        return [_json_remove(claude_file(), dry_run)]
    if tool == "opencode":
        folder = opencode_plugin().parent
        if not folder.exists():
            return [tr("not present: {path}", path=folder)]
        if not dry_run:
            shutil.rmtree(folder)
        return [tr("removed {path}", path=folder)]
    raise ValueError(tr("Unknown tool: {tool}", tool=tool))


def status(tool: str) -> dict:
    """Return {'installed': bool, 'legacy': bool, 'file': Path} for doctor."""
    if tool == "opencode":
        return {"installed": opencode_plugin().is_file(), "legacy": False, "file": opencode_plugin()}
    path = codex_file() if tool == "codex" else claude_file()
    try:
        hooks = _load(path).get("hooks", {})
    except (OSError, ValueError):
        return {"installed": False, "legacy": False, "file": path, "broken": True}
    groups = [g for event in hooks.values() for g in event]
    legacy = any(LEGACY_MARK in (h.get("command") or "") and "tracker.py" in (h.get("command") or "")
                 for g in groups for h in g.get("hooks", []))
    return {"installed": any(_ours(g) for g in groups), "legacy": legacy, "file": path}
