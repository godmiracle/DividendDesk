import sys
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from engine import DEFAULT, dividends, features, percentile, price_stats, rank, reference, settings
from feeds import SH, collect, kline, report

NOW=datetime(2026,12,29,16,15,tzinfo=SH)
STOCK=dict(name='招商银行',code='600036',sector='银行')


def event(ex, period, cash, **extra):
    v=dict(SECURITY_CODE='600036',REPORT_DATE=period,EX_DIVIDEND_DATE=ex,
           PRETAX_BONUS_RMB=cash,ASSIGN_PROGRESS='实施分配',BONUS_IT_RATIO=None)
    v.update(extra)
    return v


# 公开样本按东方财富字段精简，未来的实施安排必须排除。
DIVS=[event('2027-01-05','2026-06-30',10.43,NOTICE_DATE='2026-12-29'),
      event('2026-07-10','2025-12-31',10.03),event('2026-01-16','2025-06-30',10.13),
      event('2025-07-11','2024-12-31',20),event('2024-07-11','2023-12-31',19.72)]
# 这里年报用测试值，以便精确断言平均数。
FINS=[dict(SECURITY_CODE='600036',REPORT_DATE=f'{y}-12-31',NOTICE_DATE=f'{y+1}-03-29',
           ROEJQ=roe,EPSJB=5,CURRENCY='CNY',ORG_TYPE='银行',TOTALOPERATEREVE=1000,
           PARENTNETPROFIT=500,KCFJCXSYJLR=480,NETCASH_OPERATE_PK=600,TOTAL_SHARE=100)
      for y,roe in [(2025,13),(2024,14),(2023,15)]]
# 稳定的合成季报，保持原三年财报测试口径，不让新增风险误判为经营数据缺失。
FINS += [dict(SECURITY_CODE='600036',REPORT_DATE=f'{y}-{period}',NOTICE_DATE=f'{y}-{notice}',
              CURRENCY='CNY',ORG_TYPE='银行',TOTALOPERATEREVE=1000*fraction,PARENTNETPROFIT=500*fraction,
              KCFJCXSYJLR=480*fraction,NETCASH_OPERATE_PK=600*fraction,TOTAL_SHARE=100)
         for y in (2025,2026) for period,notice,fraction in [('06-30','08-25',.5),('09-30','10-25',.75)]]


def points(count=320, end=NOW.date()):
    return [((end-timedelta(days=count-i-1)).isoformat(),44.75) for i in range(count)]


def row(s=STOCK,now=NOW):
    return features(s,price_stats(points(end=now.date())),DIVS,FINS)


