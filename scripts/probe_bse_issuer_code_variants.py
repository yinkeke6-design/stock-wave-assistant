#!/usr/bin/env python3
"""Probe BSE official issuer roster status filters for historical delisted codes."""
from __future__ import annotations
import argparse, hashlib, json
from pathlib import Path
import requests

URL="https://www.bse.cn/nqxxController/nqxxCnzq.do"
LANDING="https://www.bse.cn/nq/listedcompany.html"
VARIANTS=("0","1","2")\nUNSUPPORTED_VARIANTS=("3","4","5")
HEADERS={"User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36","Referer":LANDING,"Content-Type":"application/x-www-form-urlencoded; charset=UTF-8"}

def sha256(raw:bytes)->str:return hashlib.sha256(raw).hexdigest()

def parse_roster(raw:bytes)->tuple[list[dict],int|None]:
    text=raw.decode("utf-8","replace")
    start=text.find("[");end=text.rfind("]")
    if start<0 or end<start:raise ValueError(f"BSE roster response has no JSON array: {text[:300]!r}")
    payload=json.loads(text[start:end+1])
    if not isinstance(payload,list) or not payload or not isinstance(payload[0],dict):raise ValueError("BSE roster response has no page object")
    page=payload[0]
    rows=page.get("content") or []
    if not isinstance(rows,list):raise ValueError("BSE roster content is not a list")
    total=page.get("totalPages")
    return [r for r in rows if isinstance(r,dict)],int(total) if total is not None else None

def fetch(session:requests.Session,code:str,variant:str)->bytes:
    data=[("page","0"),("typejb","T"),("xxfcbj[]",variant),("xxzqdm",code),("sortfield","xxzqdm"),("sorttype","asc")]
    response=session.post(URL,data=data,headers=HEADERS,timeout=25,allow_redirects=False)
    if response.status_code in (301,302,307,308):
        session.get(LANDING,headers=HEADERS,timeout=20).raise_for_status()
        response=session.post(URL,data=data,headers=HEADERS,timeout=25,allow_redirects=False)
    response.raise_for_status()
    return response.content

def collect(output:Path,candidate_codes:list[str],page_fetcher=None)->dict:
    output.mkdir(parents=True,exist_ok=True)
    session=requests.Session();session.headers.update(HEADERS)
    codes=list(dict.fromkeys(c for c in candidate_codes if len(c)==6 and c.isdigit()))
    attempts=[];matches=[];errors=[]
    for code in codes:
        for variant in VARIANTS:
            try:
                raw=page_fetcher(code,variant) if page_fetcher else fetch(session,code,variant)
                rows,total=parse_roster(raw)
                raw_path=output/f"{code}-xxfcbj-{variant}.json"
                raw_path.write_bytes(raw)
                attempt={"code":code,"xxfcbj":variant,"rows":len(rows),"reported_total_pages":total,"sha256":sha256(raw),"raw_path":raw_path.name,"query_complete":total is not None and total<=1}
                attempts.append(attempt)
                for row in rows:
                    match={
                        "candidate_code":code,"xxfcbj":variant,
                        "security_code":str(row.get("xxzqdm") or ""),
                        "security_name":str(row.get("xxzqjc") or ""),
                        "ipoDate":str(row.get("fxssrq") or "") or None,
                        "ipoDate_verified":bool(row.get("fxssrq")),
                        "industry":row.get("xxhyzl"),"region":row.get("xxssdq"),
                        "source_url":URL,"source_payload_sha256":sha256(raw),
                    }
                    matches.append(match)
            except Exception as exc:
                errors.append({"code":code,"xxfcbj":variant,"error":f"{type(exc).__name__}: {exc}"})
    jsonl="".join(json.dumps(x,ensure_ascii=False,sort_keys=True)+"\n" for x in matches).encode()
    (output/"bse_issuer_code_variant_matches.jsonl").write_bytes(jsonl)
    report={
        "schema":"longxing.bse-issuer-code-variant-probe.v1","source":"BSE official current issuer roster endpoint",
        "source_url":URL,"candidate_codes":codes,"variants_tested":list(VARIANTS),"unsupported_variants":list(UNSUPPORTED_VARIANTS),"unsupported_variant_note":"Values 3-5 returned invalid/non-page responses in the prior live probe and are excluded from pagination completeness checks.",
        "attempts":attempts,"matches":matches,"errors":errors,
        "candidate_codes_with_roster_row":sorted({x["candidate_code"] for x in matches}),
        "candidate_codes_without_roster_row":sorted(set(codes)-{x["candidate_code"] for x in matches}),
        "pagination_complete":len(attempts)==len(codes)*len(VARIANTS) and all(a["query_complete"] for a in attempts) and not errors,
        "historical_identity_complete":False,
        "limitation":"Status-filter variants are exploratory. An empty response is not proof of no issuer history; any returned fxssrq requires independent verification as the first BSE listing date.",
        "output_jsonl":{"path":"bse_issuer_code_variant_matches.jsonl","rows":len(matches),"sha256":sha256(jsonl)},
    }
    (output/"bse_issuer_code_variant_manifest.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(report,ensure_ascii=False,indent=2))
    return report

def main():
    p=argparse.ArgumentParser();p.add_argument("--candidate-file",required=True);p.add_argument("--output",required=True);a=p.parse_args()
    codes=[str(json.loads(x).get("code") or "") for x in Path(a.candidate_file).read_text(encoding="utf-8").splitlines() if x.strip()]
    r=collect(Path(a.output),codes)
    return 0 if r["pagination_complete"] else 1

if __name__=="__main__":raise SystemExit(main())
