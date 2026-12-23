import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import collect_delisted_universe as c


def test_offline_collect(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    pd.DataFrame([{"公司代码": 600001, "公司简称": "样本沪股",
        "上市日期": "1998-01-22", "暂停上市日期": "2009-12-29"}]).to_csv(
            raw / "sse_delist_akshare.csv", index=False)
    pd.DataFrame([{"证券代码": 3, "证券简称": "样本深股",
        "上市日期": "1991-01-14", "终止上市日期": "2002-06-14"}]).to_csv(
            raw / "szse_delist_akshare.csv", index=False)
    pd.DataFrame([{"证券代码": 920000, "证券简称": "样本北股",
        "上市日期": "2020-12-23"}]).to_csv(raw / "bse_active_akshare.csv", index=False)

    summary = c.collect(tmp_path, offline=True)
    assert summary["status_flags"]["history_complete"] is False
    assert summary["status_flags"]["bse_delist_full_registry"] is False
    df = pd.read_csv(tmp_path / "data" / "delisted_universe_observations.csv")
    assert (df.event_class == "BSE_ACTIVE_LISTING").any()
    assert (df.event_class == "SZSE_TERMINATE_LISTING_REGISTRY").any()
    assert not df.loc[df.event_class == "BSE_ACTIVE_LISTING",
                      "is_delist_confirmed"].astype(bool).any()
    sse = df.loc[df.event_class == "SSE_SUSPEND_LISTED_REGISTRY"].iloc[0]
    assert not bool(sse.is_delist_confirmed)
    assert sse.event_semantics == "暂停上市日期_not_proven_termination"
