import json
from scripts.collect_market_daily_breadth_sentiment_history import collect,read_dates

def test_collects_each_proxy_feed_and_writes_two_layers(tmp_path):
    providers={k:(lambda date,k=k:[{'date':date,'feed':k}]) for k in ('limit_up','limit_down','broken_board','previous_limit_up','sse_turnover')}
    r=collect(['20261223'],tmp_path,providers=providers)
    raw=[json.loads(x) for x in (tmp_path/'raw.jsonl').read_text().splitlines()]
    norm=[json.loads(x) for x in (tmp_path/'normalized.jsonl').read_text().splitlines()]
    assert r['counts']['rows']==5 and {x['feed'] for x in raw}==set(providers)
    assert len(norm)==5 and r['files']['raw']['sha256'] and r['files']['normalized']['sha256']
    assert r['coverage_complete'] is False and r['strict_pit_ready'] is False
    assert all(x['data_class']=='market_observation' and x['available_at'] for x in norm)
    assert all((tmp_path/x['source_payload_path']).is_file() for x in norm)
    assert all(x['source_payload_sha256'] for x in norm)

def test_empty_is_unverified_and_retried_on_next_run(tmp_path):
    calls={'n':0}
    def empty(date):
        calls['n']+=1
        return []
    r=collect(['20261223'],tmp_path,providers={'limit_up':empty})
    assert r['counts']['empty_unverified']==1
    collect(['20261223'],tmp_path,providers={'limit_up':empty})
    assert calls['n']==2

def test_successful_task_resumes_without_duplicate_rows(tmp_path):
    calls={'n':0}
    def source(date):
        calls['n']+=1
        return [{'date':date}]
    collect(['20261223'],tmp_path,providers={'limit_up':source})
    r=collect(['20261223'],tmp_path,providers={'limit_up':source})
    assert calls['n']==1 and r['counts']['resumed']==1
    assert r['tasks'][0]['resumed_from_checkpoint'] is True
    assert len((tmp_path/'raw.jsonl').read_text().splitlines())==1

def test_failed_task_is_not_checkpointed(tmp_path):
    calls={'n':0}
    def source(date):
        calls['n']+=1
        if calls['n']==1: raise RuntimeError('temporary')
        return [{'date':date}]
    r=collect(['20261223'],tmp_path,providers={'limit_up':source},retries=1)
    assert r['counts']['failed']==1
    r=collect(['20261223'],tmp_path,providers={'limit_up':source},retries=1)
    assert r['counts']['rows']==1

def test_read_dates_validates(tmp_path):
    p=tmp_path/'dates.txt'; p.write_text('20261223',encoding='utf-8')
    assert read_dates(p)==['20261223']


def test_empty_or_failed_run_still_writes_checkpoint(tmp_path):
    result = collect(['20261223'], tmp_path, providers={'limit_up': lambda date: []})
    checkpoint = json.loads((tmp_path / 'checkpoint.json').read_text())
    assert checkpoint == {'completed': []}
    assert (tmp_path / 'manifest.json').is_file()
    assert result['counts']['empty_unverified'] == 1

def test_duplicate_primary_keys_are_counted_and_not_written_twice(tmp_path):
    row={'代码':'600000','名称':'浦发银行','涨跌幅':1.2}
    result=collect(['20261223'],tmp_path,providers={'limit_up':lambda date:[row,dict(row,涨跌幅=1.3)]})
    raw=[json.loads(x) for x in (tmp_path/'raw.jsonl').read_text().splitlines()]
    norm=[json.loads(x) for x in (tmp_path/'normalized.jsonl').read_text().splitlines()]
    assert result['counts']['duplicate_rows_suppressed']==1
    assert result['counts']['duplicate_primary_keys']==0
    assert len(raw)==len(norm)==1
    assert raw[0]['primary_key']==norm[0]['primary_key']

def test_official_publication_time_and_known_at_are_bound_without_substitution(tmp_path):
    published='2026-12-23T16:30:00+08:00'
    result=collect(['20261223'],tmp_path,providers={'limit_up':lambda date:[{'代码':'600000','发布时间':published}]})
    raw=json.loads((tmp_path/'raw.jsonl').read_text().splitlines()[0])
    norm=json.loads((tmp_path/'normalized.jsonl').read_text().splitlines()[0])
    assert raw['source_public_at']=='2026-12-23T08:30:00+00:00'
    assert raw['source_public_at']==norm['source_public_at']
    assert raw['known_at']==norm['known_at'] and raw['known_at']
    assert raw['captured_at'] and result['strict_pit_ready'] is False  # timestamp alone has no provenance

def test_missing_official_publication_time_stays_unknown(tmp_path):
    result=collect(['20261223'],tmp_path,providers={'limit_up':lambda date:[{'代码':'600000','涨跌幅':1.2}]})
    raw=json.loads((tmp_path/'raw.jsonl').read_text().splitlines()[0])
    assert raw['source_public_at'] is None
    assert raw['known_at'] and raw['captured_at'] and raw['available_at']
    assert raw['data_class']=='market_observation'
    assert result['c6_provenance_complete'] is True
    assert result['strict_pit_ready'] is False


