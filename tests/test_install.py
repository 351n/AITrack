import json
from unittest import TestCase

from aitrack import install
from helpers import Sandbox


class Hooks(Sandbox, TestCase):
    def test_claude_merge_idempotent_and_reversible(self):
        settings = self.root / "claude" / "settings.json"
        settings.parent.mkdir()
        mine = {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "echo mine"}]}]}, "model": "x"}
        settings.write_text(json.dumps(mine), encoding="utf-8")
        install.install("claude")
        first = settings.read_text(encoding="utf-8")
        data = json.loads(first)
        self.assertEqual(data["model"], "x")
        self.assertEqual(len(data["hooks"]["Stop"]), 2)
        self.assertEqual(set(data["hooks"]), {"Stop", "SubagentStop", "SessionEnd"})
        self.assertTrue(list(settings.parent.glob("settings.json.aitrack-backup-*")))
        install.install("claude")  # twice must not duplicate
        self.assertEqual(settings.read_text(encoding="utf-8"), first)
        install.uninstall("claude")
        self.assertEqual(json.loads(settings.read_text(encoding="utf-8")), mine)

    def test_dry_run_writes_nothing(self):
        (self.root / "claude").mkdir()
        install.install("claude", dry_run=True)
        self.assertFalse((self.root / "claude" / "settings.json").exists())

    def test_codex_cards_only_with_vault(self):
        (self.root / "codex").mkdir()
        install.install("codex")
        hooks = json.loads((self.root / "codex" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
        self.assertEqual(set(hooks), {"PostModelRequest", "Stop"})
        (self.root / "data").mkdir()
        (self.root / "data" / "config.toml").write_text(f'[tasks]\nvault = {json.dumps(str(self.root))}\n', encoding="utf-8")
        install.install("codex")
        hooks = json.loads((self.root / "codex" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
        self.assertIn("PostToolUse", hooks)
        self.assertTrue(install.status("codex")["installed"])

    def test_legacy_hooks_are_flagged_not_removed(self):
        path = self.root / "claude" / "settings.json"
        path.parent.mkdir()
        legacy = {"hooks": {"Stop": [{"hooks": [{"command": '"python" "C:/x/token-tracker/tracker.py" claude-hook'}]}]}}
        path.write_text(json.dumps(legacy), encoding="utf-8")
        self.assertTrue(install.status("claude")["legacy"])
        install.uninstall("claude")
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), legacy)

    def test_opencode_plugin_roundtrip(self):
        install.install("opencode")
        plugin = install.opencode_plugin()
        self.assertIn("-m", plugin.read_text(encoding="utf-8"))
        self.assertTrue(install.status("opencode")["installed"])
        install.uninstall("opencode")
        self.assertFalse(plugin.exists())

    def test_codex_feature_flag_edit(self):
        cfg = self.root / "codex" / "config.toml"
        cfg.parent.mkdir()
        cfg.write_text('model = "x"\n\n[features]\nother = true\n', encoding="utf-8")
        install.install("codex")
        text = cfg.read_text(encoding="utf-8")
        self.assertIn("[features]\ncodex_hooks = true", text)
        self.assertIn('model = "x"', text)
        self.assertIs(install.codex_feature_enabled(), True)
        install.install("codex")
        self.assertEqual(cfg.read_text(encoding="utf-8"), text)
