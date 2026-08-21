from __future__ import annotations
from collections import defaultdict, deque
from .knowledge import prerequisite_edges, prerequisite_evidence, prerequisite_promotions
from .policy import threshold


def _key(a,b):return (str(a).strip().lower(),str(b).strip().lower())


def canonical_map():
    return {_key(e['from'],e['to']):dict(e) for e in prerequisite_edges()}


def evidence_map():
    out={}
    for e in prerequisite_evidence().get('edges',[]) or []:
        if e.get('from') and e.get('to'):out[_key(e['from'],e['to'])]=e
    return out


def promotion_map():
    out={}
    for e in prerequisite_promotions().get('promotions',[]) or []:
        if e.get('from') and e.get('to') and e.get('human_reviewed'):out[_key(e['from'],e['to'])]=e
    return out


def _acyclic(skills, edges):
    indeg={s:0 for s in skills};children=defaultdict(list)
    for e in edges:
        if not e.get('drives_path'):continue
        a,b=e.get('from'),e.get('to')
        if a in indeg and b in indeg and a!=b:
            indeg[b]+=1;children[a].append(b)
    q=deque([x for x,n in indeg.items() if n==0]);seen=0
    while q:
        n=q.popleft();seen+=1
        for c in children.get(n,[]):
            indeg[c]-=1
            if indeg[c]==0:q.append(c)
    return seen==len(indeg)


def enrich_model(model:dict, verifier_rows=None)->dict:
    """Attach provenance and only let trusted edges drive sequencing.

    Authored canonical edges drive paths. Strong external evidence can annotate them but never
    silently flip them. Novel edges drive only when explicitly human-promoted or independently
    AI-verified at the configured threshold.
    """
    m=dict(model or {}); skills=[str(x.get('name')) for x in (m.get('skills') or []) if x.get('name')]; skillset=set(skills)
    canon=canonical_map();evmap=evidence_map();prom=promotion_map()
    checks={_key(x.get('from'),x.get('to')):x for x in (verifier_rows or m.get('edge_verification') or []) if x.get('from') and x.get('to')}
    raw=[]
    # Canonical relations among selected skills are automatically available.
    for e in prerequisite_edges():
        if e['from'] in skillset and e['to'] in skillset:raw.append({'from':e['from'],'to':e['to'],'threshold':e.get('threshold',.58),'_origin':'canonical'})
    for e in m.get('edges',[]) or []:
        if e.get('from') in skillset and e.get('to') in skillset and e.get('from')!=e.get('to'):
            raw.append(dict(e))
    dedup={}
    for e in raw:
        a,b=e['from'],e['to'];k=_key(a,b);ce=canon.get(k);obs=evmap.get(k);pro=prom.get(k);check=checks.get(k)
        if ce:
            x=dict(ce);x.update({'from':a,'to':b,'threshold':float(ce.get('threshold',e.get('threshold',.58))),'origin':'authored','status':'canonical','drives_path':True})
            if obs:x['learner_evidence']=obs
        elif pro:
            x={'from':a,'to':b,'threshold':float(e.get('threshold',.58)),'origin':'mined','status':'human_promoted','drives_path':True,'confidence':pro.get('confidence'),'learner_evidence':obs or pro,'caveat':'Novel prerequisite promoted only after recorded human review.'}
        else:
            try:conf=float((check or {}).get('confidence') or 0)
            except:conf=0
            keep=bool((check or {}).get('keep')) and conf>=threshold('prerequisite_ai_verifier_min')
            x={'from':a,'to':b,'threshold':float(e.get('threshold',.58)),'origin':'ai_proposed','status':'ai_verified' if keep else 'ai_proposed_unverified','drives_path':keep,'confidence':round(conf,3) if conf else None,
               'rationale':str((check or {}).get('rationale') or e.get('rationale') or '')[:500],
               'caveat':'AI-proposed prerequisite. It affects sequencing only after an independent verification pass; otherwise it is display-only.'}
        dedup[k]=x
    edges=list(dedup.values())
    if not _acyclic(skillset,edges):
        # Safety fallback: disable non-canonical edges before ever accepting a cycle.
        for x in edges:
            if x.get('origin')!='authored':x['drives_path']=False;x['status']='disabled_cycle_guard'
    m['edges']=edges
    m['edge_policy']='authored_or_verified_only'
    return m


def path_edges(model_or_edges):
    edges=model_or_edges.get('edges',[]) if isinstance(model_or_edges,dict) else model_or_edges
    return [e for e in edges or [] if e.get('drives_path',True)]


def edge_summary(edges):
    out=defaultdict(int)
    for e in edges or []:out[str(e.get('status') or e.get('origin') or 'unknown')]+=1
    return dict(out)
