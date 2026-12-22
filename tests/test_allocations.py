import sqlite3,unittest
from fractions import Fraction
from aitrack import allocations as a

A="task-00000000-0000-0000-0000-000000000001"
B="task-00000000-0000-0000-0000-000000000002"


class Allocation(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript("""
        CREATE TABLE requests(session_id,turn_id,model,at,input_tokens,cached_input_tokens,output_tokens,cache_write_input_tokens);
        INSERT INTO requests VALUES ('s','t','x','2026-01-02T00:00:00Z',101,43,9,0);
        INSERT INTO requests VALUES ('s','u','x','2026-01-02T00:00:00Z',12,2,3,0);
        INSERT INTO requests VALUES ('other','t','x','2026-01-02T00:00:00Z',12,2,3,0);
        CREATE TABLE price_versions(model,since,source,i,c,o,threshold,li,lc,lo);
        INSERT INTO price_versions VALUES ('x','2026-01-01T00:00:00.000000+00:00','test','1','1','1',100,'2','2','2');
        """)
        a.setup(self.db)

    def event(self,uid,status="doing",error=False):
        a.auto(self.db,dict(session_id='s',turn_id='t',tool_name='mcp__brain__task_set_status',
                           tool_input={'id':uid,'status':status},tool_response={'id':uid,'isError':error}))

    def test_equal_split(self):
        self.event(A)
        self.event(A,'done')
        self.event(B)
        r=a.totals(self.db,'s')
        self.assertEqual(len(r),3)
        self.assertEqual(r[A][3],Fraction(110,1000000))
        self.assertEqual(r[B][3],r[A][3])
        self.assertEqual([sum(x[i] for x in r.values()) for i in range(3)],[113,45,12])
        self.assertEqual(list(a.totals(self.db,'other')),[a.DEFAULT])

    def test_manual_wins(self):
        self.event(A)
        a.assign(self.db,'s','t',[(A,7),('category:qa',3)])
        self.event(B)
        r=a.totals(self.db,'s')
        self.assertNotIn(B,r)
        self.assertEqual(r[A][3],Fraction(154,1000000))
        self.assertEqual(r['category:qa'][3],Fraction(66,1000000))

    def test_ignored(self):
        self.event(A,'todo')
        self.event(A,error=True)
        self.assertEqual(list(a.totals(self.db,'s')),[a.DEFAULT])

    def test_errors(self):
        for entries in [[(A,0)],[(A,1),(A,2)],[("invalid",2)],[]]:
            with self.assertRaises(ValueError):
                a.assign(self.db,'s','t',entries)
        with self.assertRaises(ValueError):
            a.assign(self.db,'missing','t',[(A,1)])


    def test_card_for_all_turns_without_one(self):
        self.db.execute("CREATE TABLE work_tags(scope TEXT PRIMARY KEY,milestone TEXT,work TEXT)")
        self.event(A)  # turn t has a card already
        a.assign(self.db,'s','u',[('category:qa',2),('category:docs',1)])
        self.assertEqual(a.assign_card(self.db,'s',B),1)
        self.assertEqual(a.get(self.db,'s','t'),[(A,1,'brain')])
        self.assertEqual(a.get(self.db,'s','u'),[(B,1,'manual')])
        self.assertEqual(self.db.execute("SELECT * FROM work_tags").fetchall(),[('["s", "u"]',None,'{"docs": 1, "qa": 2}')])
        self.assertEqual(a.get(self.db,'other','t'),[(a.DEFAULT,1,'default')])
        with self.assertRaises(ValueError):
            a.assign_card(self.db,'s',B)  # nothing left
        with self.assertRaises(ValueError):
            a.unassign_card(self.db,'s',A)  # automatic, not by hand
        self.assertEqual(a.unassign_card(self.db,'s',B),1)
        self.assertEqual(a.get(self.db,'s','t'),[(A,1,'brain')])

    def test_card_for_chosen_turns(self):
        self.assertEqual(a.assign_card(self.db,'s',A,['u']),1)
        self.assertEqual(a.get(self.db,'s','t'),[(a.DEFAULT,1,'default')])
        for turns,uid in ((['nope'],A),(['t'],'task-x')):
            with self.assertRaises(ValueError):
                a.assign_card(self.db,'s',uid,turns)


if __name__ == '__main__':
    unittest.main(verbosity=2)
