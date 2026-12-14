from unittest import TestCase
from unittest.mock import patch
from datetime import datetime,timezone
import argparse,sqlite3
from aitrack import work as w
from aitrack import allocations as alloc


class Allocation(TestCase):
    def setUp(self):
        self.db=sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.execute("""CREATE TABLE requests(id INTEGER PRIMARY KEY,session_id,turn_id,at,
            model,effort,input_tokens,cached_input_tokens,cache_write_input_tokens,output_tokens)""")
        self.db.execute("CREATE TABLE price_versions(model,since)")
        alloc.setup(self.db)
        w.setup(self.db)
        self.sid="abc"
        self.a="task-aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
        self.b=self.a.replace("aaaa","bbbb")
        self.db.execute("INSERT INTO requests VALUES(1,?,?,?,'m','medium',12,4,0,9)",
                        (self.sid,"t",datetime.now(timezone.utc).isoformat()))
        self.p=argparse.ArgumentParser()
        w.parser(self.p.add_subparsers(dest='command'))

    def mark(self,options):
        w.run(self.db,self.p.parse_args(("track --session abc "+options).split()))

    def rows(self):
        def parents(projects):
            projects[self.a]=["Gra","Silnik"]
            return {self.a:self.b}
        phases={"releases":{"Gra":[["0001-01-01","Gra Alpha"]]}}
        with patch.object(w,"parents",side_effect=parents),patch.object(alloc,"task_names",return_value={}),patch.object(w.config,"load",return_value=phases):
            return w.breakdown(self.db,self.p.parse_args(["breakdown"]),True)

    def test_two_tasks(self):
        self.mark("--task "+self.a+" --work 3d")
        self.mark("--task "+self.b+" --work kod --milestone Beta")
        self.mark("--task "+self.a+" --work 3d")
        rows=self.rows()
        self.assertEqual(len(rows),2)
        self.assertEqual(sum(r["total"] for r in rows),21)
        x,y=sorted(rows,key=lambda r:r["work"])
        self.assertEqual((x["milestone"],y["milestone"]),("Gra Alpha","Beta"))
        self.assertEqual(x["epic"],self.b)
        self.assertEqual(x["project"],("Gra","Silnik"))

    def test_no_card(self):
        self.mark("--work animacje --project Silnik --milestone Alpha")
        r,=self.rows()
        self.assertEqual((r["project"],r["work"],r["milestone"]),(("Silnik",),"animacje","Alpha"))

    def test_manual(self):
        alloc.assign(self.db,"abc","t",[(self.a,1)])
        with self.assertRaises(ValueError):
            self.mark("--task "+self.b+" --work 2d")

    @patch("aitrack.claude.sync")
    def test_claude(self,sync):
        self.db.execute("UPDATE requests SET session_id='claude:abc'")
        w.run(self.db,self.p.parse_args("track --session claude:abc --work kod".split()))
        sync.assert_called_once()
        r,=self.rows()
        self.assertEqual((r["work"],r["provider"]),("kod","Claude Code"))


