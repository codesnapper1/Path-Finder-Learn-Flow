#!/usr/bin/env python3
from __future__ import annotations
import argparse,json,urllib.request,urllib.error
from datetime import datetime,timezone
from pathlib import Path

def check(url,timeout=8):
    req=urllib.request.Request(url,method='HEAD',headers={'User-Agent':'PathFinder-Catalog-Health/1.0'})
    try:
        with urllib.request.urlopen(req,timeout=timeout) as r:return {'ok':200<=r.status<400,'status':r.status,'final_url':r.geturl()}
    except urllib.error.HTTPError as e:
        if e.code in {403,405,429}:return {'ok':None,'status':e.code,'note':'Host blocks or rate-limits automated HEAD checks; manual/provider-specific verification required.'}
        return {'ok':False,'status':e.code}
    except Exception as e:return {'ok':False,'error':str(e)[:180]}

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--catalog',default='data/resource_catalog.json');ap.add_argument('--output',default='resource_link_report.json');args=ap.parse_args()
    rows=json.loads(Path(args.catalog).read_text());report=[]
    for r in rows:
        if not r.get('url'):continue
        report.append({'id':r.get('id'),'title':r.get('title'),'url':r['url'],**check(r['url'])})
    out={'checked_at':datetime.now(timezone.utc).isoformat(),'count':len(report),'ok':sum(x.get('ok') is True for x in report),'unverifiable':sum(x.get('ok') is None for x in report),'failed':sum(x.get('ok') is False for x in report),'resources':report}
    Path(args.output).write_text(json.dumps(out,indent=2),encoding='utf-8');print(json.dumps({k:v for k,v in out.items() if k!='resources'},indent=2))
if __name__=='__main__':main()
