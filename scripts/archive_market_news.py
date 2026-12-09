#!/usr/bin/env python3
"""Capture current market news/policy/announcements before their API lookback windows expire."""
import argparse,datetime as dt,gzip,json,urllib.request
from pathlib import Path

ENDPOINTS=("news","policy","limitup")
UA="LongXingTianXia-ResearchArchive/1.0 (+https://stock-wave-assistant.pages.dev/)"

def fetch_json(url,timeout=30):
    req=urllib.request.Request(url,headers={"User-Agent":UA,"Accept":"application/json"})
    with urllib.request.urlopen(req,timeout=timeout) as response:
        if response.status!=200: raise RuntimeError(f"HTTP {response.status}")
        payload=json.loads(response.read().decode("utf-8"))
    if not isinstance(payload,dict): raise RuntimeError("response is not a JSON object")
    if payload.get("ok") is not True: raise RuntimeError(payload.get("error") or "API returned ok=false")
    if not isinstance(payload.get("items"),list): raise RuntimeError("response has no items array")
    return payload

def capture(base_url,output_path,now=None,latest_path=None):
    now=now or dt.datetime.now(dt.timezone.utc)
    snapshot_id=now.strftime("%Y-%m-%dT%H-%MZ")
    base_url=base_url.rstrip("/")
    result={"schema_version":1,"snapshot_id":snapshot_id,"captured_at_utc":now.isoformat(),
            "base_url":base_url,"sources":{}}
    success=0
    for endpoint in ENDPOINTS:
        url=base_url+"/api/"+endpoint
        try:
            payload=fetch_json(url)
            result["sources"][endpoint]={"ok":True,"count":len(payload["items"]),
                "updated_at":payload.get("updatedAt") or payload.get("date") or None,
                "payload":payload}
            success+=1
            print(f"[OK] {endpoint}: {len(payload['items'])} items",flush=True)
        except Exception as exc:
            result["sources"][endpoint]={"ok":False,"count":0,"error":str(exc),"payload":None}
            print(f"[ERROR] {endpoint}: {exc}",flush=True)
    limitup=result["sources"].get("limitup",{}).get("payload") or {}
    codes=[str(x.get("code","")).strip() for x in limitup.get("items",[]) if str(x.get("code","")).strip().isdigit()]
    codes=list(dict.fromkeys(codes))[:50]
    if codes:
        try:
            payload=fetch_json(base_url+"/api/announcements?codes="+",".join(codes))
            result["sources"]["announcements"]={"ok":True,"count":len(payload["items"]),
                "updated_at":payload.get("date"),"requested_codes":len(codes),"payload":payload}
            success+=1
            print(f"[OK] announcements: {len(payload['items'])} items for {len(codes)} limit-up codes",flush=True)
        except Exception as exc:
            result["sources"]["announcements"]={"ok":False,"count":0,"error":str(exc),"requested_codes":len(codes),"payload":None}
            print(f"[ERROR] announcements: {exc}",flush=True)
    else:
        result["sources"]["announcements"]={"ok":False,"count":0,"error":"No limit-up stock codes available","requested_codes":0,"payload":None}
    if success==0: raise SystemExit("All market information endpoints failed; no archive written")
    out=Path(output_path); out.parent.mkdir(parents=True,exist_ok=True)
    with gzip.open(out,"wt",encoding="utf-8") as f:
        json.dump(result,f,ensure_ascii=False,separators=(",",":"),allow_nan=False)
    latest=Path(latest_path) if latest_path else out.with_name("latest.json")
    latest.parent.mkdir(parents=True,exist_ok=True)
    latest.write_text(json.dumps({"schema_version":1,"snapshot_id":snapshot_id,
        "captured_at_utc":now.isoformat(),"sources":{k:{key:v.get(key) for key in ("ok","count","error","requested_codes") if key in v}
        for k,v in result["sources"].items()}},ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps({"snapshot_id":snapshot_id,"successful_sources":success,
        "counts":{k:v["count"] for k,v in result["sources"].items()},"output":str(out)},
        ensure_ascii=False,indent=2),flush=True)
    return result

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--base-url",default="https://stock-wave-assistant.pages.dev")
    p.add_argument("--output",default="market-news-output/market-news-snapshot.json.gz")
    p.add_argument("--latest",default="market-news-output/latest.json")
    a=p.parse_args()
    capture(a.base_url,a.output,latest_path=a.latest)

if __name__=="__main__": main()
