"""`aitrack demo`: a synthetic database so a new user can see the dashboard before any hook has fired."""
from __future__ import annotations

import json
import random
import uuid
from contextlib import closing
from datetime import datetime, timedelta, timezone

from . import allocations as alloc, dashboard, db, paths, work
from .i18n import tr

MODELS = {"codex": ["gpt-6.2-sol", "gpt-6.3-astra"], "claude": ["claude-sonnet-5-5", "claude-opus-5-5"],
          "opencode": ["glm-5.4", "kimi-k3.1-pro"]}


def _projects():
    return [tr("App"), tr("Website"), tr("Tooling")]


def _work():
    code, tests, docs, diag, plan, design = tr("code"), tr("tests"), tr("docs"), tr("diagnostics"), tr("planning"), tr("design")
    return [{code: 70, tests: 30}, {docs: 100}, {code: 50, diag: 50}, {plan: 100}, {design: 60, code: 40}]


def build(days: int = 45, seed: int = 7) -> str:
    """Fill <data dir>/demo with fake usage and return the path of its dashboard."""
    rnd = random.Random(seed)
    projects, mixes = _projects(), _work()
    root = paths.data_dir() / "demo"
    root.mkdir(parents=True, exist_ok=True)
    (root / "usage.sqlite3").unlink(missing_ok=True)
    import os
    previous = os.environ.get("AITRACK_HOME")
    os.environ["AITRACK_HOME"] = str(root)
    os.environ["AITRACK_NO_CARDS"] = "1"
    try:
        with closing(db.connect()) as conn, conn:
            work.setup(conn)
            now = datetime.now(timezone.utc)
            for tool, models in MODELS.items():
                for _ in range(rnd.randint(14, 22)):
                    sid = {"codex": "", "claude": "claude:", "opencode": "opencode:"}[tool] + str(uuid.uuid4())
                    project = rnd.choice(projects)
                    mix = rnd.choice(mixes)
                    start = now - timedelta(days=rnd.uniform(0, days), hours=rnd.uniform(0, 8))
                    for turn in range(rnd.randint(2, 6)):
                        tid = str(uuid.uuid4())
                        for call in range(rnd.randint(2, 7)):
                            fresh, read, write, out = (rnd.randint(2000, 40000), rnd.randint(20000, 400000),
                                                       rnd.randint(0, 20000) if tool == "claude" else 0, rnd.randint(300, 6000))
                            at = (start + timedelta(minutes=turn * 7 + call)).isoformat()
                            conn.execute("""INSERT INTO requests(at,session_id,turn_id,model,status,input_tokens,
                                cached_input_tokens,cache_write_input_tokens,output_tokens,cwd,effort,effort_source,cache_1h)
                                VALUES(?,?,?,?,'completed',?,?,?,?,?,?,?,?)""",
                                (at, sid, tid, rnd.choice(models), fresh + read + write, read, write, out,
                                 f"/demo/{project}", rnd.choice(["low", "medium", "high"]), "demo", write // 2 if write else None))
                        if rnd.random() < 0.8:  # leave some turns unclassified so the queue has work to do
                            conn.execute("INSERT OR REPLACE INTO tracked_projects VALUES(?,?,?,?)", (sid, tid, alloc.DEFAULT, project))
                            conn.execute("INSERT OR REPLACE INTO work_tags VALUES(?,?,?)",
                                         (work.scope(sid, tid), None, json.dumps(mix)))
            dashboard.build(conn, sync=False)
    finally:
        os.environ.pop("AITRACK_NO_CARDS", None)
        if previous is None:
            os.environ.pop("AITRACK_HOME", None)
        else:
            os.environ["AITRACK_HOME"] = previous
    return str(root / "dashboard.html")
