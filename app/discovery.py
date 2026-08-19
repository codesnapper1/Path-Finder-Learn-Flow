from __future__ import annotations
import json
from pathlib import Path

_PATH=Path(__file__).resolve().parent.parent/'data'/'discovery_questions.json'
DISCOVERY_QUESTIONS=json.loads(_PATH.read_text(encoding='utf-8')) if _PATH.exists() else []

def _uniq(items):
    out=[]
    for x in items or []:
        x=str(x).strip()
        if x and x not in out:out.append(x)
    return out

def apply_answers(profile:dict, answers:dict)->dict:
    out={k:(dict(v) if isinstance(v,dict) else list(v) if isinstance(v,list) else v) for k,v in profile.items()}
    out.setdefault('interests',[]);out.setdefault('work_preferences',[]);out.setdefault('goals',[])
    for q in DISCOVERY_QUESTIONS:
        choice=(answers or {}).get(q['id'])
        opt=next((o for o in q.get('options',[]) if o.get('id')==choice),None)
        if not opt:continue
        sig=opt.get('signals') or {}
        out['interests']=_uniq(out['interests']+sig.get('interests',[]))
        out['work_preferences']=_uniq(out['work_preferences']+sig.get('work',[]))
        out['goals']=_uniq(out['goals']+sig.get('goals',[]))
    return out
