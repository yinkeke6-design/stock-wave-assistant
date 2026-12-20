#!/usr/bin/env python3
"""PIT-only sensitivity sweep. Forward outcomes/pivots are evaluation-only."""
import argparse, json
from pathlib import Path

HORIZONS=(20,60,120)

def blockers(row,cfg):
    c=((row.get("unified_mainwave_observation") or {}).get("technical_context_asof") or {})
    r20,r60,pos=c.get("ret20_pct"),c.get("ret60_pct"),c.get("pos250_pct")
    ma20,ma60=c.get("ma20"),c.get("ma60")
    out=[]
    if all(isinstance(x,(int,float)) for x in (r20,r60,pos)) and r20>=cfg["ext_ret20"] and r60>=cfg["ext_ret60"] and pos>=cfg["ext_pos250"]:
        out.append("EXTENSION")
    if all(isinstance(x,(int,float)) for x in (ma20,ma60,r20,r60)) and ma20<ma60 and r20<=cfg["weak_ret20_max"] and r60>=cfg["weak_ret60_min"]:
        out.append("WEAK_TREND")
    return out

def clusters(rows,keep):
    hits=[i for i,x in enumerate(keep) if x]
    groups=[]
    for i in hits:
        if not groups or i-groups[-1][-1]>3: groups.append([i])
        else: groups[-1].append(i)
    return [{"first_date":rows[g[0]].get("date"),"last_date":rows[g[-1]].get("date"),"n_days":len(g),"idx":g[0]} for g in groups]

def path(closes,i,h):
    if i+h>=len(closes) or closes[i]<=0:return None
    entry=closes[i]; p=closes[i+1:i+h+1]; peak=p[0]; dd=0
    for v in p:
        if peak>0:dd=min(dd,(v/peak-1)*100)
        peak=max(peak,v)
    return {"return_pct":round((p[-1]/entry-1)*100,2),"mae_pct":round((min(p)/entry-1)*100,2),"path_dd_pct":round(dd,2)}

def scenario(rows,report,cfg):
    keep=[]; cooldown=0; blocked=0
    for row in rows:
        b=blockers(row,cfg); u=row.get("unified_mainwave_observation") or {}
        if b: blocked+=1; cooldown=max(cooldown,cfg["cooldown"])
        keep.append(u.get("candidate") is True and not b and cooldown==0)
        if cooldown: cooldown-=1
    cs=clusters(rows,keep); closes=[float(x.get("close") or 0) for x in rows]
    outcomes={}
    for h in HORIZONS:
        vals=[v for c in cs if (v:=path(closes,c["idx"],h)) is not None]
        rs=[v["return_pct"] for v in vals]
        outcomes[str(h)]={"n":len(vals),"positive":sum(x>0 for x in rs),"median_return_pct":round(sorted(rs)[len(rs)//2],2) if rs else None,"mae_le_minus20":sum(x["mae_pct"]<=-20 for x in vals),"worst_mae_pct":min((x["mae_pct"] for x in vals),default=None)}
    idx={str(x.get("date")):i for i,x in enumerate(rows)}; hits=[i for i,x in enumerate(keep) if x]
    labels=(report.get("daily_state_summary") or {}).get("price_verified_wave_candidates") or []
    covered=[]; 
    for lab in labels:
        a=idx.get(str(lab.get("anchor_date")))
        prior=[i for i in hits if a is not None and 0<=a-i<=60]
        if prior:covered.append(a-max(prior))
    return {"config":cfg,"candidate_days":sum(keep),"candidate_clusters":len(cs),"blocked_days":blocked,"retrospective_pivot_count":len(labels),"pivots_covered_with_prior_candidate_60s":len(covered),"median_lead_sessions":round(sorted(covered)[len(covered)//2],1) if covered else None,"forward_outcomes":outcomes,"clusters":[{k:v for k,v in c.items() if k!="idx"} for c in cs]}

def run(paths):
    configs=[]
    for r20,r60,pos in ((40,70,75),(50,80,80),(60,100,90)):
        for cd in (0,5,10,20):
            configs.append({"ext_ret20":r20,"ext_ret60":r60,"ext_pos250":pos,"weak_ret20_max":5,"weak_ret60_min":20,"cooldown":cd})
    for w20,w60 in ((0,20),(5,20),(10,30)):
        configs.append({"ext_ret20":50,"ext_ret60":80,"ext_pos250":80,"weak_ret20_max":w20,"weak_ret60_min":w60,"cooldown":10})
    results=[]
    for p in paths:
        report=json.loads(p.read_text(encoding="utf-8")); rows=report.get("daily_states") or []
        for cfg in configs:
            x=scenario(rows,report,cfg); x["window_sessions"]=report.get("driver_lookback_sessions"); results.append(x)
    return {"schema_version":"mainwave-guard-sensitivity-v1","research_only":True,"candidate_generation_modified":False,"scenario_count":len(results),"windows":[json.loads(p.read_text(encoding="utf-8")).get("driver_lookback_sessions") for p in paths],"scenarios":results,"methodology":{"selection":"PIT as-of fields and prior blocker/cooldown state only","forward_outcomes":"attached after candidate selection; descriptive close-to-close only","retrospective_pivots":"evaluation labels only; never used for candidate generation","limitations":"No next-open fills, fees, slippage, limit rules, sizing, or OOS profitability validation."}}

def main():
    p=argparse.ArgumentParser();p.add_argument("--input-dir",required=True);p.add_argument("--output",required=True);a=p.parse_args()
    files=sorted(Path(a.input_dir).glob("CHANGDIAN-FOUR-TYPE-REPLAY-*.json"))
    if len(files)!=3:raise SystemExit(f"expected 3 replay windows, got {len(files)}")
    out=run(files);Path(a.output).parent.mkdir(parents=True,exist_ok=True);Path(a.output).write_text(json.dumps(out,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"scenario_count":out["scenario_count"],"windows":out["windows"],"output":a.output}))
if __name__=="__main__":main()
