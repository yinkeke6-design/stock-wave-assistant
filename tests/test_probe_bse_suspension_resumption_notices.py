import json
from pathlib import Path
from scripts.probe_bse_suspension_resumption_notices import collect,extract_event_dates

def test_extract_explicit_suspension_and_resumption_dates():
    suspension=extract_event_dates("本公司股票自2021年11月15日起停牌。","suspension")
    resumption=extract_event_dates("本公司股票自2021年11月17日起复牌交易。","resumption")
    assert suspension["event_date"]=="2021-11-15"
    assert suspension["event_date_verified"] is True
    assert resumption["event_date"]=="2021-11-17"
    assert resumption["event_date_verified"] is True

def test_effective_date_parser_ignores_retrospective_stop_date():
    text=("公司于2025年6月27日停牌核查；经申请，公司股票自2025年7月7日开市起停牌，"
          "停牌时间预计不超过5个交易日。")
    result=extract_event_dates(text,"suspension")
    assert result["event_date"]=="2025-07-07"
    assert result["event_date_verified"] is True


def test_pdf_body_keywords_do_not_create_opposite_notice_event(tmp_path):
    root=tmp_path/"artifacts";pages=root/"cninfo";pages.mkdir(parents=True)
    (pages/"920000-page-001.json").write_text(json.dumps({"announcements":[{
        "secCode":"920000","announcementId":"S1","announcementTitle":"股票停牌公告",
        "adjunctUrl":"2025/S1.pdf"}]},ensure_ascii=False),encoding="utf-8")
    bars=root/"bars.jsonl"
    bars.write_text(json.dumps({"code":"920000","trade_date":"2025-07-07",
        "turnover_cny":0,"volume_shares":0})+"\n",encoding="utf-8")
    pdf_text=("公司于2025年6月27日停牌核查；公司股票自2025年7月7日开市起停牌，"
              "预计于2025年7月14日前复牌。")
    report=collect([pages],root,bars,root/"out",downloader=lambda _:b"%PDF",
        pdf_reader=lambda _:(pdf_text,1))
    events=[json.loads(x) for x in (root/"out/bse_suspension_resumption_events.jsonl").read_text().splitlines()]
    assert len(events)==1
    assert events[0]["event_type"]=="suspension"
    assert events[0]["event_date"]=="2025-07-07"
    assert report["verified_event_rows"]==1


def test_effective_date_parser_ignores_estimated_resumption_deadline():
    from scripts.probe_bse_suspension_resumption_notices import extract_event_dates
    text=("经向北京证券交易所申请，公司股票自 2023 年 3 月 1 日起停牌，"
          "预计将于 2023 年 3 月 15 日前复牌。")
    suspension=extract_event_dates(text,"suspension")
    resumption=extract_event_dates(text,"resumption")
    assert suspension["event_date"]=="2023-03-01"
    assert suspension["event_date_verified"] is True
    assert resumption["event_date"] is None
    assert resumption["event_date_verified"] is False


def test_effective_date_parser_accepts_explicit_one_day_suspension_and_resumption():
    from scripts.probe_bse_suspension_resumption_notices import extract_event_dates
    text=("公司于 2026 年 4 月 29 日（星期三）开市起停牌一天，"
          "并于 2026 年 4 月 30 日（星期四）开市起复牌。")
    suspension=extract_event_dates(text,"suspension")
    resumption=extract_event_dates(text,"resumption")
    assert suspension["event_date"]=="2026-04-29"
    assert resumption["event_date"]=="2026-04-30"