class Factors(unittest.TestCase):
    def test_reference(self):
        ref=reference()
        self.assertEqual(len({x['code'] for x in ref}),37)
        self.assertEqual(round(sum(x['rate'] for x in ref[:8])/8,2),5.53)
        self.assertEqual(round(sum(x['score'] for x in ref)/37,1),51.3)
        self.assertEqual(sum(x['stability']<20 for x in ref[:8]),3)

    def test_trailing_and_annual(self):
        r=row()
        self.assertAlmostEqual(r['dps'],2.016)
        self.assertAlmostEqual(r['rate'],4.505027932960894)
        self.assertEqual(len(r['future']),1)
        self.assertAlmostEqual(r['future'][0]['cash'],1.043)
        self.assertAlmostEqual(r['payout'],40.32)
        self.assertAlmostEqual(r['roe'],14)
        self.assertEqual(r['flags'],[])
        self.assertEqual([round(a['dps'],3) for a in r['annual']],[1.972,2,2.016])

    def test_boundary_dedupe_and_notices(self):
        x=DIVS[1]
        rows=DIVS+[x,event('2025-12-29','2025-09-30',10),
            event('2026-12-28','2026-09-30',10,NOTICE_DATE='2027-01-01'),
            event('2026-02-10','2025-12-31',10,ASSIGN_PROGRESS='董事会预案')]
        self.assertAlmostEqual(dividends(rows,NOW.date())['dps'],2.016)
        self.assertAlmostEqual(dividends(DIVS,date(2027,1,5))['dps'],3.059)

    def test_split_and_special(self):
        ds=[event('2026-04-05','2025-12-31',10),event('2026-06-08','2026-03-31',10,BONUS_IT_RATIO=10),
            event('2026-09-01','2026-06-30',20,IMPL_PLAN_PROFILE='特别分红')]
        x=dividends(ds,NOW.date())
        self.assertEqual(x['dps'],1)
        self.assertEqual(x['gross'],3)
        self.assertIsNone(features(STOCK,price_stats(points()),ds,FINS)['payout'])

    def test_future_disclosure_and_missing_fields(self):
        market=price_stats(points())
        for key,value in [('NOTICE_DATE','2027-01-02'),('ROEJQ',None),('EPSJB','nan')]:
            with self.assertRaises(ValueError):
                features(STOCK,market,DIVS,[dict(FINS[0],**{key:value})]+FINS[1:])
        with self.assertRaises(ValueError):
            dividends([dict(DIVS[1],PRETAX_BONUS_RMB=-10)],NOW.date())

    def test_dividend_cut(self):
        r=features(STOCK,price_stats(points()),DIVS[2:],FINS)
        self.assertTrue(any('20%' in s for s in r['flags']))

    def test_window(self):
        arr=points(251)
        arr[-3:]=[(arr[-3][0],100),(arr[-2][0],70),(arr[-1][0],80)]
        r=price_stats(arr)
        self.assertAlmostEqual(r['dd'],-30)
        self.assertEqual((r['peak'],r['trough']),(arr[-3][0],arr[-2][0]))
        self.assertEqual(r['periods'],1)
        self.assertAlmostEqual(r['worst'],100*(80/44.75-1))
        for bad in [points(250),points(251)+points(1),points(251)+[('2026-12-30',0)]]:
            with self.assertRaises(ValueError):
                price_stats(bad)

    def test_real_last_60_volatility(self):
        values=[40.51,41.26,41.71,41.42,42.76,42.8,42.67,42.66,42.45,43.05,42.52,42.28,41.82,41.77,42.5,42.99,42.13,42.94,43.55,43.18,42.69,42.54,42.54,42.88,43.01,43.01,42.56,42.63,42.93,43.4,43.45,43.12,43.32,44,43.26,43.52,43.2,43.38,42.58,41.99,42.34,41.99,42.05,42.18,42.44,42.27,42.56,42.47,42.51,42.85,42.3,42.11,42.24,42.78,42.52,42.93,43.92,43.8,44.09,44.22,44.75]
        arr=points()
        arr[-61:]=[(a[0],p) for a,p in zip(arr[-61:],values)]
        self.assertAlmostEqual(price_stats(arr)['sigma'],16.90119769613994)

    def test_percentile_and_caps(self):
        self.assertEqual(percentile(2,[1,2,2,3]),62.5)
        base=row()
        lst=[dict(base,code=str(i),sector='银行' if i<6 else '煤炭',rate=i,sigma=10-i) for i in range(8)]
        lst[-1]['dd']=-20
        ranked=rank(lst,dict(DEFAULT,cap=1))
        self.assertEqual(ranked[0]['tier'],'review')
        self.assertEqual({x['code'] for x in ranked if x['tier']=='focus'},{'6','5'})
        self.assertAlmostEqual(ranked[0]['defense'],100)
        self.assertEqual(rank([base],DEFAULT)[0]['tier'],'review')
        self.assertEqual(rank([dict(STOCK,error='缺失')],DEFAULT)[0]['tier'],'missing')

    def test_config(self):
        for kv in [dict(weights=[35,30,20,14]),dict(top=0),dict(buffer=-1),dict(limit=True),dict(cap=100)]:
            self.assertRaises(ValueError,settings,dict(DEFAULT,**kv))
        self.assertEqual(settings(DEFAULT),DEFAULT)


class Providers(unittest.TestCase):
    @staticmethod
    def tx(kind='qfqday'):
        return dict(data=dict(sh600036={kind:[[d,'0',str(v),'0','0'] for d,v in points()],
                      'qt':{'sh600036':['1','招商银行','600036','44.75']}}))

    @patch('feeds.time.sleep')
    @patch('feeds.read_json')
    def test_end_to_end_parsing(self,read,sleep):
        read.side_effect=[self.tx(),{'result':{'data':DIVS}},{'result':{'data':FINS}}]
        r=collect(STOCK,NOW)
        self.assertAlmostEqual(r['dps'],2.016)
        self.assertEqual(r['periods'],70)
        self.assertIn('RPT_SHAREBONUS_DET',read.call_args_list[1][0][0])
        self.assertIn('600036.SH',read.call_args_list[-1][0][0])

    @patch('feeds.time.sleep')
    @patch('feeds.read_json')
    def test_unadjusted_rejected(self,read,sleep):
        read.side_effect=[self.tx('day'),{'result':{'data':DIVS}},{'result':{'data':FINS}}]
        with self.assertRaisesRegex(ValueError,'除权'):
            collect(STOCK,NOW)

    @patch('feeds.read_json')
    def test_live_or_stale_rejected(self,read):
        read.return_value=self.tx()
        with self.assertRaises(ValueError):
            kline('600036',NOW.replace(hour=11))
        with self.assertRaises(ValueError):
            kline('600036',NOW+timedelta(days=30))
        read.return_value={'result':{'data':FINS}}
        self.assertRaises(ValueError,report,'601919','fin')


if __name__=='__main__':
    unittest.main()