def test_baostock_probe_filters_equities_and_selects_historical_delisted_samples():
    from scripts.probe_baostock_market_breadth_source import select_sample_codes

    master = [
        {"code":"sh.600000","type":"1","status":"1","ipoDate":"1999-11-10","outDate":""},
        {"code":"sz.000001","type":"1","status":"1","ipoDate":"1991-04-03","outDate":""},
        {"code":"sh.600200","type":"1","status":"0","ipoDate":"1999-05-27","outDate":"2025-12-31"},
        {"code":"sz.000851","type":"1","status":"0","ipoDate":"1998-06-09","outDate":"2025-11-11"},
        {"code":"sh.000002","type":"2","status":"1","ipoDate":"1992-02-21","outDate":""},
        {"code":"sh.113042","type":"4","status":"0","ipoDate":"2021-02-10","outDate":"2027-01-25"},
    ]
    assert select_sample_codes(master) == ["sh.600000", "sz.000001", "sh.600200", "sz.000851"]

def test_breadth_gate_rejects_current_only_bse_and_missing_daily_reconciliation():
    from scripts.probe_baostock_market_breadth_source import assess_contract_gate
    gate = assess_contract_gate({"source_public_at_verified": False}, bse_manifest={"coverage_complete": True, "historical_delisted_bse_coverage": False})
    assert gate["C2"]["pass"] is False
    assert gate["C6"]["pass"] is False
    assert gate["contract_pass"] is False
    assert any("historical delisted-BSE" in x for x in gate["C2"]["blockers"])
    assert any("per-session" in x for x in gate["C2"]["blockers"])


def test_baostock_security_master_probe_does_not_impose_universal_publication_time():
    from scripts.probe_baostock_market_breadth_source import assess_contract_gate
    gate = assess_contract_gate({"source_public_at_verified": False})
    assert gate["C6"]["pass"] is False
    assert "does not assess market-row provenance" in gate["C6"]["blocker"]

def test_strict_pit_requires_hash_verified_official_publication_payload(tmp_path):
    import hashlib
    payload=b'{"publishTime":"2026-12-23T16:30:00+08:00","documentId":"sse-20261223"}'
    (tmp_path/'official-payload.json').write_bytes(payload)
    evidence={
        'published_at':'2026-12-23T08:30:00+00:00',
        'document_id':'sse-20261223',
        'source_field':'publishTime',
        'source_payload_path':'official-payload.json',
        'source_payload_sha256':hashlib.sha256(payload).hexdigest(),
        'publisher':'sse',
        'url':'https://www.sse.com.cn/market/stockdata/overview/'
    }
    row={'代码':'600000','发布时间':'2026-12-23T16:30:00+08:00',
         'source_public_at_verified':True,'source_publication_evidence':evidence}
    result=collect(['20261223'],tmp_path,providers={'limit_up':lambda date:[row]})
    raw=json.loads((tmp_path/'raw.jsonl').read_text().splitlines()[0])
    assert raw['source_publication_evidence']==evidence
    assert raw['source_public_at_verified'] is True
    assert result['strict_pit_ready'] is False  # publication evidence alone is not a historical decision-time proof
    assert result['c6_provenance_complete'] is True


def test_default_provider_falls_back_to_explicit_eastmoney_shanghai_index_turnover(monkeypatch,tmp_path):
    from types import SimpleNamespace
    import scripts.collect_market_daily_breadth_sentiment_history as module
    def pool(date):
        return [{'日期':date,'代码':'600000','名称':'样本'}]
    def broken_sse(date):
        raise ValueError('empty SSE response')
    fake_ak=SimpleNamespace(
        stock_zt_pool_em=pool,
        stock_zt_pool_dtgc_em=pool,
        stock_zt_pool_zbgc_em=pool,
        stock_zt_pool_previous_em=pool,
        stock_deal_daily_sse=broken_sse,
        stock_sse_deal_daily=None,
        stock_zh_index_daily_em=lambda symbol:[
            {'日期':'2026-12-22','成交额':100},
            {'日期':'2026-12-23','成交额':200,'收盘':3900},
        ],
    )
    monkeypatch.setattr(module.importlib,'import_module',lambda name:fake_ak)
    result=collect(['20261223'],tmp_path,retries=1)
    rows=[json.loads(x) for x in (tmp_path/'raw.jsonl').read_text().splitlines()]
    turnover=[x for x in rows if x['feed']=='sse_turnover']
    assert result['counts']['failed']==0
    assert len(turnover)==1
    assert turnover[0]['source']=='Eastmoney Shanghai Composite daily-bar traded-amount proxy'
    assert turnover[0]['source_record']['成交额']==200
