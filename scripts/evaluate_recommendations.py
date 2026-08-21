#!/usr/bin/env python3
from __future__ import annotations
import json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.catalog import RESOURCES
from app.retrieval import semantic_similarity
from app.knowledge import prerequisite_edges,prerequisite_evidence,knowledge_status

def main():
    gold=json.loads(Path('data/evaluation_gold.json').read_text()) if Path('data/evaluation_gold.json').exists() else []
    p1=p3=mrr=0.0
    for g in gold:
        rows=sorted(RESOURCES,key=lambda r:semantic_similarity(r,g['query']),reverse=True);expected=set(g['expected_ids']);rank=next((i+1 for i,r in enumerate(rows) if r['id'] in expected),None)
        p1+=bool(rows and rows[0]['id'] in expected);p3+=bool(any(r['id'] in expected for r in rows[:3]));mrr+=(1/rank if rank else 0)
    n=max(1,len(gold));ev=prerequisite_evidence().get('edges',[]) or []
    result={'retrieval':{'cases':len(gold),'precision_at_1':round(p1/n,3),'hit_at_3':round(p3/n,3),'mrr':round(mrr/n,3)},
            'knowledge':knowledge_status(),'prerequisite_evidence':{'records':len(ev),'note':'No learner-sequence quality claim is made when external evidence has not been imported.'}}
    Path('evaluation_v7.json').write_text(json.dumps(result,indent=2),encoding='utf-8');print(json.dumps(result,indent=2))
if __name__=='__main__':main()
