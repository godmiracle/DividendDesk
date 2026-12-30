"""可重复的双源行情回归，合成数据不作为真实行情。"""
from datetime import timedelta
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from urllib.parse import urlparse,parse_qs

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from feeds import kline,eastmoney_kline,collect,EM_KLINE
from test_engine import NOW,points,STOCK,DIVS,FINS
import test_engine

def doc(rows,code='600036',market=1):
    return dict(rc=0,data=dict(code=code,market=market,name='合成股票',
        klines=[f'{d},1,{v},2,1,1,1,0,0,0,0' for d,v in rows]))

class PriceFallback(unittest.TestCase):
    @patch('feeds.time.sleep')
    @patch('feeds.read_json')
    def test_tencent_failure_full_collect(self,read,sleep):
        p=points(640)
        read.side_effect=[ValueError('腾讯日线 · HTTP 501'),doc(p),doc(p[-1:]),
            {'result':{'data':DIVS}},{'result':{'data':FINS}}]
        r=collect(STOCK,NOW)
        self.assertEqual(r['price_source'],'东方财富前复权日线')
        self.assertEqual(r['periods'],390)
        self.assertEqual(r['close'],44.75)
        self.assertAlmostEqual(r['dps'],2.016)
        self.assertEqual([parse_qs(urlparse(read.call_args_list[i][0][0]).query)['fqt'][0] for i in (1,2)],['1','0'])
    @patch('feeds.read_json')
    def test_tencent_success_only_one(self,read):
        read.return_value=test_engine.Providers.tx()
        self.assertEqual(kline('600036',NOW)[0]['price_source'],'腾讯日线')
        self.assertEqual(read.call_count,1)
    @patch('feeds.read_json')
    def test_different_security_market_or_bad_dates(self,read):
        p=points()
        for data in (doc(p,code='600007'),doc(p,market=0),doc(p+[p[-1]]),
                     doc(p[::-1]),doc(points(250)),doc(points(end=NOW.date()-timedelta(days=30))),
                     doc(points(end=NOW.date()+timedelta(days=1)))):
            read.return_value=data
            with self.assertRaises(ValueError):eastmoney_kline('600036',NOW)
    @patch('feeds.read_json')
    def test_adjusted_vs_raw_close_guard(self,read):
        p=points()
        read.side_effect=[doc(p),doc([(p[-1][0],47)])]
        with self.assertRaisesRegex(ValueError,'收盘不一致'):eastmoney_kline('600036',NOW)
    @patch('feeds.read_json')
    def test_both_failed_returns_sources(self,read):
        read.side_effect=[ValueError('HTTP 501'),ValueError('请求失败')]
        with self.assertRaisesRegex(ValueError,'HTTP 501.*东财备用'):kline('600036',NOW)
    @patch('feeds.read_json')
    def test_market_before_close_does_not_accept_intraday(self,read):
        read.return_value=doc(points())
        with self.assertRaisesRegex(ValueError,'日期越界'):eastmoney_kline('600036',NOW.replace(hour=11))
