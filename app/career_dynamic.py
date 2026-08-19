from __future__ import annotations
import json, re, math, hashlib, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
BOOTSTRAP = ROOT / 'data' / 'career_catalog.json'


def slug(text: str) -> str:
    base = re.sub(r'[^a-z0-9]+','-',(text or '').lower()).strip('-') or 'career'
    return base[:48]


def _uniq(xs):
    out=[]
    for x in xs or []:
        x=str(x).strip()
        if x and x not in out: out.append(x)
    return out


def load_bootstrap() -> list[dict]:
    if not BOOTSTRAP.exists(): return []
    try:
        raw=json.loads(BOOTSTRAP.read_text(encoding='utf-8'))
        return [validate_candidate(x, source_default='offline-catalog') for x in raw if isinstance(x,dict)]
    except Exception:
        return []


def validate_candidate(raw: dict, source_default='dynamic') -> dict:
    label=str(raw.get('label') or raw.get('title') or '').strip()[:100]
    if not label: raise ValueError('career label missing')
    skills=[]
    incoming=raw.get('skills') or raw.get('competencies') or []
    if isinstance(incoming,dict): incoming=[{'name':k, **(v if isinstance(v,dict) else {})} for k,v in incoming.items()]
    for s in incoming[:18]:
        if isinstance(s,str): s={'name':s}
        name=str(s.get('name') or '').strip()[:80]
        if not name or any(x['name'].lower()==name.lower() for x in skills): continue
        target=str(s.get('target','strong'))
        if target not in {'working','strong','advanced'}: target='strong'
        lo=max(.25,min(30,float(s.get('hours_low',3))))
        hi=max(lo,min(60,float(s.get('hours_high',max(5,lo+2)))))
        skills.append({'name':name,'description':str(s.get('description') or f'Practical {name} capability for {label}.')[:300],
                       'target':target,'importance':max(1,min(3,int(s.get('importance',2)))),'hours_low':round(lo,1),'hours_high':round(hi,1)})
    if not skills: raise ValueError('career needs skills')
    source=str(raw.get('source') or source_default)
    uri=str(raw.get('source_uri') or raw.get('uri') or '')[:500]
    cid=str(raw.get('id') or '') or (source.split(':')[0]+'-'+slug(label)+'-'+hashlib.sha1((label+uri).encode()).hexdigest()[:7])
    return {'id':cid,'label':label,'family':str(raw.get('family') or 'Career path')[:80],
            'description':str(raw.get('description') or f'Career path focused on {label}.')[:600],
            'outputs':str(raw.get('outputs') or raw.get('description') or f'Applied work as a {label}.')[:400],
            'skills':skills,'interests':_uniq(raw.get('interests'))[:10],'work':_uniq(raw.get('work'))[:10],
            'goals':_uniq(raw.get('goals'))[:8],'source':source,'source_uri':uri}


def _extract_explicit_target(text: str):
    text=text or ''
    patterns=[
        r'\b(?:i\s+)?want\s+to\s+(?:become|be)\s+(?:an?\s+)?([^,.;\n]{2,80})',
        r'\b(?:my\s+goal\s+is\s+to\s+become|career\s+as)\s+(?:an?\s+)?([^,.;\n]{2,80})',
    ]
    for pat in patterns:
        m=re.search(pat,text,re.I)
        if m:
            target=re.split(r'\b(?:and|but|while|because|who|that)\b',m.group(1),maxsplit=1,flags=re.I)[0].strip(' .-')
            if target:
                low=text.lower()
                if re.search(r'\b(build|develop|code|software|app|tool|platform|api)\w*\b',low): mode='build_tools'
                elif re.search(r'\b(teach|educat|content|write|course|creator)\w*\b',low): mode='content'
                else: mode='direct_practice'
                return target,mode,.92
    low=text.lower()
    mode='explore'
    if re.search(r'\b(build|develop|code|software|app|tool|platform|api)\w*\b',low):mode='build_tools'
    elif re.search(r'\b(teach|educat|content|write|course|creator)\w*\b',low):mode='content'
    return '',mode,.25


