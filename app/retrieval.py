from __future__ import annotations
import hashlib, json, math, re
from functools import lru_cache
from pathlib import Path
from .knowledge import DATA
from .ml_models import course_similarity

DIM = 384


def _tokens(text: str):
    text=(text or '').lower()
    words=re.findall(r'[a-z0-9+#.]{2,}', text)
    grams=[]
    compact=re.sub(r'\s+',' ',text)
    for w in words:
        if len(w)>=4:
            grams.extend(w[i:i+3] for i in range(len(w)-2))
    return words + grams


def hashed_embedding(text: str, dim: int = DIM) -> list[float]:
    v=[0.0]*dim
    for tok in _tokens(text):
        h=hashlib.blake2b(tok.encode('utf-8'),digest_size=8).digest()
        n=int.from_bytes(h,'big'); idx=n%dim; sign=-1.0 if (n>>8)&1 else 1.0
        v[idx]+=sign
    norm=math.sqrt(sum(x*x for x in v)) or 1.0
    return [x/norm for x in v]


def cosine(a,b):
    if not a or not b:return 0.0
    return max(-1.0,min(1.0,sum(float(x)*float(y) for x,y in zip(a,b))))


def resource_text(r:dict)->str:
    return ' '.join([
        str(r.get('title') or ''), str(r.get('provider') or ''), str(r.get('description') or ''),
        ' '.join(r.get('skills_taught') or []), ' '.join(r.get('skills_required') or [])
    ])


@lru_cache(maxsize=1)
def _index():
    p=DATA/'resource_embeddings.json'
    try:
        raw=json.loads(p.read_text(encoding='utf-8'))
        return raw if isinstance(raw,dict) else {}
    except Exception:return {}


def semantic_evidence(resource:dict, query:str)->dict:
    idx=_index(); vecs=idx.get('vectors') or {}; rid=resource.get('id')
    q=hashed_embedding(query, int(idx.get('dimension') or DIM));rv=vecs.get(rid)
    fallback_dense=max(0.0,cosine(q,rv if rv else hashed_embedding(resource_text(resource),len(q))))
    trained=course_similarity(query,resource_text(resource))
    dense=float(trained.get('score') or 0.0) if trained.get('available') else fallback_dense
    qwords=set(re.findall(r'[a-z0-9+#.]{2,}',(query or '').lower()));rwords=set(re.findall(r'[a-z0-9+#.]{2,}',resource_text(resource).lower()))
    lexical=(len(qwords&rwords)/max(1,len(qwords))) if qwords else 0.0
    skill_bonus=0.0
    for s in resource.get('skills_taught') or []:
        st=set(re.findall(r'[a-z0-9+#.]{2,}',str(s).lower()))
        if st and st<=qwords:skill_bonus=max(skill_bonus,1.0)
    score=round(max(0.0,min(1.0,.66*dense+.22*lexical+.12*skill_bonus)),6)
    return {'score':score,'model':trained if trained.get('available') else {
        'available':False,'model_id':'deterministic-hashed-fallback','purpose':'deterministic semantic fallback'},
        'signals':{'dense':round(dense,6),'lexical':round(lexical,6),'skill_bonus':round(skill_bonus,6)}}


def semantic_similarity(resource:dict, query:str)->float:
    return semantic_evidence(resource,query)['score']


def build_query(spec:dict, skill:str, objectives=None)->str:
    meta=(spec.get('skills') or {}).get(skill,{})
    return ' '.join([
        str(spec.get('goal_title') or ''), str(spec.get('goal_summary') or ''), skill,
        str(meta.get('description') or ''), ' '.join(spec.get('interests') or []),
        ' '.join(objectives or [])
    ])


def reset_index(): _index.cache_clear()
