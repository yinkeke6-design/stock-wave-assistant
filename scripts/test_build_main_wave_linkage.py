import csv, gzip, json, tempfile, unittest
from pathlib import Path
from scripts.build_main_wave_linkage import day_of, event_sectors, load_events, load_industries, asof_industry, prior_price_status, SECTORS

class MainWaveLinkageTests(unittest.TestCase):
    def test_date_parser_and_sector_mapping(self):
        self.assertEqual(day_of("2026年12月12日"), "2026-12-12")
        self.assertEqual(day_of("not-a-date"), "")
        self.assertIn("semiconductor", event_sectors("国家支持集成电路和芯片产业发展"))
        self.assertEqual(event_sectors("关于支持产业高质量发展的通知"), [])
        self.assertEqual(event_sectors("计算机行业服务能力持续提升"), [])
        # Airline/airport operators are not automatically treated as eVTOL beneficiaries.
        low_altitude_industries = SECTORS["low_altitude"]["industry"]
        self.assertNotIn("航空运输", low_altitude_industries)
        self.assertIn("航空装备制造", low_altitude_industries)
        self.assertIn("无人机制造", low_altitude_industries)
        # Water-policy terms must not be routed into the electric-grid sector.
        self.assertNotIn("水利", SECTORS["power_grid"]["event"])
        self.assertNotIn("水利管理", SECTORS["power_grid"]["industry"])
        self.assertIn("水利", SECTORS["water_resources"]["event"])
        self.assertIn("水利管理", SECTORS["water_resources"]["industry"])
        water_event = event_sectors("水利部发布水库大坝安全建设指导意见")
        self.assertIn("water_resources", water_event)
        self.assertNotIn("power_grid", water_event)
        low_altitude_event = event_sectors("低空经济商业化提速，eVTOL企业算起经济账")
        self.assertIn("low_altitude", low_altitude_event)

    def test_archived_event_normalizes_six_digit_issuer_code(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            payload={"snapshot_id":"s1","sources":{"announcements":{"payload":{"items":[
                {"title":"公司签订重大采购合同","publishedAt":"2026-12-11T09:00:00Z","code":"600000","source":"测试","url":"https://example.com"}
            ]}}}}
            with gzip.open(root/"snap.json.gz","wt",encoding="utf-8") as f: json.dump(payload,f)
            events=load_events(root)
            self.assertEqual(len(events),1)
            self.assertEqual(events[0]["code"],"sh.600000")

    def test_price_features_must_be_strictly_before_event(self):
        self.assertEqual(prior_price_status("2026-12-10","2026-12-11",20),"available_prior_session")
        self.assertEqual(prior_price_status("2026-12-11","2026-12-11",20),"stale_or_incomplete")
        self.assertEqual(prior_price_status("2026-12-10","2026-12-11",19),"stale_or_incomplete")

    def test_industry_asof_never_uses_future_snapshot(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"industry.csv.gz"
            with gzip.open(p,"wt",newline="",encoding="utf-8") as f:
                w=csv.writer(f)
                w.writerow(["snapshot_date","updateDate","code","code_name","industry","industryClassification"])
                w.writerow(["2026-10-30","2026-10-29","sh.600000","浦发银行","银行业","test"])
                w.writerow(["2026-11-30","2026-11-27","sh.600000","浦发银行","银行业新分类","test"])
            snapshots=load_industries([p])
            d, row=asof_industry(snapshots,"sh.600000","2026-11-15")
            self.assertEqual(d,"2026-10-30")
            self.assertEqual(row["industry"],"银行业")

if __name__=="__main__": unittest.main()
