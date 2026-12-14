import os, sqlite3, tempfile, unittest, io, contextlib
from pathlib import Path
from aitrack import core as t, db as tdb, paths
from aitrack import rates as r
from decimal import Decimal
from unittest.mock import patch


class Check(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        env = patch.dict(os.environ, {"AITRACK_HOME": temp.name})
        env.start()
        self.addCleanup(env.stop)
        self.db = tdb.connect()
        self.addCleanup(self.db.close)

    def add(self, *args):
        p = r.argparse.ArgumentParser()
        r.parser(p.add_subparsers(dest='command'))
        with contextlib.redirect_stdout(io.StringIO()):
            r.run(self.db, p.parse_args(['prices','add','example','--rates','2','0.1','10','--source','test',*args]))

    def test_boundary(self):
        self.add('--from','2027-01-01T01:00:00+01:00')
        self.add('--from','2027-02-01T00:00:00Z','--rates','4','1','20')
        book = r.Book(self.db)
        self.assertIsNone(book.lookup('example','2026-12-31T23:59:59Z'))
        self.assertEqual('2',book.lookup('example','2027-01-01T00:00:00Z')[3])
        self.assertEqual('4',book.lookup('example','2027-02-01T00:00:00Z')[3])
        rows = [('example','ok',1000000,0,0,None,0,at,'high','request')
                for at in ('2027-01-31T23:59:59Z','2027-02-01T00:00:00Z')]
        self.assertEqual(t.sum_rows(rows,book)[0][0]['price'],Decimal('6'))

    def test_long(self):
        v=r.Book(self.db).lookup('gpt-6.3-astra','2099-01-01T00:00:00Z')
        self.assertEqual(r.quote(v,272000,1000,1,0)[0],Decimal('2.16844'))
        self.assertEqual(r.quote(v,272001,1000,1,0)[0],Decimal('4.336876'))
        self.assertIsNone(r.quote(v,10,1,1,2)[0])
        self.assertIsNone(r.quote(v,10,20,1,0)[0])

    def test_lock(self):
        t.handle_model_request(dict(session_id='s',turn_id='t',model='example',reasoning_effort='high',
                                    token_usage=dict(input_tokens=10,cached_input_tokens=2,output_tokens=4)))
        when=['--from','2020-01-01T00:00:00Z']
        with self.assertRaises(ValueError): self.add(*when)
        self.add(*when,'--fill-missing')
        with self.assertRaises(ValueError): self.add(*when)
        with self.assertRaises(ValueError): self.add('--from','2021-01-01T00:00:00Z','--fill-missing')
        rows=t.rows_for_turn(self.db,'s','t')
        self.assertEqual(rows[0][-2:],('high','request'))
        self.assertIn('[high]', t.render(rows,'test',r.Book(self.db)))
        self.assertIsNone(r.effort({'session_id':'unknown','model':'none'})[0])
        t.handle_stop(dict(session_id='s',turn_id='t'))
        self.assertTrue((paths.data_dir()/'last-report.txt').is_file())

    def test_invalid(self):
        for v in ['NaN','-1','Inf','invalid']:
            with self.assertRaises(ValueError): self.add('--rates',v,'1','1')
        with self.assertRaises(ValueError): self.add('--from','2026-01-01')
        with self.assertRaises(ValueError): self.add('--above','272000')

if __name__ == '__main__':
    unittest.main(verbosity=2)

