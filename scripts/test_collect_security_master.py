import unittest
from scripts.collect_security_master import normalize

class SecurityMasterTests(unittest.TestCase):
    def test_normalize_sse(self):
        row={"证券代码":"600000","证券简称":"浦发银行","上市日期":"1999-11-10","证券全称":"上海浦东发展银行股份有限公司"}
        out=normalize("sse_main",row,"2026-12-21T00:00:00+00:00")
        self.assertEqual(out["security_code"],"600000")
        self.assertEqual(out["exchange"],"SSE")
        self.assertEqual(out["status_scope"],"listed_snapshot")
        self.assertEqual(out["listing_date"],"1999-11-10")
    def test_normalize_bse(self):
        out=normalize("bse_active",{"证券代码":"920316","证券简称":"鑫巨宏"},"t")
        self.assertEqual(out["exchange"],"BSE")
    def test_preserve_delist_observation(self):
        out=normalize("szse_delist",{"证券代码":"000003","证券简称":"退市金田","终止上市日期":"2002-06-14"},"t")
        self.assertEqual(out["status_scope"],"delisted_registry")
        self.assertEqual(out["delisting_or_suspension_date"],"2002-06-14")
        self.assertIn("source_record",out)

if __name__=="__main__": unittest.main()
