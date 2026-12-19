#!/usr/bin/env python3
"""Retrospective K-line wave segmentation and causal-window snapshots.

Research only. Uses preserved rolling-scan daily states; never emits trade signals.
A candidate wave is a trough-to-peak advance >=40%, retrospectively confirmed
when close retraces >=20% from the running peak. This is a descriptive K-line
segmentation, not a claim that the trough was knowable in real time.
"""
import argparse
import json
from pathlib import Path


def segment_waves(rows, min_advance_pct=40.0, reversal_pct=20.0):
    rows = sorted(rows, key=lambda r: r["date"])
    dates = [r["date"] for r in rows]
    closes = [float(r["close"]) for r in rows]
    waves = []
    mode = "trough"
    low_i = high_i = 0
    low = high = closes[0]
    for i, price in enumerate(closes):
        if mode == "trough":
            if price < low:
                low, low_i = price, i
            if price >= low * (1 + min_advance_pct / 100):
                mode, high, high_i = "peak", price, i
        else:
            if price > high:
                high, high_i = price, i
            if price <= high * (1 - reversal_pct / 100):
                gain = (high / low - 1) * 100
                if gain >= min_advance_pct:
                    waves.append((low_i, high_i, i, gain))
                mode, low, low_i = "trough", price, i
    if mode == "peak":
        gain = (high / low - 1) * 100
        if gain >= min_advance_pct:
            waves.append((low_i, high_i, len(rows)-1, gain))

    # Merge overlapping candidate swings only when their troughs are within
    # 20 actual trading sessions; do not chain entire multi-year advances.
    merged = []
    for w in waves:
        a, b, end, gain = w
        if merged and a - merged[-1]["anchor_index"] <= 20:
            m = merged[-1]
            m["members"] += 1
            if closes[a] < closes[m["anchor_index"]]:
                m["anchor_index"] = a
            if closes[b] > closes[m["peak_index"]]:
                m["peak_index"] = b
            m["confirmation_index"] = max(m["confirmation_index"], end)
        else:
            merged.append({"anchor_index": a, "peak_index": b,
                           "confirmation_index": end, "members": 1})
    out = []
    for n, m in enumerate(merged, 1):
        a, b, end = m["anchor_index"], m["peak_index"], m["confirmation_index"]
        out.append({
            "wave_id": n, "anchor_date": dates[a], "anchor_close": closes[a],
            "peak_date": dates[b], "peak_close": closes[b],
            "advance_pct": round((closes[b] / closes[a] - 1) * 100, 2),
            "sessions_anchor_to_peak": b-a,
            "retracement_confirmation_date": dates[end],
            "candidate_subswings_merged": m["members"],
        })
    return out


def compact_snapshot(row):
    if row is None:
        return None
    keys = ("date", "stage", "status", "stage_path", "continuation_status",
            "trade_signal", "close", "ma20", "ma60", "ret20_pct", "ret60_pct",
            "pos250_pct", "base120_width_pct", "base250_width_pct",
            "base_6_24m_width_pct", "ma_bullish_aligned",
            "technical_stage_reason", "mainwave_path_status",
            "mainwave_path_anchor_date", "mainwave_path_breakout_date")
    return {k: row.get(k) for k in keys}


