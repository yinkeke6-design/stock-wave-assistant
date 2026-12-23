import unittest
from scripts.collect_security_master import normalize, call_with_retries

class SecurityMasterTests(unittest.TestCase):
    def test_retry_transient_failure_then_success(self):
        calls={"n":0}
        def flaky():
            calls["n"]+=1
            if calls["n"]<3: raise ConnectionError("temporary reset")
            return "ok"
        delays=[]
        value, attempts=call_with_retries(flaky,attempts=4,sleep=delays.append)
        self.assertEqual(value,"ok")
        self.assertEqual(attempts,3)
        self.assertEqual(calls["n"],3)
        self.assertEqual(delays,[1,2])

    def test_retry_exhaustion_raises(self):
        delays=[]
        def down():
            raise ConnectionError("down")
        with self.assertRaises(ConnectionError):
            call_with_retries(down,attempts=3,sleep=delays.append)
        self.assertEqual(delays,[1,2])


    def test_observation_does_not_claim_permanent_identity(self):
        out=normalize("sse_main",{"证券代码":"600000","证券简称":"浦发银行"},"2026-12-21T00:00:00+00:00")
        self.assertEqual(out["security_key"],"SSE:600000")
        self.assertIsNone(out["security_id"])
        self.assertIsNone(out["issuer_id"])
        self.assertEqual(out["identity_resolution_status"],"unresolved_observation_only")
        self.assertTrue(out["security_observation_id"])


    def test_normalize_sina_code_name_aliases(self):
        out=normalize("sina_a_fallback",{"code":"600000","name":"浦发银行"},"2026-12-22T00:00:00+00:00")
        self.assertEqual(out["security_code"],"600000")
        self.assertEqual(out["security_name"],"浦发银行")
        self.assertEqual(out["exchange"],"SSE")

    def test_normalize_sina_numeric_float_code(self):
        out=normalize("sina_a_fallback",{"code":1.0,"name":"平安银行"},"2026-12-22T00:00:00+00:00")
        self.assertEqual(out["security_code"],"000001")
        self.assertEqual(out["security_name"],"平安银行")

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
