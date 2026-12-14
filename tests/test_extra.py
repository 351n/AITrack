from unittest import TestCase
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
import os
import sqlite3
from unittest.mock import patch
from aitrack import opencode as oc
from aitrack import i18n, rates as rates

class Extra(TestCase):
    def _lang(self, code):
        patcher = patch.dict(os.environ, {"AITRACK_LANG": code})
        patcher.start(); self.addCleanup(patcher.stop)
        i18n.reset(); self.addCleanup(i18n.reset)

    def test_money(self):
        self._lang("en")
        self.assertEqual(rates.money("5.8135"),"5.81 USD")
        self.assertEqual(rates.money("5813.50"),"5,813.50 USD")
        self.assertEqual(rates.money("0.001"),"<0.01 USD")

    def test_money_polish(self):
        self._lang("pl")
        self.assertEqual(rates.money("5.8135"),"5,81 USD")
        self.assertEqual(rates.money("5813.50"),"5 813,50 USD")
        self.assertEqual(rates.money("0.001"),"<0,01 USD")

    def test_haiku(self):
        v=("haiku","","",".1",".01",".5",100000,".5",".05","2.5",".125",".20",".625","1")
        self.assertEqual(rates.quote(v,100000,0,1,100000,100000)[0],Decimal(".0200005"))
        self.assertEqual(rates.quote(v,100001,0,1,100001,100000)[0],Decimal(".100003125"))

    def test_sync(self):
        with TemporaryDirectory() as d:
            path=Path(d)/"oc.db"
            s=sqlite3.connect(path)
            s.executescript("""create table session_v2(id,directory,fork_session_id);
            insert into session_v2 values('s','cwd',null);
            create table session_message(id,session_id,type,time_created,data,seq);
            insert into session_message values('u','s','user',1,'{}',1);
            insert into session_message values('m','s','assistant',2,'{"time":{"completed":3},"model":{"id":"demo"},"tokens":{"input":10,"output":2,"reasoning":7,"cache":{"write":5,"read":100}}}',2);""")
            s.close()
            db=sqlite3.connect(":memory:")
            db.execute("CREATE TABLE requests(at,session_id,turn_id,model,status,input_tokens,cached_input_tokens,cache_write_input_tokens,output_tokens,reasoning_output_tokens,cwd,effort,effort_source)")
            self.assertEqual(oc.sync(db,path),(1,0))
            self.assertEqual(oc.sync(db,path),(0,0))
            self.assertEqual(db.execute("SELECT session_id,turn_id,input_tokens,output_tokens FROM requests").fetchone(),('opencode:s','u',115,9))
            db.close()
