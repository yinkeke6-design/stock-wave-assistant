import sys
from pathlib import Path
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_issuer_identity as m


def test_code_normalization():
    assert m.zfill_code(4) == "000004"
    assert m.zfill_code("000001") == "000001"


def test_name_similarity():
    assert m.jaccard_chars("abc", "abc") == 1.0
    assert m.jaccard_chars("AAAA公司", "BBBB集团") < 0.5


def test_offline_build(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    frames = {
        "sse_delist_akshare.csv": [{"公司代码": 600001, "公司简称": "沪样本", "上市日期": "1998-01-01", "暂停上市日期": "2009-01-01"}],
        "szse_delist_akshare.csv": [{"证券代码": 1, "证券简称": "深样本", "上市日期": "1991-01-01", "终止上市日期": "2002-01-01"}],
        "bse_active_akshare.csv": [{"证券代码": 920000, "证券简称": "北样本", "上市日期": "2020-01-01"}],
        "szse_full_name_change.csv": [{"变更日期": "2010-01-01", "证券代码": 1, "证券简称": "样", "变更前全称": "甲甲甲股份有限公司", "变更后全称": "乙乙乙科技集团有限公司"}],
        "szse_short_name_change.csv": [{"变更日期": "2010-01-01", "证券代码": 1, "证券简称": "样", "变更前简称": "甲A", "变更后简称": "乙B"}],
    }
    for name, rows in frames.items():
        pd.DataFrame(rows).to_csv(raw / name, index=False)
    manifest = m.build(tmp_path, offline=True)
    assert manifest["counts"]["confirmed_issuer_id"] == 0
    assert manifest["status_flags"]["history_complete"] is False
    assert manifest["status_flags"]["identity_confirmed"] is False
    master = pd.read_csv(tmp_path / "data" / "issuer_master.csv")
    assert set(master.issuer_id) == {"UNRESOLVED"}
    rel = pd.read_csv(tmp_path / "data" / "issuer_relationships.csv")
    assert len(rel) == 1
    assert rel.iloc[0].splice_financials_across_date.startswith("FORBIDDEN")