def test_suspension_notice_intervals_classify_zero_volume_bars_with_pit_evidence(tmp_path):
    root=tmp_path/"artifacts";pages=root/"cninfo"/"raw-pages";pages.mkdir(parents=True)
    page={
        "announcements":[
            {"secCode":"920000","secName":"测试股份","announcementId":"S1",
             "announcementTitle":"关于公司股票停牌的公告",
             "adjunctUrl":"2021/S1.pdf"},
            {"secCode":"920000","secName":"测试股份","announcementId":"R1",
             "announcementTitle":"关于公司股票复牌的公告",
             "adjunctUrl":"2021/R1.pdf"}
        ]
    }
    raw_page=pages/"920000-page-001.json"
    raw_page.write_text(json.dumps(page,ensure_ascii=False),encoding="utf-8")
    bars=root/"bars.jsonl"
    bars.write_text("".join(json.dumps(x)+"\n" for x in [
        {"code":"920000","trade_date":"2021-11-15","turnover_cny":0,"volume_shares":0},
        {"code":"920000","trade_date":"2021-11-16","turnover_cny":0,"volume_shares":0},
        {"code":"920000","trade_date":"2021-11-17","turnover_cny":100,"volume_shares":10}
    ]),encoding="utf-8")
    def downloader(url):
        return b"%PDF-S1" if url.endswith("S1.pdf") else b"%PDF-R1"
    def pdf_reader(raw):
        return ("本公司股票自2021年11月15日起停牌。" if b"S1" in raw
                else "本公司股票自2021年11月17日起复牌交易。")
    report=collect([pages],root,bars,root/"out",workers=2,downloader=downloader,pdf_reader=pdf_reader)
    events=[json.loads(x) for x in (root/"out/bse_suspension_resumption_events.jsonl").read_text().splitlines()]
    assert report["verified_event_rows"]==2
    assert report["zero_volume_kline_rows"]==2
    assert report["zero_volume_rows_covered_by_verified_suspension"]==2
    assert report["coverage_complete"] is True
    assert all(x["publication_time_status"]=="UNKNOWN" for x in events)
    assert all(x["source_event_evidence_verified"] for x in events)
    assert all(x["source_public_at"] is None for x in events)
    assert all(len(x["source_payload_sha256"])==64 for x in events)

def test_verified_delisting_date_closes_final_suspension_interval(tmp_path):
    root=tmp_path/"artifacts";pages=root/"cninfo";pages.mkdir(parents=True)
    identity_dir=root/"bse-current";identity_dir.mkdir(parents=True)
    identity={"code":"920305","row_status":"delisted_candidate","outDate":"2026-07-30",
        "outDate_verified":True,"source_url":"https://static.cninfo.com.cn/finalpage/2026-07-29/1225446929.PDF",
        "source_pdf_pages":3,"source_payload_sha256":"a"*64,"source_ipo_pdf_hashes":["b"*64]}
    (identity_dir/"bse_historical_identity.jsonl").write_text(json.dumps(identity)+"\n",encoding="utf-8")
    (pages/"920305-page-001.json").write_text(json.dumps({"announcements":[{
        "secCode":"920305","announcementId":"S1","announcementTitle":"股票停牌公告",
        "adjunctUrl":"2026/S1.pdf"}]},ensure_ascii=False),encoding="utf-8")
    bars=root/"bars.jsonl"
    bars.write_text("".join(json.dumps({"code":"920305","trade_date":day,
        "turnover_cny":0,"volume_shares":0})+"\\n" for day in
        ("2026-04-30","2026-05-06","2026-07-08")),encoding="utf-8")
    report=collect([pages],root,bars,root/"out",downloader=lambda _:b"%PDF",
        pdf_reader=lambda _:( "公司股票自2026年4月30日开市起停牌。",1))
    assert report["verified_event_rows"]==1
    assert report["zero_volume_rows_covered_by_verified_suspension"]==3
    assert report["zero_volume_rows_unclassified"]==0
    assert report["verified_delisting_terminal_dates"]=={"920305":"2026-07-30"}
    assert report["coverage_complete"] is True


def test_ambiguous_suspension_date_does_not_classify_zero_volume_rows(tmp_path):
    root=tmp_path/"artifacts";pages=root/"cninfo";pages.mkdir(parents=True)
    (pages/"920000-page-001.json").write_text(json.dumps({"announcements":[{
        "secCode":"920000","announcementId":"S1","announcementTitle":"股票停牌公告",
        "announcementTime":1636934400000,"adjunctUrl":"2021/S1.pdf"}]}),encoding="utf-8")
    bars=root/"bars.jsonl"
    bars.write_text(json.dumps({"code":"920000","trade_date":"2021-11-15","turnover_cny":0,"volume_shares":0})+"\n")
    report=collect([pages],root,bars,root/"out",downloader=lambda _:b"%PDF",
        pdf_reader=lambda _: "股票自2021年11月15日起停牌，另于2021年11月16日起暂停交易。")
    assert report["verified_event_rows"]==0
    assert report["zero_volume_rows_unclassified"]==1
    assert report["coverage_complete"] is False



