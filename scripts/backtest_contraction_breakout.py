#!/usr/bin/env python3
"""Auditable daily-bar A-share backtest for a contraction-breakout baseline.

Signals are computed after a session close and can only enter at the next
exchange session's open. The engine intentionally requires an explicit
exchange calendar and historical limit prices; it does not guess missing
trading rules or silently forward a missed entry.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
from dataclasses import dataclass, asdict
from datetime import date
from pathlib import Path
from typing import Any

BAR_REQUIRED = {
    "date", "code", "open", "high", "low", "close", "volume",
    "tradestatus", "limit_up", "limit_down",
}
FEE_REQUIRED = {
    "start_date", "commission_bps", "stamp_tax_bps",
    "transfer_bps", "slippage_bps",
}


def number(value: Any, field: str, *, allow_blank: bool = False) -> float | None:
    if value is None or str(value).strip() == "":
        if allow_blank:
            return None
        raise ValueError(f"blank numeric field: {field}")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"non-finite numeric field: {field}={value}")
    return result


def read_calendar(path: Path) -> list[str]:
    with path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames or "date" not in reader.fieldnames:
            raise ValueError("calendar CSV must contain a 'date' column")
        dates = [date.fromisoformat(row["date"]).isoformat() for row in reader]
    if not dates:
        raise ValueError("calendar is empty")
    if dates != sorted(set(dates)):
        raise ValueError("calendar dates must be unique and strictly ascending")
    return dates


def read_bars(path: Path, calendar: list[str]) -> dict[str, dict[str, dict[str, float]]]:
    cal = set(calendar)
    grouped: dict[str, dict[str, dict[str, float]]] = {}
    with path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        fields = set(reader.fieldnames or [])
        missing = sorted(BAR_REQUIRED - fields)
        if missing:
            raise ValueError(f"bars CSV missing required columns: {missing}")
        for row_no, row in enumerate(reader, 2):
            d = date.fromisoformat(row["date"]).isoformat()
            code = row["code"].strip()
            if d not in cal:
                raise ValueError(f"bar date {d} not in supplied exchange calendar (row {row_no})")
            if not code:
                raise ValueError(f"blank code at row {row_no}")
            if d in grouped.setdefault(code, {}):
                raise ValueError(f"duplicate bar for {code} on {d}")
            status = int(float(row["tradestatus"]))
            bar = {"tradestatus": float(status)}
            for field in ("open", "high", "low", "close", "volume", "limit_up", "limit_down"):
                bar[field] = number(row[field], f"{field} row {row_no}", allow_blank=(status != 1)) or 0.0
            if status == 1:
                if min(bar["open"], bar["high"], bar["low"], bar["close"], bar["volume"]) <= 0:
                    raise ValueError(f"non-positive tradable bar value for {code} on {d}")
                if bar["low"] > min(bar["open"], bar["close"]) or bar["high"] < max(bar["open"], bar["close"]):
                    raise ValueError(f"OHLC relationship invalid for {code} on {d}")
                if bar["limit_up"] <= 0 or bar["limit_down"] <= 0:
                    raise ValueError(f"historical price limits required for tradable bar {code} on {d}")
                if bar["limit_down"] >= bar["limit_up"]:
                    raise ValueError(f"invalid price limits for {code} on {d}")
            grouped[code][d] = bar
    if not grouped:
        raise ValueError("bars file contains no rows")
    return grouped


def read_fee_schedule(path: Path) -> list[dict[str, float | str]]:
    rows = []
    with path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        missing = sorted(FEE_REQUIRED - set(reader.fieldnames or []))
        if missing:
            raise ValueError(f"fee schedule missing columns: {missing}")
        for row in reader:
            item: dict[str, float | str] = {"start_date": date.fromisoformat(row["start_date"]).isoformat()}
            for key in ("commission_bps", "stamp_tax_bps", "transfer_bps", "slippage_bps"):
                value = number(row[key], key)
                if value is None or value < 0:
                    raise ValueError(f"fee value must be non-negative: {key}")
                item[key] = value
            rows.append(item)
    rows.sort(key=lambda x: str(x["start_date"]))
    if not rows or len({x["start_date"] for x in rows}) != len(rows):
        raise ValueError("fee schedule must have unique dated rows")
    return rows


def fees_for(day: str, schedule: list[dict[str, float | str]]) -> dict[str, float]:
    eligible = [x for x in schedule if str(x["start_date"]) <= day]
    if not eligible:
        raise ValueError(f"fee schedule has no rate effective on {day}")
    row = eligible[-1]
    return {k: float(row[k]) for k in ("commission_bps", "stamp_tax_bps", "transfer_bps", "slippage_bps")}


def commission(amount: float, rate_bps: float, minimum: float) -> float:
    return max(minimum, amount * rate_bps / 10000.0) if amount > 0 else 0.0


def make_signals(
    bars: dict[str, dict[str, dict[str, float]]],
    calendar: list[str],
    box_days: int,
    contraction_pct: float,
    volume_multiple: float,
) -> dict[str, list[str]]:
    """Return signal dates by code. Each signal is known only after that close."""
    signals: dict[str, list[str]] = {}
    needed = 2 * box_days
    for code, series in bars.items():
        date_to_bar = series
        emitted = []
        for i, day in enumerate(calendar):
            if i < needed:
                continue
            current = date_to_bar.get(day)
            if not current or current["tradestatus"] != 1:
                continue
            history_dates = calendar[i - needed:i]
            history = [date_to_bar.get(d) for d in history_dates]
            # A missing or suspended session invalidates the rolling setup.
            if any(b is None or b["tradestatus"] != 1 for b in history):
                continue
            older, recent = history[:box_days], history[box_days:]
            recent_range = sum((b["high"] - b["low"]) / b["close"] for b in recent) / box_days
            older_range = sum((b["high"] - b["low"]) / b["close"] for b in older) / box_days
            if older_range <= 0 or recent_range > older_range * (1.0 - contraction_pct / 100.0):
                continue
            box_high = max(b["high"] for b in recent)
            avg_volume = sum(b["volume"] for b in recent) / box_days
            if current["close"] > box_high and current["volume"] >= avg_volume * volume_multiple:
                emitted.append(day)
        if emitted:
            signals[code] = emitted
    return signals


@dataclass
class Position:
    code: str
    entry_date: str
    entry_index: int
    entry_price: float
    shares: int
    entry_cost: float
    scheduled_exit_index: int
    last_mark: float


def run_backtest(
    bars: dict[str, dict[str, dict[str, float]]],
    calendar: list[str],
    fee_schedule: list[dict[str, float | str]],
    *,
    box_days: int = 20,
    contraction_pct: float = 30.0,
    volume_multiple: float = 1.5,
    holding_days: int = 10,
    initial_cash: float = 1_000_000.0,
    max_positions: int = 5,
    lot_size: int = 100,
    min_commission: float = 5.0,
) -> dict[str, Any]:
    if box_days < 2 or holding_days < 1 or max_positions < 1 or lot_size < 1:
        raise ValueError("box_days>=2, holding_days>=1, max_positions>=1 and lot_size>=1 required")
    if not 0 < contraction_pct < 100 or volume_multiple <= 0 or initial_cash <= 0:
        raise ValueError("invalid strategy or capital parameter")

    signals = make_signals(bars, calendar, box_days, contraction_pct, volume_multiple)
    signal_lookup = {(code, day) for code, days in signals.items() for day in days}
    cash = float(initial_cash)
    positions: dict[str, Position] = {}
    trades: list[dict[str, Any]] = []
    equity_curve = []
    skipped = {"signal_without_next_session": 0, "missing_or_suspended_entry": 0,
               "limit_up_entry_blocked": 0, "capacity_or_cash": 0,
               "limit_down_exit_delayed": 0, "missing_or_suspended_exit": 0}
    slot_budget = initial_cash / max_positions

    for i, day in enumerate(calendar):
        # Process next-session entries at today's open before any same-day close exits.
        if i > 0:
            prior_day = calendar[i - 1]
            candidates = sorted(code for code, sig_day in signal_lookup if sig_day == prior_day)
            for code in candidates:
                if code in positions:
                    continue
                bar = bars.get(code, {}).get(day)
                if not bar or bar["tradestatus"] != 1:
                    skipped["missing_or_suspended_entry"] += 1
                    continue
                if bar["open"] >= bar["limit_up"] - 1e-8:
                    skipped["limit_up_entry_blocked"] += 1
                    continue
                if len(positions) >= max_positions:
                    skipped["capacity_or_cash"] += 1
                    continue
                rate = fees_for(day, fee_schedule)
                entry_price = bar["open"] * (1.0 + rate["slippage_bps"] / 10000.0)
                shares = int(min(slot_budget, cash) / entry_price / lot_size) * lot_size
                while shares > 0:
                    gross = entry_price * shares
                    buy_fee = commission(gross, rate["commission_bps"], min_commission)
                    transfer = gross * rate["transfer_bps"] / 10000.0
                    total = gross + buy_fee + transfer
                    if total <= cash + 1e-8:
                        break
                    shares -= lot_size
                if shares <= 0:
                    skipped["capacity_or_cash"] += 1
                    continue
                cash -= total
                positions[code] = Position(
                    code=code, entry_date=day, entry_index=i, entry_price=entry_price,
                    shares=shares, entry_cost=total,
                    scheduled_exit_index=i + holding_days, last_mark=bar["close"],
                )


        # Then process due exits at today's close; their cash is unavailable to today's opening orders.
        for code in sorted(list(positions)):
            pos = positions[code]
            if i < pos.scheduled_exit_index:
                continue
            bar = bars.get(code, {}).get(day)
            if not bar or bar["tradestatus"] != 1:
                skipped["missing_or_suspended_exit"] += 1
                continue
            if bar["close"] <= bar["limit_down"] + 1e-8:
                skipped["limit_down_exit_delayed"] += 1
                continue
            rate = fees_for(day, fee_schedule)
            raw_exit = bar["close"]
            exit_price = raw_exit * (1.0 - rate["slippage_bps"] / 10000.0)
            gross = exit_price * pos.shares
            exit_fee = commission(gross, rate["commission_bps"], min_commission)
            exit_tax = gross * rate["stamp_tax_bps"] / 10000.0
            transfer = gross * rate["transfer_bps"] / 10000.0
            proceeds = gross - exit_fee - exit_tax - transfer
            cash += proceeds
            net_pnl = proceeds - pos.entry_cost
            trades.append({
                "code": code, "entry_date": pos.entry_date, "exit_date": day,
                "entry_price": round(pos.entry_price, 6), "exit_price": round(exit_price, 6),
                "shares": pos.shares, "entry_cost": round(pos.entry_cost, 2),
                "exit_proceeds": round(proceeds, 2), "net_pnl": round(net_pnl, 2),
                "net_return_pct": round(net_pnl / pos.entry_cost * 100.0, 4),
                "holding_calendar_sessions": i - pos.entry_index,
                "exit_reason": "fixed_holding_period",
            })
            del positions[code]

        market_value = 0.0
        for code, pos in positions.items():
            bar = bars.get(code, {}).get(day)
            if bar and bar["tradestatus"] == 1:
                pos.last_mark = bar["close"]
            market_value += pos.last_mark * pos.shares
        equity = cash + market_value
        equity_curve.append({"date": day, "cash": round(cash, 2),
                             "market_value": round(market_value, 2),
                             "equity": round(equity, 2), "open_positions": len(positions)})

    skipped["signal_without_next_session"] = sum(1 for _, signal_day in signal_lookup if signal_day == calendar[-1])
    ending_equity = equity_curve[-1]["equity"]
    peak = -float("inf")
    max_drawdown = 0.0
    for point in equity_curve:
        peak = max(peak, point["equity"])
        if peak > 0:
            max_drawdown = max(max_drawdown, (peak - point["equity"]) / peak)
    wins = [t for t in trades if t["net_pnl"] > 0]
    losses = [t for t in trades if t["net_pnl"] < 0]
    gross_profit = sum(t["net_pnl"] for t in wins)
    gross_loss = abs(sum(t["net_pnl"] for t in losses))
    elapsed_days = max(1, (date.fromisoformat(calendar[-1]) - date.fromisoformat(calendar[0])).days)
    total_return = ending_equity / initial_cash - 1.0
    cagr = (ending_equity / initial_cash) ** (365.25 / elapsed_days) - 1.0 if ending_equity > 0 else -1.0
    return {
        "strategy": "contraction_breakout_baseline",
        "parameters": {"box_days": box_days, "contraction_pct": contraction_pct,
                       "volume_multiple": volume_multiple, "holding_days": holding_days,
                       "initial_cash": initial_cash, "max_positions": max_positions,
                       "lot_size": lot_size, "min_commission": min_commission},
        "period": {"start": calendar[0], "end": calendar[-1], "calendar_sessions": len(calendar)},
        "performance": {
            "initial_cash": round(initial_cash, 2), "ending_equity": round(ending_equity, 2),
            "total_return_pct": round(total_return * 100.0, 4),
            "cagr_pct": round(cagr * 100.0, 4),
            "max_drawdown_pct": round(max_drawdown * 100.0, 4),
            "completed_trades": len(trades),
            "win_rate_pct": round(len(wins) / len(trades) * 100.0, 4) if trades else None,
            "average_win_pct": round(sum(t["net_return_pct"] for t in wins) / len(wins), 4) if wins else None,
            "average_loss_pct": round(sum(t["net_return_pct"] for t in losses) / len(losses), 4) if losses else None,
            "profit_factor": round(gross_profit / gross_loss, 4) if gross_loss else (None if not gross_profit else "infinite_no_losses"),
            "net_profit": round(ending_equity - initial_cash, 2),
            "open_positions_at_end": len(positions),
        },
        "execution": {
            "entry": "signal after close; next exchange session open; locked limit-up entries skipped",
            "exit": "fixed holding horizon; earliest exit is a later session close (T+1); locked limit-down close delays exit",
            "position_sizing": "fixed initial-capital slot budget, equal-weight slots, 100-share lots by default",
            "fees": "dated fee schedule; commission minimum; sell-side stamp tax; transfer fee and slippage on both sides",
            "missing_data": "missing/suspended next-session bars do not receive delayed entries; existing positions retain last observable close for marking",
            "price_limits": "historical limit_up and limit_down values are required on every tradable bar; unknown-limit sessions are excluded from fills",
            "limitations": ["daily OHLC cannot reconstruct queue priority or intraday path",
                            "historical fee schedule and historical price limits must be supplied from verified sources",
                            "no stop-loss, take-profit, sector filter or portfolio benchmark in this baseline",
                            "point-in-time security universe and delisted coverage must be audited separately"],
        },
        "skipped_events": skipped,
        "open_positions": [asdict(p) for p in positions.values()],
        "trades": trades,
        "equity_curve": equity_curve,
    }


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--bars", required=True, type=Path, help="CSV with required daily OHLCV and historical limit columns")
    p.add_argument("--calendar", required=True, type=Path, help="CSV with one ascending 'date' column")
    p.add_argument("--fees", required=True, type=Path, help="dated fee schedule CSV; see docs")
    p.add_argument("--out", required=True, type=Path, help="output directory")
    p.add_argument("--box-days", type=int, default=20)
    p.add_argument("--contraction-pct", type=float, default=30.0)
    p.add_argument("--volume-multiple", type=float, default=1.5)
    p.add_argument("--holding-days", type=int, default=10)
    p.add_argument("--initial-cash", type=float, default=1_000_000.0)
    p.add_argument("--max-positions", type=int, default=5)
    p.add_argument("--lot-size", type=int, default=100)
    p.add_argument("--min-commission", type=float, default=5.0)
    a = p.parse_args()
    calendar = read_calendar(a.calendar)
    bars = read_bars(a.bars, calendar)
    fees = read_fee_schedule(a.fees)
    result = run_backtest(
        bars, calendar, fees, box_days=a.box_days, contraction_pct=a.contraction_pct,
        volume_multiple=a.volume_multiple, holding_days=a.holding_days,
        initial_cash=a.initial_cash, max_positions=a.max_positions,
        lot_size=a.lot_size, min_commission=a.min_commission,
    )
    a.out.mkdir(parents=True, exist_ok=True)
    trades = result.pop("trades")
    equity = result.pop("equity_curve")
    (a.out / "report.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    write_csv(a.out / "trades.csv", trades)
    write_csv(a.out / "equity_curve.csv", equity)
    print(json.dumps(result["performance"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
