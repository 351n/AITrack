from aitrack import rates as rates
import sqlite3
from decimal import Decimal
from unittest import TestCase
class Provider(TestCase):
    def test_scoped(self):
        db=sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.executescript("""
        create table price_versions(model,since,source,fresh,cached,output,threshold,a,b,c);
        create table write_rates(model,since,short,hour);
        create table opencode_ids(rid,provider);
        insert into opencode_ids values (42,'opencode-go');
        insert into price_versions values ('gpt-6-luna','2026-01-01','','.1','.01','.5',null,null,null,null);
        insert into price_versions values ('opencode-go/gpt-6-luna','2026-12-13','','.1','.01','.5',272000,'.2','.02','.75');
        insert into write_rates values ('opencode-go/gpt-6-luna','2026-12-13','.125','.125');""")
        book=rates.Book(db)
        get=lambda rid: book.lookup("gpt-6-luna","2026-12-13T16:00:00Z",rid)
        self.assertEqual(rates.quote(get(42),14124711,13873895,111271,242342)[1],"no long cache write price")
        self.assertEqual(rates.quote(get(42),100,70,2,20),(Decimal('0.0000052'),None))
        self.assertIsNone(rates.quote(get(43),100,70,2,20)[0])
        self.assertEqual(get(43)[0],"gpt-6-luna")

