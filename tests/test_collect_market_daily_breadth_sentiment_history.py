import json
from scripts.collect_market_daily_breadth_sentiment_history import collect,read_dates

def test_collects_each_proxy_feed(tmp_path):
    providers={k:(lambda date,k=k:[{'date':date,'feed':k}]) for k in ('limit_up','limit_down','broken_board','previous_limit_up','sse_turnover')}
    r=collect(['20261223'],tmp_path,providers=providers)
    rows=[json.loads(x) for x in (tmp_path/'market_daily_breadth_sentiment.jsonl').read_text().splitlines()]
    assert r['counts']['rows']==5 and {x['feed'] for x in rows}==set(providers)
    assert r['strict_pit_ready'] is False

def test_empty_is_unverified(tmp_path):
    r=collect(['20261223'],tmp_path,providers={'limit_up':lambda date:[]})
    assert r['counts']['empty_unverified']==1

def test_read_dates_validates(tmp_path):
    p=tmp_path/'dates.txt'; p.write_text('20261223\\n',encoding='utf-8')
    assert read_dates(p)==['20261223']