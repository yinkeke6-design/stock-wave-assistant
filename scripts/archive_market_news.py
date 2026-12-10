#!/usr/bin/env python3
"""Capture current market news, policy, sector, flow and event data before API lookback windows expire."""
import argparse,datetime as dt,gzip,json,urllib.request
from pathlib import Path

ENDPOINTS={
    "news":"/api/news",
    "policy":"/api/policy",
    "limitup":"/api/limitup",
    "movers":"/api/market-movers",
    "boards_industry":"/api/boards?type=industry",
    "boards_concept":"/api/boards?type=concept",
    "flow":"/api/flow",
    "lhb":"/api/lhb",
    "survey":"/api/survey",
    "changes":"/api/changes"
}
UA="LongXingTianXia-ResearchArchive/1.0 (+https://stock-wave-assistant.pages.dev/)"

def payload_count(payload):
    if any(isinstance(payload.get(key),list) for key in ("advancers","decliners")):
        return len(payload.get("advancers",[]))+len(payload.get("decliners",[]))
    if isinstance(payload.get("items"),list) or isinstance(payload.get("downItems"),list):
        return len(payload.get("items",[]))+len(payload.get("downItems",[]))
    if isinstance(payload.get("themes"),list): return len(payload["themes"])
    return sum(len(payload.get(key,[])) for key in ("boards","stocks","institutions","departments")
               if isinstance(payload.get(key),list))

def fetch_json(url,timeout=30):
    req=urllib.request.Request(url,headers={"User-Agent":UA,"Accept":"application/json"})
    try:
        with urllib.request.urlopen(req,timeout=timeout) as response:
            if response.status!=200: raise RuntimeError(f"HTTP {response.status}")
            payload=json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body=exc.read().decode("utf-8","replace")[:500]
        raise RuntimeError(f"HTTP {exc.code}: {body}") from exc
    if not isinstance(payload,dict): raise RuntimeError("response is not a JSON object")
    if payload.get("ok") is not True: raise RuntimeError(payload.get("error") or "API returned ok=false")
    arrays=("items","boards","stocks","themes","institutions","departments","advancers","decliners")
    if not any(isinstance(payload.get(key),list) for key in arrays):
        raise RuntimeError("response has no recognized result arrays")
    return payload

def summarize_source(key,source):
    summary={name:source.get(name) for name in ("ok","count","error","requested_codes") if name in source}
    payload=source.get("payload") or {}
    if key=="movers":
        summary["advancers_count"]=len(payload.get("advancers",[]))
        summary["decliners_count"]=len(payload.get("decliners",[]))
    elif key=="limitup":
        summary["limit_up_count"]=len(payload.get("items",[]))
        summary["limit_down_count"]=len(payload.get("downItems",[]))
    elif key=="announcements":
        items=payload.get("items",[])
        summary["sentiment_counts"]={label:sum(1 for item in items if item.get("sentiment")==label)
                                     for label in ("positive","negative","mixed","unclear")}
        categories={}
        for item in items:
            category=item.get("eventCategory") or "其他待核实"
            categories[category]=categories.get(category,0)+1
        summary["event_category_counts"]=categories
    return summary

def announcement_sample_codes(limitup,movers):
    advancer_codes=[str(x.get("code","")).strip() for x in movers.get("advancers",[]) if str(x.get("code","")).strip().isdigit()]
    decliner_codes=[str(x.get("code","")).strip() for x in movers.get("decliners",[]) if str(x.get("code","")).strip().isdigit()]
    up_codes=[str(x.get("code","")).strip() for x in limitup.get("items",[]) if str(x.get("code","")).strip().isdigit()]
    down_codes=[str(x.get("code","")).strip() for x in limitup.get("downItems",[]) if str(x.get("code","")).strip().isdigit()]
    if advancer_codes or decliner_codes:
        return list(dict.fromkeys(advancer_codes[:20]+decliner_codes[:20]+up_codes[:5]+down_codes[:5]))[:50]
    return list(dict.fromkeys(up_codes[:25]+down_codes[:25]))[:50]

def capture(base_url,output_path,now=None,latest_path=None):
    now=now or dt.datetime.now(dt.timezone.utc)
    snapshot_id=now.strftime("%Y-%m-%dT%H-%MZ")
    base_url=base_url.rstrip("/")
    result={"schema_version":1,"snapshot_id":snapshot_id,"captured_at_utc":now.isoformat(),
            "base_url":base_url,"sources":{}}
    success=0
    for endpoint,path in ENDPOINTS.items():
        try:
            payload=fetch_json(base_url+path)
            result["sources"][endpoint]={"ok":True,"count":payload_count(payload),
                "updated_at":payload.get("updatedAt") or payload.get("date") or payload.get("month") or None,
                "payload":payload}
            success+=1
            print(f"[OK] {endpoint}: {payload_count(payload)} records",flush=True)
        except Exception as exc:
            result["sources"][endpoint]={"ok":False,"count":0,"error":str(exc),"payload":None}
            print(f"[ERROR] {endpoint}: {exc}",flush=True)
    limitup=result["sources"].get("limitup",{}).get("payload") or {}
    movers=result["sources"].get("movers",{}).get("payload") or {}
    codes=announcement_sample_codes(limitup,movers)
    if codes:
        try:
            payload=fetch_json(base_url+"/api/themes?codes="+",".join(codes)+"&offset=0&limit=15")
            result["sources"]["themes"]={"ok":True,"count":payload_count(payload),
                "updated_at":payload.get("updatedAt"),"requested_codes":len(codes),"payload":payload}
            success+=1
            print(f"[OK] themes: {payload_count(payload)} matched boards",flush=True)
        except Exception as exc:
            result["sources"]["themes"]={"ok":False,"count":0,"error":str(exc),"requested_codes":len(codes),"payload":None}
            print(f"[ERROR] themes: {exc}",flush=True)
        try:
            payload=fetch_json(base_url+"/api/announcements?codes="+",".join(codes))
            result["sources"]["announcements"]={"ok":True,"count":payload_count(payload),
                "updated_at":payload.get("date"),"requested_codes":len(codes),"payload":payload}
            success+=1
            print(f"[OK] announcements: {payload_count(payload)} records for {len(codes)} advancer/decliner/limit-up/down samples",flush=True)
        except Exception as exc:
            result["sources"]["announcements"]={"ok":False,"count":0,"error":str(exc),"requested_codes":len(codes),"payload":None}
            print(f"[ERROR] announcements: {exc}",flush=True)
    else:
        for key in ("themes","announcements"):
            result["sources"][key]={"ok":False,"count":0,"error":"No advancer/decliner or limit-up/down stock codes available","requested_codes":0,"payload":None}
    if success==0: raise SystemExit("All market information endpoints failed; no archive written")
    out=Path(output_path); out.parent.mkdir(parents=True,exist_ok=True)
    with gzip.open(out,"wt",encoding="utf-8") as f:
        json.dump(result,f,ensure_ascii=False,separators=(",",":"),allow_nan=False)
    latest=Path(latest_path) if latest_path else out.with_name("latest.json")
    latest.parent.mkdir(parents=True,exist_ok=True)
    latest.write_text(json.dumps({"schema_version":1,"snapshot_id":snapshot_id,
        "captured_at_utc":now.isoformat(),"sources":{k:summarize_source(k,v)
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