def statement_profile(text:str, claimed=None, interests=None, work=None, goals=None, weekly_hours=None, deadline_weeks=None, ai_signals=None):
    low=(text or '').lower(); claims=dict(claimed or {})
    catalog_skills=[]
    for career in load_bootstrap():
        catalog_skills.extend(s.get('name','') for s in career.get('skills',[]))
    for skill in _uniq(catalog_skills):
        if re.search(r'(?<![a-z0-9])'+re.escape(skill.lower())+r'(?![a-z0-9])',low):
            claims.setdefault(skill,.58 if not any(w in low for w in ('basic','beginner','little')) else .4)
    for m in re.finditer(r'\b(?:know|use|used|worked with|experience with|skills? in)\s+([^.;]{2,100})', text or '', re.I):
        phrase=re.split(r'\b(?:and I|but I|because|while|want to|interested in)\b',m.group(1),maxsplit=1,flags=re.I)[0]
        for token in re.split(r',|\band\b|/',phrase,flags=re.I):
            token=token.strip(' .-')
            if 1 < len(token) <= 45 and len(token.split()) <= 5:
                claims.setdefault(token,.48)
    signals=ai_signals or {}
    if signals:claims.update(signals.get('claimed_skills') or {})
    ints=_uniq((interests or [])+signals.get('interests',[]))
    works=_uniq((work or [])+signals.get('work_preferences',[]))
    gs=_uniq((goals or [])+signals.get('goals',[]))
    explicit_target,intent_mode,intent_confidence=_extract_explicit_target(text)
    explicit_target=str(signals.get('explicit_target') or explicit_target or '').strip()[:100]
    target_domain=str(signals.get('target_domain') or '').strip()[:100]
    intent_mode=str(signals.get('intent_mode') or intent_mode or 'explore')
    try:intent_confidence=max(float(signals.get('intent_confidence',intent_confidence)),intent_confidence)
    except:intent_confidence=float(intent_confidence)
    return {'statement':text,'claimed_skills':claims,'interests':ints,'work_preferences':works,'goals':gs,
            'weekly_hours':float(weekly_hours or 6),'deadline_weeks':int(deadline_weeks or 24),
            'explicit_target':explicit_target,'target_domain':target_domain,'intent_mode':intent_mode,
            'intent_confidence':round(max(0,min(1,intent_confidence)),2)}

def _token_set(text:str):
    return {x for x in re.findall(r'[a-z0-9+#.]+',(text or '').lower()) if len(x)>1}


def _stem_token(t:str):
    t=re.sub(r'[^a-z0-9]','',t.lower())
    for suf in ('ologists','ologist','ology','ists','ist','ing','ers','er','ors','or','ics','ic','s'):
        if len(t)>7 and t.endswith(suf):
            t=t[:-len(suf)]
            break
    return t


def _soft_token_match(a:str,b:str):
    a=_stem_token(a);b=_stem_token(b)
    if not a or not b:return 0.0
    if a==b:return 1.0
    common=0
    for x,y in zip(a,b):
        if x!=y:break
        common+=1
    if common>=6:return min(1.0,common/max(6,min(len(a),len(b))))
    return 0.0


def _sim(a:str,b:str):
    A=_token_set(a);B=_token_set(b)
    if not A or not B:return 0.0
    exact=len(A&B)/max(1,len(A|B))
    soft=max((_soft_token_match(x,y) for x in A for y in B),default=0.0)
    return max(exact,soft*.75)


def _career_archetype(c:dict):
    txt=(' '.join([c.get('label',''),c.get('family',''),c.get('description',''),c.get('outputs','')])).lower()
    if re.search(r'\b(api|software|developer|engineer|application|tool|platform|programmer)\b',txt):return 'build_tools'
    if re.search(r'\b(content|writer|educator|teacher|trainer|course|media)\b',txt):return 'content'
    return 'direct_practice'


def _domain_relevance(profile:dict,c:dict):
    target=' '.join(x for x in [profile.get('explicit_target',''),profile.get('target_domain','')] if x).strip()
    if not target:return max(.15,_sim(profile.get('statement',''),c.get('label','')+' '+c.get('description','')))
    text=' '.join([c.get('label',''),c.get('family',''),c.get('description',''),c.get('outputs',''),' '.join(c.get('interests',[]))])
    label_rel=_sim(target,c.get('label',''))
    text_rel=_sim(target,text)
    return min(1.0,max(label_rel,text_rel))


