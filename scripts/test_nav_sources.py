import datetime as dt
import math
import unittest
from nav_sources import parse_official, combine, aligned_points, guard_existing, today
from unittest.mock import patch

class TestDualSource(unittest.TestCase):
    def setUp(self):
        self.day = today()
        self.prev = self.day - dt.timedelta(days=1)
        self.a = {"schemeCode":"127042","isinGrowth":"INF247L01445","schemeName":"Example Direct Growth","nav":123.0,"date":self.day.strftime("%d-%m-%Y")}
        self.m = dict(self.a, nav=124.0, date=self.prev.strftime("%d-%m-%Y"))

    def test_formats(self):
        day = self.day.strftime("%d-%b-%Y")
        h = "Open Ended Schemes(Equity Scheme - Mid Cap Fund)\nExample Mutual Fund\n"
        for line in (f"127042;INF247L01445;-;Example Direct Growth;123;{day}",
                     f"127042;INF247L01445;-;Example;Direct;Growth;123;{day}"):
            r = parse_official(h+line)[0]
            self.assertEqual(r["nav"],123)
            self.assertIn("Growth",r["schemeName"])
            self.assertEqual(r["schemeCategory"],"Equity Scheme - Mid Cap Fund")

    def test_newer_official_and_tie(self):
        self.assertEqual(combine([self.a],[self.m])[0]["nav"],123)
        self.assertEqual(combine([self.a],[dict(self.m,date=self.a["date"])])[0]["nav"],123)

    def test_newer_mirror_and_fallback(self):
        self.assertEqual(combine([self.m],[self.a])[0]["nav"],123)
        self.assertEqual(combine([], [self.m])[0]["nav"],124)
        self.assertEqual(combine([self.a], [])[0]["nav"],123)

    def test_invalid_future_and_isin(self):
        for bad in (dict(self.a,nav=math.nan),dict(self.a,date=(self.day+dt.timedelta(days=1)).isoformat()),dict(self.a,isinGrowth="INF000000000")):
            self.assertEqual(combine([bad],[self.m])[0]["nav"],124)

    def test_return_alignment(self):
        p=aligned_points([(self.prev,124),(self.day,999),(self.day+dt.timedelta(days=1),1000)],self.day,123)
        self.assertEqual(p,[(self.prev,124),(self.day,123)])

    def test_no_downgrade(self):
        old={"sourceAsOf":self.day.isoformat(),"funds":[dict(self.a,navDate=self.day.isoformat())]}
        new={"sourceAsOf":self.day.isoformat(),"funds":[dict(self.m,navDate=self.prev.isoformat())]}
        with self.assertRaises(RuntimeError):guard_existing(old,new)
        guard_existing(old,old)

if __name__=="__main__":
    unittest.main()
