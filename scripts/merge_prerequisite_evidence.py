#!/usr/bin/env python3
from __future__ import annotations
import argparse,json
from pathlib import Path

def main():
    ap=argparse.ArgumentParser();ap.add_argument('inputs',nargs='+');ap.add_argument('--authored',default='data/prerequisite_edges.json');ap.add_argument('--output',default='data/prerequisite_evidence.json');ap.add_argument('--confirm',type=float,default=.70);ap.add_argument('--contradict',type=float,default=.85);ap.add_argument('--min-n',type=int,default=20);args=ap.parse_args()
    authored=json.loads(Path(args.authored).read_text());auth={(e['from'].lower(),e['to'].lower()):e for e in authored};sources={};pairs={}
    for f in args.inputs:
        raw=json.loads(Path(f).read_text());name=raw.get('source') or Path(f).stem;sources[name]={'file':str(f),'users':raw.get('users')}
        for e in raw.get('edges',[]):pairs.setdefault((e['from'].lower(),e['to'].lower()),[]).append(e)
    out=[]
    # Annotate authored edges; never rewrite them automatically.
    for e in authored:
        k=(e['from'].lower(),e['to'].lower());rk=(e['to'].lower(),e['from'].lower());obs=[]
        for x in pairs.get(k,[]):
            if x.get('n',0)>=args.min_n:obs.append(x)
        reverse=[]
        for x in pairs.get(rk,[]):
            if x.get('n',0)>=args.min_n:reverse.append(x)
        status='no-data'
        if any(float(x.get('confidence',0))>=args.confirm for x in obs):status='confirmed'
        if any(float(x.get('confidence',0))>=args.contradict for x in reverse):status='contradicted-in-review'
        out.append({'from':e['from'],'to':e['to'],'authored':True,'status':status,'sources':obs,'reverse_sources':reverse})
    # Novel candidates are evidence only until a human promotion file says otherwise.
    for k,rows in pairs.items():
        if k in auth or (k[1],k[0]) in auth:continue
        strong=[x for x in rows if x.get('n',0)>=max(args.min_n,50) and float(x.get('confidence',0))>=.85]
        if strong:out.append({'from':strong[0]['from'],'to':strong[0]['to'],'authored':False,'status':'candidate','sources':strong})
    Path(args.output).write_text(json.dumps({'sources':sources,'edges':out},indent=2),encoding='utf-8')
    print(f'merged {len(out)} evidence records -> {args.output}; novel candidates remain display-only until human promotion')
if __name__=='__main__':main()