def rank_candidates(profile:dict, candidates:list[dict], limit=10):
    claims=profile.get('claimed_skills') or {}; interests={x.lower() for x in profile.get('interests',[])}
    completed_courses=[str(x) for x in (profile.get('completed_courses') or []) if str(x).strip()]
    history_seed={'beginner':.34,'intermediate':.42,'advanced':.50,'mixed':.38}.get(profile.get('experience_level','mixed'),.38)
    work={x.lower() for x in profile.get('work_preferences',[])}; goals={x.lower() for x in profile.get('goals',[])}
    statement=profile.get('statement',''); weekly=max(.5,float(profile.get('weekly_hours') or 6))
    explicit=bool(profile.get('explicit_target')); intent_conf=float(profile.get('intent_confidence') or 0)
    desired_mode=profile.get('intent_mode') or 'explore'
    rows=[]
    for c in candidates:
        relevance=_domain_relevance(profile,c)
        # Career relevance is a gate, not a bonus. A short transition can never rescue an unrelated career.
        if explicit and intent_conf>=.7 and relevance<.22:
            continue
        vals=[]; overlap=[]; missing=[]; lo=hi=0.0
        for s in c['skills']:
            best=0.0
            for known,v in claims.items():
                if known.lower()==s['name'].lower(): best=max(best,float(v))
                else: best=max(best,float(v)*_sim(known,s['name']))
            # Completed-course titles are useful history, but they are intentionally weaker than verified skill evidence.
            for course in completed_courses:
                sim=_sim(course,s['name'])
                if sim>=.42: best=max(best,history_seed*min(1.0,sim+.18))
            vals.append(best)
            if best>=.45: overlap.append(s['name'])
            else: missing.append((s['importance'],s['name']))
            remaining=max(0,1-best)
            lo += s['hours_low']*remaining; hi += s['hours_high']*remaining
        skill_align=sum(vals)/max(1,len(vals))
        ci={x.lower() for x in c.get('interests',[])};cw={x.lower() for x in c.get('work',[])};cg={x.lower() for x in c.get('goals',[])}
        interest_align=(len(interests&ci)/max(1,len(interests|ci))) if interests and ci else 0
        work_align=(len(work&cw)/max(1,len(work|cw))) if work and cw else 0
        goal_align=(len(goals&cg)/max(1,len(goals|cg))) if goals and cg else 0
        semantic=max(_sim(statement,c['label']+' '+c['description']+' '+' '.join(c.get('interests',[]))),0)
        archetype=_career_archetype(c)
        if desired_mode=='explore':intent_match=.65
        elif archetype==desired_mode:intent_match=1.0
        elif desired_mode=='direct_practice' and archetype in {'content','build_tools'}:intent_match=.28
        else:intent_match=.45
        # Learning distance is deliberately small. First prove the career is relevant, then estimate effort.
        distance_score=1/(1+((lo+hi)/2)/80)
        fit=.30*relevance+.24*skill_align+.14*interest_align+.10*work_align+.07*goal_align+.08*semantic+.05*intent_match+.02*distance_score
        missing.sort(reverse=True)
        route_type='Direct match' if relevance>=.55 and intent_match>=.75 else 'Adjacent option' if relevance>=.30 else 'Explore'
        label='Strong match' if fit>=.58 else 'Promising' if fit>=.40 else 'Explore'
        row=dict(c);row.update({'score':round(fit,3),'fit_label':label,'route_type':route_type,'relevance_score':round(relevance,3),
            'components':{'career_relevance':round(relevance,3),'skill_alignment':round(skill_align,3),'interest_alignment':round(interest_align,3),'work_alignment':round(work_align,3),'goal_alignment':round(goal_align,3),'semantic_alignment':round(semantic,3),'intent_match':round(intent_match,3)},
            'overlap_skills':overlap[:6],'top_gaps':[x[1] for x in missing[:5]],'transition_hours_low':round(lo,1),'transition_hours_high':round(hi,1),
            'transition_weeks_low':round(lo/weekly,1),'transition_weeks_high':round(hi/weekly,1),
            'transition_label':'Shorter route' if hi<=60 else 'Moderate route' if hi<=140 else 'Longer route'})
        row['reasons']=[]
        if relevance>=.5:row['reasons'].append('Directly aligns with your stated career direction.')
        elif relevance>=.3:row['reasons'].append('Adjacent to your stated direction, not a replacement for it.')
        if overlap: row['reasons'].append('Reuses '+', '.join(overlap[:3])+'.')
        if completed_courses and overlap: row['reasons'].append('Your previous learning history contributed low-confidence overlap; PathFinder will still verify it.')
        if interests&ci: row['reasons'].append('Matches interests in '+', '.join(sorted(interests&ci)[:3])+'.')
        if work&cw: row['reasons'].append('Matches preferred work: '+', '.join(sorted(work&cw)[:3])+'.')
        if not row['reasons']: row['reasons'].append('Worth exploring; more evidence would improve confidence.')
        rows.append(row)
    priority={'Direct match':2,'Adjacent option':1,'Explore':0}
    rows.sort(key=lambda x:(priority.get(x['route_type'],0),x['score'],-x['transition_hours_high']),reverse=True)
    return rows[:limit]