def test_cninfo_inline_highlight_markup_does_not_hide_resumption_notice(tmp_path):
    root=tmp_path/"artifacts";pages=root/"cninfo";pages.mkdir(parents=True)
    (pages/"920039-page-001.json").write_text(json.dumps({"announcements":[{
        "secCode":"831039","secName":"国义招标","announcementId":"R1",
        "announcementTitle":"关于筹划重大资产重组事项的<em>复</em><em>牌</em>公告",
        "adjunctUrl":"2023/R1.pdf"
    }]},ensure_ascii=False),encoding="utf-8")
    bars=root/"bars.jsonl"
    bars.write_text(json.dumps({"code":"920039","trade_date":"2023-03-01","turnover_cny":0,"volume_shares":0})+"\n")
    report=collect([pages],root,bars,root/"out",downloader=lambda _:b"%PDF-R1",
        pdf_reader=lambda _:("公司股票自2023年3月15日起复牌交易。",1))
    events=[json.loads(x) for x in (root/"out/bse_suspension_resumption_events.jsonl").read_text().splitlines()]
    assert report["candidate_notice_documents"]==1
    assert report["verified_resumption_events"]==1
    assert events[0]["event_date"]=="2023-03-15"
    assert events[0]["announcement_title"]=="关于筹划重大资产重组事项的复牌公告"

def test_live_cninfo_search_finds_missing_suspension_and_resumption_notices(tmp_path,monkeypatch):
    from scripts import probe_bse_suspension_resumption_notices as probe
    root=tmp_path/"artifacts";root.mkdir()
    bars=root/"bars.jsonl"
    bars.write_text(json.dumps({"code":"920000","trade_date":"2021-11-15","turnover_cny":0,"volume_shares":0})+"\n")
    seen=[]
    def fetch(_session,code,org,page,searchkey):
        seen.append(searchkey)
        title="股票停牌公告" if searchkey=="停牌" else "股票复牌公告"
        aid="S1" if searchkey=="停牌" else "R1"
        return {"totalRecord":1,"announcements":[{
            "secCode":code,"secName":"测试股份","announcementId":aid,"announcementTitle":title,
            "announcementTime":1636934400000 if aid=="S1" else 1637107200000,
            "adjunctUrl":f"2021/{aid}.pdf"
        }]}
    monkeypatch.setattr(probe,"resolve_org_id",lambda *_:"ORG")
    monkeypatch.setattr(probe,"fetch_page",fetch)
    def pdf_reader(raw):
        return (("本公司股票自2021年11月15日起停牌。" if b"S1" in raw
                 else "本公司股票自2021年11月17日起复牌交易。"),1)
    report=probe.collect([],root,bars,root/"out",downloader=lambda url:(b"%PDF-S1" if url.endswith("S1.pdf") else b"%PDF-R1"),
                         pdf_reader=pdf_reader,live_search=True)
    assert seen==["停牌","复牌"]
    assert report["live_search_enabled"] is True
    assert report["candidate_notice_documents"]==2
    assert report["verified_event_rows"]==2


def test_live_cninfo_short_page_before_reported_total_fails_closed(tmp_path,monkeypatch):
    from scripts import probe_bse_suspension_resumption_notices as probe
    root=tmp_path/"artifacts";root.mkdir()
    bars=root/"bars.jsonl"
    bars.write_text(json.dumps({"code":"920000","trade_date":"2021-11-15","turnover_cny":0,"volume_shares":0})+"\n")
    monkeypatch.setattr(probe,"resolve_org_id",lambda *_:"ORG")
    monkeypatch.setattr(probe,"fetch_page",lambda session,code,org,page,keyword:{
        "totalRecord":31,"announcements":[{"secCode":code,"announcementId":"S1",
            "announcementTitle":"股票停牌公告","announcementTime":1636934400000,
            "adjunctUrl":"2021/S1.pdf"}]})
    report=probe.collect([],root,bars,root/"out",downloader=lambda _:b"%PDF",
        pdf_reader=lambda _:("本公司股票自2021年11月15日起停牌。",1),live_search=True)
    assert report["live_pagination_complete"] is False
    assert report["live_query_results"]
    assert all(not item["pagination_complete"] for item in report["live_query_results"])
    assert report["coverage_complete"] is False
    assert report["live_search_errors"]
