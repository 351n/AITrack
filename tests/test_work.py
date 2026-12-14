from unittest import TestCase
from unittest.mock import patch
from tempfile import TemporaryDirectory
import json,os,argparse
from pathlib import Path
from aitrack import core as tracker, db as tdb, claude as cl, work as w, allocations as a


class Tracking(TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        env=patch.dict(os.environ,AITRACK_HOME=tmp.name)
        env.start()
        self.addCleanup(env.stop)
        self.db=tdb.connect()
        self.addCleanup(self.db.close)
        w.setup(self.db)
        self.db.commit()
        self.file=self.root/".claude/projects/demo/main.jsonl"
        self.file.parent.mkdir(parents=True)
        self.task="task-11111111-1111-1111-1111-111111111111"
        self.sid="claude:abc"
        self.user=dict(type="user",uuid="u",message={"content":"private-example"})
        self.msg=dict(type="assistant",effort="medium",message=dict(id="id1",model="model",
            usage=dict(input_tokens=7,cache_read_input_tokens=20,cache_creation_input_tokens=3,output_tokens=11),
            content=[dict(type="tool_use",id="call",name="mcp__brain__task_set_status",
                          input=dict(id=self.task,status="doing"))]))
        self.result=dict(type="user",uuid="result",message=dict(content=[
            dict(type="tool_result",tool_use_id="call",content=self.task)]))
        self.parser=argparse.ArgumentParser()
        w.parser(self.parser.add_subparsers(dest="command"))

    def send(self,*events):
        with self.file.open("a",encoding="utf8") as f:
            for e in events:
                print(json.dumps(dict(sessionId="abc",timestamp="2026-12-13T12:00:00Z",**e)),file=f)
        with patch.object(Path,"home",return_value=self.root):
            cl.sync(self.db,{"transcript_path":str(self.file)})

    def test_stream_and_result(self):
        self.send(self.user,self.msg)
        self.msg["message"]["usage"]["output_tokens"]=14
        self.send(self.result,self.msg)
        cl.ingest(self.db,self.file,True)
        self.assertEqual(self.db.execute("SELECT input_tokens,cached_input_tokens,cache_write_input_tokens,output_tokens,effort FROM requests").fetchall(),[(30,20,3,14,"medium")])
        self.assertEqual(a.get(self.db,self.sid,"u"),[(self.task,1,"brain")])
        self.assertNotIn("private-example","".join(self.db.iterdump()))

    def test_failure_and_manual(self):
        self.result["message"]["content"][0]["is_error"]=True
        self.send(self.user,self.msg,self.result)
        self.assertEqual(a.get(self.db,self.sid,"u")[0][2],"default")
        a.assign(self.db,self.sid,"u",[("category:2d",1)])
        self.result["message"]["content"][0]["is_error"]=False
        self.send(self.msg,self.result)
        self.assertEqual(a.get(self.db,self.sid,"u")[0][0],"category:2d")

    @patch.object(w,"parents",return_value={})
    @patch.object(a,"task_names",return_value={})
    def test_mix(self,*_):
        self.send(self.user,self.msg,self.result)
        a.assign(self.db,self.sid,"u",[(self.task,1),("category:2d",1)])
        w.run(self.db,self.parser.parse_args(["tag","--task",self.task,"--work","kod=70","--work","3d=30"]))
        w.run(self.db,self.parser.parse_args(["tag","--session",self.sid,"--milestone","Alpha"]))
        rows=w.breakdown(self.db,self.parser.parse_args("breakdown --milestone Alpha --from 2026-12-13 --to 2026-12-13".split()))
        self.assertEqual({r["work"] for r in rows},{"2d","kod","3d"})
        self.assertEqual([sum(r[k] for r in rows) for k in ("fresh","cache_read","cache_write","output","total")],[7,20,3,11,41])
        for arg in ("--to 2026-12-12","--milestone Beta"):
            self.assertFalse(w.breakdown(self.db,self.parser.parse_args(("breakdown "+arg).split())))