class ESCOClient:
    base='https://ec.europa.eu/esco/api'
    def _json(self,url,timeout=2.25):
        req=urllib.request.Request(url,headers={'Accept':'application/json','Accept-Language':'en','User-Agent':'PathFinder-Hackathon/1.0'})
        with urllib.request.urlopen(req,timeout=timeout) as r:return json.loads(r.read().decode('utf-8'))
    def search(self,text:str,limit=12):
        if not text.strip():return []
        q=urllib.parse.urlencode({'text':text[:140],'language':'en','type':'occupation','limit':limit,'full':'false'})
        data=self._json(self.base+'/search?'+q)
        # ESCO search returns HAL fragments under _embedded; keep parser defensive across versions.
        embedded=data.get('_embedded') or {}
        items=[]
        for v in embedded.values():
            if isinstance(v,list):items.extend(v)
        if not items and isinstance(data.get('results'),list):items=data['results']
        out=[]
        for x in items[:limit]:
            label=x.get('preferredLabel') or x.get('title') or x.get('label') or x.get('_source',{}).get('preferredLabel')
            uri=x.get('uri') or x.get('_links',{}).get('self',{}).get('href','')
            if label: out.append({'label':str(label),'source':'esco','source_uri':str(uri),'description':str(x.get('description') or '')})
        return out
    def candidates(self,text:str,limit=6):
        """Resolve a small ESCO candidate set concurrently so taxonomy enrichment does not serialize network latency."""
        items=self.search(text,limit)
        if not items:return []
        out=[]
        with ThreadPoolExecutor(max_workers=min(4,len(items))) as ex:
            futs={ex.submit(self.to_candidate,item):item for item in items}
            for fut in as_completed(futs):
                try:
                    c=fut.result()
                    if c:out.append(c)
                except Exception:pass
        return out[:limit]

    def occupation(self,uri:str):
        if not uri:return None
        q=urllib.parse.urlencode({'uri':uri,'language':'en'})
        return self._json(self.base+'/resource/occupation?'+q)
    def to_candidate(self,item:dict):
        detail=self.occupation(item.get('source_uri','')) or {}
        label=detail.get('preferredLabel') or item['label'];desc=detail.get('description') or item.get('description') or ''
        links=detail.get('_links') or {}; skill_links=[]
        for rel,val in links.items():
            if 'skill' not in rel.lower():continue
            vals=val if isinstance(val,list) else [val]
            for v in vals:
                if isinstance(v,dict):skill_links.append(v)
        skills=[]
        for l in skill_links[:14]:
            name=l.get('title') or l.get('label') or l.get('preferredLabel')
            if name:skills.append({'name':name,'importance':3 if 'essential' in str(l).lower() else 2,'hours_low':3,'hours_high':8})
        if len(skills)<3:return None
        return validate_candidate({'label':label,'description':desc,'outputs':desc,'skills':skills,'source':'esco','source_uri':item.get('source_uri','')},'esco')


def candidate_to_goal(c:dict, interests=None):
    c=validate_candidate(c,c.get('source','career'))
    # Build a conservative DAG from importance / listed order: foundations feed later capabilities.
    names=[s['name'] for s in c['skills']]; edges=[]
    # Avoid inventing dense prerequisites; only add a shallow sequence between adjacent importance bands.
    foundations=[s['name'] for s in c['skills'] if s['importance']==1]
    core=[s['name'] for s in c['skills'] if s['importance']==2]
    advanced=[s['name'] for s in c['skills'] if s['importance']==3]
    for target in core[:5]:
        if foundations: edges.append({'from':foundations[0],'to':target})
    for target in advanced[:6]:
        if core: edges.append({'from':core[0],'to':target})
    # If source supplied explicit edges, prefer them.
    raw_edges=c.get('edges') or []
    if raw_edges: edges=[e for e in raw_edges if e.get('from') in names and e.get('to') in names and e.get('from')!=e.get('to')]
    chunk=max(1,(len(names)+2)//3)
    milestones=[]
    for i in range(0,len(names),chunk):milestones.append({'title':['Foundations','Role capability','Portfolio readiness','Advanced'][min(len(milestones),3)],'skills':names[i:i+chunk]})
    return {'goal_title':c['label'],'goal_summary':c['description'],'domain':c['family'],'skills':c['skills'],'edges':edges,'milestones':milestones,
            'interests':interests or [],'career_source':c['source'],'career_source_uri':c.get('source_uri',''),'career_id':c['id']}

esco=ESCOClient()
