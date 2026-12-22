#!/usr/bin/env python3
"""Audit whether observations are safe for point-in-time historical use.

Missing timestamps are classified as NOT_PIT_READY rather than silently inferred
from report_period, event_date, or capture time.
"""
import argparse, gzip, json
from datetime import datetime, timezone
from pathlib import Path

def parse_aware(value):
    if value in (None, ""):
        return None, "missing"
    try:
        parsed=datetime.fromisoformat(str(value).replace("Z","+00:00"))
    except (TypeError, ValueError):
        return None, "invalid"
    if parsed.tzinfo is None:
        return None, "timezone_missing"
    return parsed.astimezone(timezone.utc), None

def audit_row(row):
    reasons=[]
    if not isinstance(row,dict):
        return {"status":"NOT_PIT_READY","reasons":["row_not_object"]}
    public,public_error=parse_aware(row.get("first_public_at"))
    known,known_error=parse_aware(row.get("known_at"))
    captured,captured_error=parse_aware(row.get("captured_at"))
    for field,error in (("first_public_at",public_error),("known_at",known_error),("captured_at",captured_error)):
        if error: reasons.append(field+":"+error)
    if public and known and known < public:
        reasons.append("known_before_first_publication")
    if known and captured and known > captured:
        reasons.append("known_after_capture")
    if public and captured and public > captured:
        reasons.append("publication_after_capture")
    if row.get("source_time_precision") in ("date_only","date_only_or_missing","unknown"):
        reasons.append("source_time_not_intraday_verified")
    if row.get("time_semantics_verified") is not True:
        reasons.append("source_time_semantics_unverified")
    return {"status":"PIT_READY" if not reasons else "NOT_PIT_READY","reasons":sorted(set(reasons))}

def load_rows(path):
    path=Path(path)
    opener=gzip.open if path.suffix==".gz" else open
    with opener(path,"rt",encoding="utf-8") as f:
        for line in f:
            if line.strip():
                yield json.loads(line)

def audit(rows):
    total=ready=0; reason_counts={}
    samples=[]
    for index,row in enumerate(rows,1):
        result=audit_row(row); total+=1
        if result["status"]=="PIT_READY": ready+=1
        else:
            for reason in result["reasons"]:
                reason_counts[reason]=reason_counts.get(reason,0)+1
            if len(samples)<100:
                samples.append({"row":index,"reasons":result["reasons"]})
    return {"rows":total,"pit_ready_rows":ready,"not_pit_ready_rows":total-ready,
            "pit_ready_ratio":(ready/total if total else 0.0),"reason_counts":reason_counts,
            "not_ready_samples":samples,"strict_pit_ready":total>0 and ready==total}

def main():
    p=argparse.ArgumentParser(); p.add_argument("input"); p.add_argument("--output"); p.add_argument("--strict",action="store_true")
    a=p.parse_args(); result=audit(load_rows(a.input))
    rendered=json.dumps(result,ensure_ascii=False,indent=2)
    if a.output: Path(a.output).write_text(rendered+"\n",encoding="utf-8")
    print(rendered)
    if a.strict and not result["strict_pit_ready"]: raise SystemExit(2)
if __name__=="__main__": main()
