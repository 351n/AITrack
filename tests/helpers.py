import os
import tempfile
from pathlib import Path
from unittest.mock import patch

from aitrack import i18n


class Sandbox:
    """Redirects every location aitrack touches into a temp folder."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        env = {"AITRACK_HOME": str(self.root / "data"), "CODEX_HOME": str(self.root / "codex"),
               "CLAUDE_CONFIG_DIR": str(self.root / "claude"), "OPENCODE_CONFIG_DIR": str(self.root / "oc"),
               "OPENCODE_DB": str(self.root / "oc-data" / "opencode.db"), "XDG_DATA_HOME": str(self.root / "xdg")}
        patcher = patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("CODEX_TOKEN_TRACKER_HOME", None)
        os.environ.pop("AITRACK_NO_CARDS", None)
        os.environ["AITRACK_LANG"] = "en"  # restored by the env patcher
        i18n.reset()
        self.addCleanup(i18n.reset)
