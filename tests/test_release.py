import os
from unittest import TestCase
from unittest.mock import patch
from decimal import Decimal
from aitrack import i18n, work as w
from aitrack import rates as rates

class RatesAndReleases(TestCase):
    def setUp(self):
        patcher=patch.dict(os.environ,{'AITRACK_LANG':'en'});patcher.start();self.addCleanup(patcher.stop)
        i18n.reset();self.addCleanup(i18n.reset)
    def test_write_tiers(self):
        version=('opus','','','4','.2','20',None,None,None,None,'5','8')
        self.assertEqual(rates.quote(version,100,60,10,30,20),(Decimal('0.000462'),None))
        self.assertIsNone(rates.quote(version,100,60,10,30)[0])
        self.assertIsNone(rates.quote(version,100,60,10,30,31)[0])
    def test_separate_beta(self):
        phases={'releases':{'Gra':[['0001-01-01','Gra Alpha'],['2027-01-10','Gra Beta']]}}
        with patch.object(w.config,'load',return_value=phases):
            self.assertEqual(w.release(['Silnik','Gra'],'2027-01-09'),'Gra Alpha')
            self.assertEqual(w.release(['Gra'],'2027-01-10'),'Gra Beta')
            self.assertEqual(w.release(['Silnik'],'2027-01-10'),'no-milestone')

