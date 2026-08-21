#!/usr/bin/env python3
"""Mine aggregate A->B learner-order evidence from a permitted sequence dataset.

Input CSV requires a persistent learner/user id, timestamp and either skill or item id. If item
ids are used, pass --mapping JSON: {"item id":["Skill A",...]}. Raw rows never need to enter git.
"""
from __future__ import annotations
import argparse,csv,json
from collections import defaultdict
from datetime import datetime
from pathlib import Path

def parse_time(x):
    s=str(x or '').strip()
    try:return datetime.fromisoformat(s.replace('Z','+00:00')).timestamp()
    except:
        try:return float(s)
        except:return None

def main():
    ap=argparse.ArgumentParser();ap.add_argument('input');ap.add_argument('--source',required=True);ap.add_argument('--user-col',default='user_id');ap.add_argument('--time-col',default='timestamp');ap.add_argument('--skill-col',default='skill');ap.add_argument('--item-col',default='item_id');ap.add_argument('--mapping');ap.add_argument('--min-n',type=int,default=20);ap.add_argument('--output',required=True);args=ap.parse_args()
    mapping=json.loads(Path(args.mapping).read_text()) if args.mapping else {}
    first=defaultdict(dict)
    with open(args.input,encoding='utf-8-sig',newline='') as f:
        for r in csv.DictReader(f):
            uid=str(r.get(args.user_col) or '').strip();ts=parse_time(r.get(args.time_col))
            if not uid or ts is None:continue
            skills=[]
            direct=str(r.get(args.skill_col) or '').strip()
            if direct:skills=[direct]
            else:skills=mapping.get(str(r.get(args.item_col) or '').strip(),[])
            for skill in skills:
                if skill not in first[uid] or ts<first[uid][skill]:first[uid][skill]=ts
    pair=defaultdict(lambda:[0,0])
    for seq in first.values():
        items=list(seq.items())
        for i,(a,ta) in enumerate(items):
            for b,tb in items[i+1:]:
                if ta==tb:continue
                if ta<tb:pair[(a,b)][0]+=1
                else:pair[(a,b)][1]+=1
    edges=[]
    seen=set()
    for (a,b),(ab,ba) in pair.items():
        k=tuple(sorted((a,b)))
        if k in seen:continue
        seen.add(k);reverse=pair.get((b,a),[ba,ab]);ab=max(ab,reverse[1]);ba=max(ba,reverse[0]);n=ab+ba
        if n<args.min_n:continue
        if ab>=ba:fr,to,sup,rev=a,b,ab,ba
        else:fr,to,sup,rev=b,a,ba,ab
        edges.append({'from':fr,'to':to,'source':args.source,'support':sup,'reverse':rev,'n':n,'confidence':round(sup/n,4),
                      'caveat':'Observed sequence order is behavioral evidence, not proof that one skill is pedagogically required before another.'})
    Path(args.output).write_text(json.dumps({'source':args.source,'users':len(first),'edges':sorted(edges,key=lambda x:(-x['n'],x['from'],x['to']))},indent=2),encoding='utf-8')
    print(f'users={len(first)} evidence_edges={len(edges)} -> {args.output}')
if __name__=='__main__':main()
