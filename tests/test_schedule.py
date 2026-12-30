from unittest import TestCase
from pathlib import Path
from datetime import timedelta
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from store import is_due
from test_engine import NOW

class Schedule(TestCase):
    def test_first_and_market_hours(self):
        self.assertTrue(is_due(NOW,'16:15',None,None,0))
        self.assertFalse(is_due(NOW.replace(hour=10),'16:15',None,None,0))
        self.assertTrue(is_due(NOW.replace(hour=8),'16:15',None,None,0))

    def test_same_day_and_retries(self):
        last='2026-12-29T16:15:00+08:00'
        self.assertFalse(is_due(NOW,'16:15',last,'2026-12-29',1))
        self.assertFalse(is_due(NOW+timedelta(minutes=29),'16:15',last,None,1))
        self.assertTrue(is_due(NOW+timedelta(minutes=30),'16:15',last,None,1))
        self.assertFalse(is_due(NOW+timedelta(hours=2),'16:15',last,None,3))
        self.assertTrue(is_due(NOW,'16:15','2026-12-29T16:02:00+08:00','2026-12-28',0))

    def test_weekend_catchup(self):
        sat=NOW-timedelta(days=3)
        self.assertFalse(is_due(sat,'16:15','2026-12-25T16:15:00+08:00','2026-12-25',0))
        self.assertTrue(is_due(sat,'16:15','2026-12-24T16:15:00+08:00','2026-12-24',0))
        self.assertFalse(is_due(sat+timedelta(days=1),'16:15','2026-12-26T16:15:00+08:00','2026-12-24',0))
