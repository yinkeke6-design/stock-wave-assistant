import json
from scripts.collect_research_visits_history import collect

def test_dates_are_kept_separate(tmp_path):
    def provider(date):
        assert date == '19900101'
        return [{'代码':'600000','接待日期':'2024-03-01','公告日期':'2024-03-02'}]
    result=collect('19900101',tmp_path,provider=provider)
    row=json.loads((tmp_path/'research_visits.jsonl').read_text().splitlines()[0])
    assert result['row_count']==1
    assert row['visit_date']=='2024-03-01' and row['announcement_date']=='2024-03-02'
    assert row['first_public_at'] is None and result['strict_pit_ready'] is False

def test_empty_is_unverified(tmp_path):
    result=collect('19900101',tmp_path,provider=lambda date: [])
    assert result['status']=='empty_unverified' and result['row_count']==0

def test_failures_are_recorded(tmp_path):
    def fail(date): raise RuntimeError('provider unavailable')
    result=collect('19900101',tmp_path,provider=fail,retries=2,sleep_seconds=0)
    assert result['status']=='failed' and result['attempts']==2