def build_report(scan, min_advance_pct=40.0, reversal_pct=20.0):
    rows = scan["daily_states"]
    waves = segment_waves(rows, min_advance_pct, reversal_pct)
    by_date = {r["date"]: i for i, r in enumerate(rows)}
    windows = (60, 40, 20, 0, 20, 40, 60)
    detailed = []
    for wave in waves:
        ai, pi = by_date[wave["anchor_date"]], by_date[wave["peak_date"]]
        snapshots = {}
        for offset in (-60, -40, -20, 0, 20, 40, 60):
            idx = ai + offset if offset < 0 else pi + offset if offset > 0 else ai
            snapshots[f"anchor_{offset:+d}" if offset < 0 else
                      f"peak_{offset:+d}" if offset > 0 else "anchor_day"] = (
                          compact_snapshot(rows[idx]) if 0 <= idx < len(rows) else None)
        pre = [compact_snapshot(rows[i]) for i in range(max(0, ai-60), ai)]
        stages = {}
        for r in pre:
            key = r.get("stage") or "NONE"
            stages[key] = stages.get(key, 0) + 1
        wave["pre_anchor_stage_days_60s"] = stages
        wave["pre_anchor_watch_or_trigger_dates"] = [
            r["date"] for r in pre if r.get("stage") in ("WATCH", "TRIGGER")]
        wave["snapshots"] = snapshots
        wave["cause_evidence_status"] = "NOT_IN_PRICE_SCAN"
        wave["cause_review_required"] = [
            "CNINFO公告首发时间及全文", "融资/资本开支/设备到位/试产/客户认证/订单/量产阶段",
            "行业景气与客户需求", "板块相对强度与资金变化", "龙虎榜交易日收盘后披露记录"]
        detailed.append(wave)
    return {
        "schema_version": "changdian-kline-wave-causal-windows-v1",
        "research_only": True, "code": scan.get("code", "sh.600584"),
        "source_scan_start": scan.get("scan_start"),
        "source_scan_end": scan.get("scan_end"),
        "segmentation": {
            "type": "retrospective_close_price_zigzag",
            "min_trough_to_peak_advance_pct": min_advance_pct,
            "peak_reversal_confirmation_pct": reversal_pct,
            "merge_rule": "merge candidate troughs within 20 actual trading sessions",
            "warning": "Retrospective K-line candidates, not real-time launch signals or proven causes."
        },
        "candidate_wave_count": len(detailed),
        "waves": detailed,
        "limitations": [
            "Close-only segmentation; intraday high/low and volume are not used to set pivots.",
            "The 20% reversal confirms a peak only retrospectively; it is not an entry rule.",
            "The scan contains no PIT announcement text, customer/order evidence, sector data, institutional flow or LHB records.",
            "Cause hypotheses must be checked against first-publication timestamps; later reports cannot explain earlier price moves."
        ]
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--scan", required=True)
    p.add_argument("--output", required=True)
    p.add_argument("--ohlcv", default=None)
    p.add_argument("--min-advance-pct", type=float, default=40.0)
    p.add_argument("--reversal-pct", type=float, default=20.0)
    a = p.parse_args()
    scan = json.loads(Path(a.scan).read_text(encoding="utf-8"))
    report = build_report(scan, a.min_advance_pct, a.reversal_pct)
    if a.ohlcv:
        ohlcv = json.loads(Path(a.ohlcv).read_text(encoding="utf-8"))
        bars = {x["date"]: x for x in ohlcv.get("bars", [])}
        for wave in report["waves"]:
            wave["anchor_candle"] = bars.get(wave["anchor_date"])
            wave["peak_candle"] = bars.get(wave["peak_date"])
            ai = next(i for i, row in enumerate(scan["daily_states"]) if row["date"] == wave["anchor_date"])
            pi = next(i for i, row in enumerate(scan["daily_states"]) if row["date"] == wave["peak_date"])
            prior = [bars.get(scan["daily_states"][i]["date"]) for i in range(max(0, ai-60), ai)]
            first20 = [bars.get(scan["daily_states"][i]["date"]) for i in range(ai, min(len(scan["daily_states"]), ai+20))]
            peak20 = [bars.get(scan["daily_states"][i]["date"]) for i in range(pi, min(len(scan["daily_states"]), pi+20))]
            def avg_volume(items):
                vals = [float(x["volume"]) for x in items if x and x.get("volume") is not None]
                return round(sum(vals)/len(vals), 2) if vals else None
            pre20 = avg_volume(prior[-20:])
            prior60 = avg_volume(prior)
            launch20 = avg_volume(first20)
            postpeak20 = avg_volume(peak20)
            wave["volume_context"] = {
                "pre_anchor_avg_volume_20s": pre20,
                "pre_anchor_avg_volume_60s": prior60,
                "first_20_sessions_avg_volume": launch20,
                "peak_after_20_sessions_avg_volume": postpeak20,
                "first20_vs_pre20_volume_ratio": round(launch20/pre20, 3) if pre20 else None,
                "first20_vs_pre60_volume_ratio": round(launch20/prior60, 3) if prior60 else None
            }
        report["ohlcv_source"] = ohlcv.get("source")
        report["ohlcv_bar_count"] = ohlcv.get("bar_count")
    Path(a.output).parent.mkdir(parents=True, exist_ok=True)
    Path(a.output).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"candidate_wave_count": report["candidate_wave_count"],
                      "segmentation": report["segmentation"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
