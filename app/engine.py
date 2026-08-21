from __future__ import annotations
import math, hashlib, re
from collections import defaultdict, deque
from .catalog import SKILLS, PREREQUISITES, ROLES, RESOURCES
from . import db
from .career_dynamic import rank_candidates, load_bootstrap
from .credibility import score_resource, provider_searches
from .retrieval import semantic_evidence, build_query
from .prerequisite import enrich_model, path_edges, edge_summary
from .policy import recommendation_policy, threshold

TARGETS={'working':.64,'strong':.76,'advanced':.86}
EVIDENCE_SEEDS={'none':None,'basic':.40,'some':.56,'strong':.76}

class SkillGraph:
    def __init__(self, skills: dict[str,dict], edges: list[dict]):
        self.skills=skills
        self.parents=defaultdict(dict); self.children=defaultdict(list)
        for e in edges:
            a=e['from']; b=e['to']; threshold=float(e.get('threshold',.58))
            if a in skills and b in skills and a!=b:
                self.parents[b][a]=threshold; self.children[a].append(b)
        self._validate()
    def _validate(self):
        indeg={n:0 for n in self.skills}
        for n in indeg: indeg[n]=sum(1 for p in self.parents.get(n,{}) if p in indeg)
        q=deque([n for n,d in indeg.items() if d==0]); seen=0
        while q:
            n=q.popleft(); seen+=1
            for c in self.children.get(n,[]):
                indeg[c]-=1
                if indeg[c]==0:q.append(c)
        if seen!=len(indeg): raise RuntimeError('Skill graph contains a cycle')
    def descendants(self,skill):
        out=set(); stack=[skill]
        while stack:
            s=stack.pop()
            for c in self.children.get(s,[]):
                if c not in out: out.add(c); stack.append(c)
        return out
    def closure(self,skills):
        out=set(skills); stack=list(skills)
        while stack:
            s=stack.pop()
            for p in self.parents.get(s,{}):
                if p not in out:out.add(p);stack.append(p)
        return out
    def topo(self,subset=None):
        subset=set(subset or self.skills); indeg={n:0 for n in subset}
        for n in subset: indeg[n]=sum(1 for p in self.parents.get(n,{}) if p in subset)
        q=deque(sorted(n for n,d in indeg.items() if d==0)); out=[]
        while q:
            n=q.popleft(); out.append(n)
            for c in sorted(self.children.get(n,[])):
                if c in indeg:
                    indeg[c]-=1
                    if indeg[c]==0:q.append(c)
        return out


def confidence(alpha:float,beta:float,count:int):
    evidence=1-math.exp(-count/4.8); concentration=min(1,(alpha+beta)/12)
    return round(max(.04,min(.98,evidence*.72+concentration*.28)),4)

def mastery_of(row):
    if not row:return 0.0
    return row['alpha']/(row['alpha']+row['beta'])

def seed_claim(user_id,skill,mastery):
    mastery=max(.02,min(.98,float(mastery))); strength=1.5
    a=1+mastery*strength;b=1+(1-mastery)*strength
    db.save_state(user_id,skill,a,b,1,confidence(a,b,1))

def apply_evidence(user_id,skill,score,weight=1.0):
    old=db.list_states(user_id).get(skill); a=(old or {}).get('alpha',1.0); b=(old or {}).get('beta',1.0); count=(old or {}).get('evidence_count',0)
    score=max(0,min(1,float(score)));weight=max(.1,min(3,float(weight)))
    a+=score*weight;b+=(1-score)*weight;count+=1
    conf=confidence(a,b,count);db.save_state(user_id,skill,a,b,count,conf)
    return {'skill':skill,'mastery':round(a/(a+b),4),'confidence':conf,'evidence_count':count}


def evidence_state(mastery:float,conf:float,target:float)->str:
    if conf<.22:return 'unverified'
    if mastery>=target and conf>=.42:return 'verified'
    if mastery>=target*.72:return 'developing'
    if mastery>.20:return 'building'
    return 'not_started'


_SKILL_ALIASES = {
    'data analytics': {'data analysis', 'analytics', 'business analytics'},
    'data science': {'data analysis', 'analytics', 'statistical analysis'},
    'programming fundamentals': {'coding fundamentals', 'computer programming', 'programming basics'},
    'machine learning': {'ml', 'predictive modeling', 'predictive analytics'},
    'artificial intelligence': {'ai', 'machine intelligence'},
    'web development': {'frontend development', 'front end development', 'full stack development'},
    'android development': {'mobile development', 'android programming', 'mobile app development'},
    'industrial automation': {'automation', 'plc', 'programmable logic controllers'},
    'electrical controls': {'control systems', 'industrial controls', 'electrical control systems'},
    'health sciences': {'healthcare', 'health care', 'medical science'},
    'gis': {'geographic information systems', 'geomatics', 'geospatial'},
    'cybersecurity': {'cyber security', 'information security', 'network security'},
}
_SKILL_STOP = {'and', 'the', 'for', 'with', 'of', 'to', 'in', 'using', 'fundamentals', 'basics', 'introduction'}


def _normal_skill(value: str) -> str:
    text = re.sub(r'[^a-z0-9+#.]+', ' ', str(value or '').lower()).strip()
    return re.sub(r'\s+', ' ', text)


def _canonical_skill(value: str) -> str:
    normal = _normal_skill(value)
    for canonical, aliases in _SKILL_ALIASES.items():
        if normal == canonical or normal in aliases:
            return canonical
    return normal


def skill_match_score(route_skill: str, catalog_skill: str) -> float:
    """Conservative lexical/alias matcher for dynamic AI skill labels.

    It expands catalog coverage without pretending unrelated adjacent skills are exact.
    Scores below .46 never qualify as course coverage.
    """
    a, b = _canonical_skill(route_skill), _canonical_skill(catalog_skill)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    if len(a) >= 4 and (a in b or b in a):
        return .86
    ta = {x for x in a.split() if x not in _SKILL_STOP}
    tb = {x for x in b.split() if x not in _SKILL_STOP}
    if not ta or not tb:
        return 0.0
    overlap = len(ta & tb)
    containment = overlap / max(1, min(len(ta), len(tb)))
    jaccard = overlap / len(ta | tb)
    score = .68 * containment + .32 * jaccard
    return round(score if score >= threshold('skill_match_min') else 0.0, 3)


def _seed_spec(role:str):
    targets=ROLES[role]['targets']; required=set(targets); stack=list(targets)
    parents=defaultdict(dict); children=defaultdict(list)
    for child,ps in PREREQUISITES.items():
        for p,t in ps.items(): parents[child][p]=t;children[p].append(child)
    while stack:
        s=stack.pop()
        for p in parents.get(s,{}):
            if p not in required: required.add(p); stack.append(p)
    skill_meta={}
    for s in required:
        matching=[r for r in RESOURCES if r['skill']==s]
        hours=[r['duration_hours'] for r in matching] or [2.0]
        skill_meta[s]={'name':s,'description':SKILLS.get(s,''),'target':targets.get(s,.58),'importance':3 if s in targets else 1,
                       'hours_low':round(min(hours)*.75,1),'hours_high':round(max(hours),1)}
    edges=[]
    for child,ps in PREREQUISITES.items():
        if child not in required:continue
        for p,t in ps.items():
            if p in required:edges.append({'from':p,'to':child,'threshold':t})
    g=SkillGraph(skill_meta,edges); ordered=g.topo(); cut=max(1,len(ordered)//3)
    milestones=[{'title':'Foundations','skills':ordered[:cut]},{'title':'Core capability','skills':ordered[cut:cut*2]},{'title':'Apply toward the goal','skills':ordered[cut*2:]}]
    enriched=enrich_model({'skills':[{'name':n} for n in skill_meta],'edges':edges})
    all_edges=enriched.get('edges',[])
    return {'goal_title':ROLES[role]['label'],'goal_summary':ROLES[role]['description'],'domain':ROLES[role]['label'],
            'skills':skill_meta,'edges':path_edges(all_edges),'all_edges':all_edges,'edge_summary':edge_summary(all_edges),
            'primary':set(targets),'milestones':milestones,'interests':[],'source':'catalog'}


def get_learning_spec(user_id:str):
    user=db.row_user(user_id)
    if not user:return None
    saved=db.get_learning_model(user_id)
    if saved and saved['model'].get('skills'):
        m=enrich_model(saved['model']); skill_meta={}
        for s in m.get('skills',[]):
            name=s['name']; skill_meta[name]={'name':name,'description':s.get('description',''),
                'target':TARGETS.get(s.get('target','strong'),.76),'importance':int(s.get('importance',2)),
                'hours_low':float(s.get('hours_low',2)),'hours_high':float(s.get('hours_high',4))}
        all_edges=[e for e in m.get('edges',[]) if e.get('from') in skill_meta and e.get('to') in skill_meta]
        edges=path_edges(all_edges)
        # AI models are all goal-relevant; importance >=2 is a primary target, else supporting prerequisite.
        primary={n for n,x in skill_meta.items() if x['importance']>=2} or set(skill_meta)
        milestones=m.get('milestones',[])
        if not milestones:
            ordered=SkillGraph(skill_meta,edges).topo(); cut=max(1,len(ordered)//3)
            milestones=[{'title':'Foundations','skills':ordered[:cut]},{'title':'Core capability','skills':ordered[cut:cut*2]},{'title':'Apply toward the goal','skills':ordered[cut*2:]}]
        return {'goal_title':saved['goal_title'],'goal_summary':saved['goal_text'],'domain':saved['domain'],'skills':skill_meta,
                'edges':edges,'all_edges':all_edges,'edge_summary':edge_summary(all_edges),'edge_policy':m.get('edge_policy','authored_or_verified_only'),
                'primary':primary,'milestones':milestones,'interests':m.get('interests',[]),'source':saved['source']}
    if user['goal'] in ROLES:
        spec=_seed_spec(user['goal'])
        if saved:
            spec['goal_summary']=saved['goal_text'] or spec['goal_summary']; spec['interests']=saved['model'].get('interests',[])
        return spec
    return None


def graph_for_user(user_id:str):
    spec=get_learning_spec(user_id)
    return SkillGraph(spec['skills'],spec['edges']) if spec else None


def custom_resources(spec:dict):
    out=[]
    for name,meta in spec['skills'].items():
        slug=hashlib.sha256(name.encode()).hexdigest()[:12]
        mid=max(.5,(meta['hours_low']+meta['hours_high'])/2)
        prereqs={e['from']:.58 for e in spec['edges'] if e['to']==name}
        interest = ', '.join(spec.get('interests',[])[:2])
        context = f' Use examples connected to {interest}.' if interest else ''
        out += [
          {'id':f'custom-{slug}-guided','title':f'{name} PathFinder Companion','skill':name,'type':'interactive','difficulty':2.2,'duration_hours':round(mid*.70,1),'quality':.82,'description':f"AI-generated companion learning for the specific {name} capability needed for {spec['goal_title']}. {meta['description']}{context}",'prerequisites':prereqs,'provider':'PathFinder','url':'','source_type':'pathfinder_generated','cost':'free','skills_taught':[name],'skills_required':list(prereqs),
           'objectives':[f'Explain the core ideas behind {name}',f'Apply {name} to a realistic scenario',f'Produce evidence that can be checked']},
          {'id':f'custom-{slug}-practice','title':f'{name} PathFinder Practice','skill':name,'type':'practice','difficulty':2.8,'duration_hours':round(mid*.42,1),'quality':.80,'description':f'AI-generated practice for {name} using short goal-relevant scenarios.','prerequisites':prereqs,'provider':'PathFinder','url':'','source_type':'pathfinder_generated','cost':'free','skills_taught':[name],'skills_required':list(prereqs),
           'objectives':[f'Practice the most important {name} decisions',f'Identify common mistakes']},
          {'id':f'custom-{slug}-project','title':f'{name} PathFinder Project','skill':name,'type':'project','difficulty':3.3,'duration_hours':round(mid,1),'quality':.84,'description':f'AI-generated project brief demonstrating {name} in the context of {spec["goal_title"]}.','prerequisites':prereqs,'provider':'PathFinder','url':'','source_type':'pathfinder_generated','cost':'free','skills_taught':[name],'skills_required':list(prereqs),
           'objectives':[f'Demonstrate {name} with a concrete output',f'Reflect on trade-offs and limitations']},
        ]
    return out


def resources_for_user(user_id:str):
    spec=get_learning_spec(user_id)
    if not spec:return []
    out=[];seen=set(); interests=spec.get('interests',[]); interest=', '.join(interests[:2])
    # Match dynamic route vocabulary to curated catalog vocabulary. Exact matches
    # remain strongest; conservative aliases/token overlap prevent arbitrary AI
    # labels from losing all external options.
    for r in RESOURCES:
        taught={str(x) for x in (r.get('skills_taught') or [r.get('skill')]) if x}
        scores={s:max((skill_match_score(s,t) for t in taught),default=0.0) for s in spec['skills']}
        matches=[s for s,v in scores.items() if v>=threshold('skill_match_min')]
        if not matches:continue
        matches.sort(key=lambda s:(scores[s],spec['skills'][s].get('importance',1)),reverse=True)
        x=dict(r);x['catalog_skill']=x.get('skill');x['skill']=matches[0]
        x['matched_route_skills']=matches;x['skill_match_scores']={s:scores[s] for s in matches}
        x['skill_match']=scores[matches[0]]
        if interest and x.get('type')=='project':
            x['description']=x['description'] + f' You can connect the application to {interest} where appropriate.'
        x['credibility']=score_resource(x);out.append(x);seen.add(x['id'])
    # PathFinder-generated companions remain available as an explicitly labelled fallback/alternative, never disguised as external courses.
    for x in custom_resources(spec):
        if x['id'] not in seen:
            x['credibility']=score_resource(x);out.append(x);seen.add(x['id'])
    return out


def resource_by_id(user_id:str,rid:str):
    return next((r for r in resources_for_user(user_id) if r['id']==rid),None)


def _feedback_profile(user_id: str):
    rows=db.feedback_rows(user_id)
    resources={r['id']:r for r in resources_for_user(user_id)}
    hard=easy=0; type_votes=defaultdict(lambda:[0,0])
    for f in rows:
        d=str(f.get('difficulty') or '').lower()
        if d in {'too_hard','hard'}: hard+=1
        if d in {'too_easy','easy'}: easy+=1
        r=resources.get(f.get('resource_id'))
        if r and f.get('useful') is not None:
            type_votes[r.get('type','interactive')][1]+=1
            type_votes[r.get('type','interactive')][0]+=1 if int(f.get('useful') or 0) else 0
    usefulness={k:(v[0]/v[1] if v[1] else .5) for k,v in type_votes.items()}
    return {'count':len(rows),'hard':hard,'easy':easy,'usefulness':usefulness}


def rank_resources(user_id,skill,states,prefs,weekly_hours,progress):
    mastery={s:mastery_of(r) for s,r in states.items()}; choices=[]
    ctx=db.get_learner_context(user_id); fb=_feedback_profile(user_id); spec=get_learning_spec(user_id) or {'skills':{},'goal_title':'','goal_summary':''}
    pace=ctx.get('pace_preference','steady'); session_minutes=max(15,int(ctx.get('preferred_session_minutes') or 45))
    query=build_query(spec,skill,ctx.get('learning_objectives') or [])
    shift=(-.35 if fb['hard']>fb['easy'] else .35 if fb['easy']>fb['hard'] else 0)
    shift += {'beginner':-.16,'intermediate':0,'advanced':.18,'mixed':0}.get(ctx.get('experience_level','mixed'),0)
    if pace=='accelerated': shift+=.22
    if pace=='deep': shift+=.08
    unresolved={s for s,m in (spec.get('skills') or {}).items() if evidence_state(mastery.get(s,0),(states.get(s) or {}).get('confidence',0),m.get('target',.76))!='verified'}
    for raw in resources_for_user(user_id):
        taught=set(raw.get('matched_route_skills') or raw.get('skills_taught') or [raw.get('skill')])
        if skill not in taught and raw.get('skill')!=skill:continue
        # Only block prerequisites that are part of this learner's route; unknown external requirements are surfaced in evidence instead of guessed away.
        if any(p in spec.get('skills',{}) and mastery.get(p,0)<thr for p,thr in raw.get('prerequisites',{}).items()):continue
        r=dict(raw);m=mastery.get(skill,0); desired=1.5+m*2.4+shift
        level_fit=max(0,1-abs(float(r.get('difficulty',2.5))-desired)/3.5)
        preference_fit=1.0 if r.get('type') in prefs else .64
        if pace=='deep' and r.get('type')=='project': preference_fit=min(1.0,preference_fit+.08)
        if pace=='accelerated' and r.get('type') in {'interactive','practice'}: preference_fit=min(1.0,preference_fit+.08)
        time_fit=1 if float(r.get('duration_hours',2))<=weekly_hours else max(.35,weekly_hours/max(float(r.get('duration_hours',2)),.1))
        chunks=max(1,math.ceil(float(r.get('duration_hours',2))*60/session_minutes));session_fit=1.0 if chunks<=3 else max(.55,1-(chunks-3)*.07)
        useful=fb['usefulness'].get(r.get('type','interactive'),.5);feedback_fit=.82+useful*.18
        covered=taught & unresolved
        match_scores=raw.get('skill_match_scores') or {}
        primary_match=float(match_scores.get(skill,1.0 if skill in taught else .6))
        coverage=min(1.0,primary_match+.10*max(0,len(covered)-1))
        semantic_row=semantic_evidence(r,query);semantic=semantic_row['score']
        cred=score_resource(r); quality=max(0,min(1,float(r.get('quality',.75))))
        # Glass-box score: every component is returned to the UI/API.
        components={'coverage':coverage,'level_fit':level_fit,'preference_fit':preference_fit,'quality':quality,
                    'semantic_similarity':semantic,'credibility':cred['score'],'time_fit':time_fit,'session_fit':session_fit,'feedback_fit':feedback_fit}
        policy=recommendation_policy();weights=policy['rank_weights']
        score=sum(weights[name]*value for name,value in components.items())
        done=float(policy.get('completed_resource_multiplier',.18)) if progress.get(r['id'],{}).get('status')=='completed' else 1.0;score*=done
        reason=[]
        if r.get('provider') and r.get('source_type')!='pathfinder_generated':reason.append(f"source-backed resource from {r['provider']}")
        else:reason.append('PathFinder-generated companion activity')
        if len(covered)>1:reason.append('covers '+', '.join(sorted(covered)[:3]))
        else:reason.append(f'covers the {skill} gap')
        if r.get('type') in prefs:reason.append(f"matches your {r['type']} preference")
        if semantic>=.25:reason.append('semantically matches your goal and current competency')
        reason.append(f"fits about {chunks} × {session_minutes}-min focus session{'s' if chunks!=1 else ''}")
        if fb['count']:reason.append('uses your previous resource feedback')
        r['credibility']=cred;r['recommendation_breakdown']={k:round(v,3) for k,v in components.items()};r['matched_skills']=sorted(covered);r['recommendation_score']=round(score,3)
        r['ml_evidence']=semantic_row['model'];r['ml_evidence']['signals']=semantic_row['signals']
        choices.append((score,r,'; '.join(reason)))
    choices.sort(key=lambda x:x[0],reverse=True)
    return choices


def recommend_resource(user_id,skill,states,prefs,weekly_hours,progress):
    choices=rank_resources(user_id,skill,states,prefs,weekly_hours,progress)
    if not choices:return None
    x=dict(choices[0][1]);x['recommendation_reason']=choices[0][2];x['recommendation_score']=round(choices[0][0],3)
    return x


def recommendation_bundle(user_id: str, skill: str|None=None):
    user=db.row_user(user_id);plan=build_plan(user_id)
    if not user or not plan:return None
    skill=skill or ((plan.get('next_action') or {}).get('skill'))
    if not skill:return {'skill':None,'items':[],'assessment':None}
    states=db.list_states(user_id);progress=db.progress_map(user_id)
    ranked=rank_resources(user_id,skill,states,user['preferred_formats'],user['weekly_hours'],progress)
    chosen=[];chosen_ids=set()
    def add(candidate):
        score,r,reason=candidate
        if r['id'] in chosen_ids:return
        x=dict(r);x['recommendation_reason']=reason;x['recommendation_score']=round(score,3);chosen.append(x);chosen_ids.add(r['id'])
    # Keep a complete learn → practice → build sequence. Then use the fourth
    # slot for the strongest source-backed alternative when it is not already present.
    for wanted in recommendation_policy().get('bundle_sequence',[]):
        candidate=next((row for row in ranked if row[1].get('type')==wanted),None)
        if candidate:add(candidate)
    minimum_external=threshold('external_credibility_min')
    external_candidate=next((row for row in ranked if row[1].get('source_type')!='pathfinder_generated' and (row[1].get('credibility') or {}).get('score',0)>=minimum_external),None)
    if external_candidate:add(external_candidate)
    for candidate in ranked:
        if len(chosen)>=4:break
        add(candidate)
    strong_external=next((x for x in chosen if x.get('source_type')!='pathfinder_generated' and (x.get('credibility') or {}).get('score',0)>=minimum_external),None)
    searches=provider_searches(skill)
    return {'skill':skill,'items':chosen,'strong_external_available':bool(strong_external),
            'provider_searches':searches,
            'selection_policy':'dynamic candidates ranked by coverage + level fit + preferences + quality + trained semantic similarity + credibility + time + feedback',
            'assessment':{'type':'assessment','title':f'{skill} AI skill check','skill':skill,'recommendation_reason':'Use after learning to create stronger evidence and let the planner adapt the route.'}}


def personal_pace_factor(user_id:str):
    """Adjust time estimates only after enough completed guided sessions exist.

    Focus time is noisy, so one session never changes the schedule and the adjustment
    is deliberately clamped to avoid false precision.
    """
    stats=db.learning_session_stats(user_id)
    ratios=[]
    for row in stats.get('recent',[]):
        if row.get('status')!='completed' or int(row.get('elapsed_seconds') or 0)<300:
            continue
        r=resource_by_id(user_id,row.get('resource_id'))
        if not r or not r.get('duration_hours'):continue
        ratios.append(int(row['elapsed_seconds'])/(float(r['duration_hours'])*3600))
    if len(ratios)<2:return 1.0
    ratios=sorted(ratios);mid=ratios[len(ratios)//2]
    return round(max(.72,min(1.28,mid)),2)


def learning_pattern_summary(user_id: str):
    stats=db.learning_session_stats(user_id);ctx=db.get_learner_context(user_id);rows=stats.get('recent',[])
    completed=[r for r in rows if r.get('status')=='completed' and int(r.get('elapsed_seconds') or 0)>0]
    mins=sorted(max(1,round(int(r.get('elapsed_seconds') or 0)/60)) for r in completed)
    typical=mins[len(mins)//2] if mins else int(ctx.get('preferred_session_minutes') or 45)
    pace=personal_pace_factor(user_id)
    observed='faster than estimates' if pace<.9 else 'slower/deeper than estimates' if pace>1.1 else 'close to estimates'
    return {'preferred_session_minutes':int(ctx.get('preferred_session_minutes') or 45),'typical_focus_minutes':typical,
            'pace_preference':ctx.get('pace_preference','steady'),'observed_pace_factor':pace,'observed_pace_label':observed,
            'completed_sessions':stats.get('completed_sessions',0),'feedback_signals':len(db.feedback_rows(user_id))}


def milestone_progress(user_id: str, plan: dict|None=None):
    plan=plan or build_plan(user_id);spec=get_learning_spec(user_id);states=db.list_states(user_id)
    if not plan or not spec:return []
    out=[]
    for m in plan.get('milestones',[]):
        skills=[x for x in m.get('skills',[]) if x in spec['skills']];verified=developing=0
        for skill in skills:
            meta=spec['skills'][skill];row=states.get(skill);st=evidence_state(mastery_of(row),(row or {}).get('confidence',0),meta['target'])
            verified+=st=='verified';developing+=st in {'developing','building'}
        total=max(1,len(skills));progress=(verified+.5*developing)/total
        out.append({'title':m.get('title','Milestone'),'skills':skills,'verified':verified,'developing':developing,'total':len(skills),'progress':round(progress,3),'complete':bool(skills) and verified==len(skills)})
    return out


def build_plan(user_id:str):
    user=db.row_user(user_id); spec=get_learning_spec(user_id)
    if not user or not spec:return None
    graph=SkillGraph(spec['skills'],spec['edges']); states=db.list_states(user_id); progress=db.progress_map(user_id); pace=personal_pace_factor(user_id)
    required=set(spec['skills']); order=graph.topo(required)
    current={s:mastery_of(states.get(s)) for s in required}; conf={s:(states.get(s) or {}).get('confidence',0) for s in required}
    items=[]
    for s in order:
        meta=spec['skills'][s]; target=meta['target']; state=evidence_state(current[s],conf[s],target)
        if state=='verified':continue
        blocked=[p for p,t in graph.parents.get(s,{}).items() if evidence_state(current.get(p,0),conf.get(p,0),spec['skills'][p]['target']) not in ('verified','developing') or current.get(p,0)<t]
        desc=graph.descendants(s)&required
        unlock=sum(spec['skills'][d]['importance'] for d in desc)
        # Product logic: uncertainty is verified before teaching; otherwise teach the earliest high-impact unblocked gap.
        if conf[s]<.22 and current[s]>.32:
            action='check'; reason='We have a claim or partial signal, but not enough evidence to decide whether you can safely skip this skill.'
        else:
            action='learn';
            reason=('This is a prerequisite blocking later goal skills.' if unlock>=5 else 'This is a direct competency needed for your goal.' if s in spec['primary'] else 'This foundation is required before the next part of your route.')
        res=None if action=='check' else recommend_resource(user_id,s,states,user['preferred_formats'],user['weekly_hours'],progress)
        items.append({'skill':s,'description':meta['description'],'target':round(target,3),'mastery':round(current[s],3),'confidence':round(conf[s],3),
                      'evidence_state':state,'blocked_by':blocked,'unlock_count':len(desc),'unlock_impact':unlock,'importance':meta['importance'],
                      'action_type':action,'reason':reason,'resource':res,'hours_low':meta['hours_low'],'hours_high':meta['hours_high']})
    frontier=[i for i in items if not i['blocked_by']]
    # Explainable priority: direct importance first, then downstream impact, then uncertain-but-skippable verification.
    def rank(i):
        check_bonus=3 if i['action_type']=='check' else 0
        return (i['importance']*4 + min(i['unlock_impact'],10) + check_bonus, -order.index(i['skill']))
    frontier.sort(key=rank,reverse=True)
    next_action=frontier[0] if frontier else (items[0] if items else None)

    verified=[];developing=[];unverified=[]
    for s in order:
        st=evidence_state(current[s],conf[s],spec['skills'][s]['target'])
        {'verified':verified,'developing':developing,'building':developing,'unverified':unverified,'not_started':unverified}[st].append(s)
    # Readiness is coarse and transparent: primary competencies verified=1, developing=.55, otherwise 0.
    scores=[]
    for s in spec['primary']:
        st=evidence_state(current.get(s,0),conf.get(s,0),spec['skills'][s]['target'])
        scores.append(1 if st=='verified' else .55 if st in ('developing','building') else 0)
    readiness=sum(scores)/max(1,len(scores))
    confidence_avg=sum(conf.get(s,0) for s in spec['primary'])/max(1,len(spec['primary']))

    # Honest time estimate: sum metadata ranges only for unresolved learn actions; checks use a 10-20 minute range.
    low=high=0.0
    for i in items:
        if i['action_type']=='check':low+=.17;high+=.33
        elif i['resource']:
            h=i['resource']['duration_hours']*pace;low+=max(.25,h*.85);high+=h*1.15
        else:low+=i['hours_low'];high+=i['hours_high']
    available=user['weekly_hours']*user['deadline_weeks']; midpoint=(low+high)/2
    weeks_low=low/max(user['weekly_hours'],.1);weeks_high=high/max(user['weekly_hours'],.1)

    # Weekly route: only first 8 unresolved actions, to reduce cognitive load.
    weeks=[];cur=[];used=0.;w=1
    for i in items[:8]:
        h=.25 if i['action_type']=='check' else ((i['resource']['duration_hours']*pace) if i['resource'] else ((i['hours_low']+i['hours_high'])/2)*pace)
        if cur and used+h>user['weekly_hours']:
            weeks.append({'week':w,'hours':round(used,1),'items':cur});w+=1;cur=[];used=0
        cur.append({'skill':i['skill'],'action_type':i['action_type'],'resource':i['resource'],'status':'current' if i is next_action else 'upcoming'});used+=h
    if cur:weeks.append({'week':w,'hours':round(used,1),'items':cur})

    return {'goal_title':spec['goal_title'],'goal_summary':spec['goal_summary'],'domain':spec['domain'],'source':spec['source'],
            'readiness':round(readiness,3),'confidence':round(confidence_avg,3),'verified_count':len(verified),'developing_count':len(developing),
            'unverified_count':len(unverified),'remaining_hours_low':round(low,1),'remaining_hours_high':round(high,1),
            'estimated_weeks_low':round(weeks_low,1),'estimated_weeks_high':round(weeks_high,1),
            'feasibility':{'available_hours':round(available,1),'required_midpoint':round(midpoint,1),'feasible':midpoint<=available},'pace_factor':pace,
            'items':items,'next_action':next_action,'weeks':weeks,'required_skills':order,'milestones':spec.get('milestones',[]),'interests':spec.get('interests',[]),
            'prerequisite_policy':spec.get('edge_policy','authored_or_verified_only'),'edge_summary':spec.get('edge_summary',{})}



def route_resource_set(user_id:str, plan:dict|None=None, limit:int=8):
    """Greedy weighted set-cover over unresolved route skills.

    This reduces redundant external course recommendations. It is intentionally inspectable:
    coverage value, resource recommendation score and duration are returned with each pick.
    """
    plan=plan or build_plan(user_id); user=db.row_user(user_id)
    if not plan or not user:return []
    states=db.list_states(user_id);progress=db.progress_map(user_id);spec=get_learning_spec(user_id) or {}
    uncovered={i['skill'] for i in plan.get('items',[]) if i.get('action_type')=='learn'}
    candidates={}
    for skill in list(uncovered):
        for score,r,reason in rank_resources(user_id,skill,states,user['preferred_formats'],user['weekly_hours'],progress)[:8]:
            x=candidates.setdefault(r['id'],{'resource':r,'scores':{},'reasons':{}})
            x['scores'][skill]=score;x['reasons'][skill]=reason
    chosen=[]
    while uncovered and candidates and len(chosen)<limit:
        best=None
        for rid,x in candidates.items():
            taught=set(x['resource'].get('matched_route_skills') or x['resource'].get('skills_taught') or [x['resource'].get('skill')]);covers=taught&uncovered
            if not covers:continue
            value=sum(float((spec.get('skills') or {}).get(s,{}).get('importance',1))*x['scores'].get(s,.35) for s in covers)
            duration=max(.25,float(x['resource'].get('duration_hours') or 1))
            ratio=value/math.sqrt(duration)
            key=(ratio, len(covers), x['resource'].get('credibility',{}).get('score',0))
            if best is None or key>best[0]:best=(key,rid,x,covers,value)
        if not best:break
        _,rid,x,covers,value=best
        r=dict(x['resource']);r['covers_route_skills']=sorted(covers);r['set_cover_value']=round(value,3);r['set_cover_ratio']=round(best[0][0],3)
        chosen.append(r);uncovered-=covers;candidates.pop(rid,None)
    return chosen

def graph_payload(user_id:str):
    spec=get_learning_spec(user_id);plan=build_plan(user_id)
    if not spec or not plan:return None
    graph=SkillGraph(spec['skills'],spec['edges']);states=db.list_states(user_id); next_skill=(plan['next_action'] or {}).get('skill')
    milestone_lookup={s:(i,m.get('title','Milestone')) for i,m in enumerate(spec.get('milestones',[]) or []) for s in m.get('skills',[])}
    nodes=[]
    for s in graph.topo():
        meta=spec['skills'][s];m=mastery_of(states.get(s));c=(states.get(s) or {}).get('confidence',0);st=evidence_state(m,c,meta['target'])
        milestone_index,milestone_title=milestone_lookup.get(s,(None,None))
        nodes.append({'id':s,'label':s,'description':meta['description'],'state':st,'mastery':round(m,3),'confidence':round(c,3),'target':meta['target'],
                      'status':'recommended' if s==next_skill else st,'parents':list(graph.parents.get(s,{})),'children':graph.children.get(s,[]),
                      'unlock_count':len(graph.descendants(s)),'importance':meta['importance'],
                      'milestone_index':milestone_index,'milestone':milestone_title})
    visible=spec.get('all_edges') or spec['edges']
    edges=[{'source':e['from'],'target':e['to'],'origin':e.get('origin','unknown'),'status':e.get('status','unknown'),
            'drives_path':bool(e.get('drives_path',True)),'confidence':e.get('confidence'),'rationale':e.get('rationale',''),
            'caveat':e.get('caveat',''),'learner_evidence':e.get('learner_evidence')} for e in visible]
    return {'nodes':nodes,'edges':edges,'next_skill':next_skill,'goal_title':spec['goal_title'],
            'prerequisite_policy':spec.get('edge_policy','authored_or_verified_only'),'edge_summary':spec.get('edge_summary',{})}


def dashboard(user_id:str):
    user=db.row_user(user_id);plan=build_plan(user_id)
    if not user or not plan:return None
    progress=db.progress_map(user_id); activity=db.get_activity(user_id,6)
    next_action=plan['next_action']; this_week=(plan['weeks'][0]['items'] if plan['weeks'] else [])[:3]
    return {'profile':user,'goal':{'title':plan['goal_title'],'summary':plan['goal_summary'],'source':plan['source'],'interests':plan.get('interests',[])},
            'summary':{'readiness':plan['readiness'],'confidence':plan['confidence'],'verified':plan['verified_count'],'developing':plan['developing_count'],
                       'unverified':plan['unverified_count'],'hours_low':plan['remaining_hours_low'],'hours_high':plan['remaining_hours_high'],
                       'weeks_low':plan['estimated_weeks_low'],'weeks_high':plan['estimated_weeks_high'],'feasibility':plan['feasibility']},
            'next_action':next_action,'this_week':this_week,'activity':activity,
            'milestones':milestone_progress(user_id,plan),'learning_pattern':learning_pattern_summary(user_id),
            'recommendations':recommendation_bundle(user_id,(next_action or {}).get('skill')) if next_action else {'skill':None,'items':[],'assessment':None}}


def analytics(user_id:str):
    spec=get_learning_spec(user_id);plan=build_plan(user_id);states=db.list_states(user_id);progress=db.progress_map(user_id)
    if not spec or not plan:return None
    graph=SkillGraph(spec['skills'],spec['edges']);skills=[]
    for s in graph.topo():
        m=mastery_of(states.get(s));c=(states.get(s) or {}).get('confidence',0);meta=spec['skills'][s]
        skills.append({'skill':s,'state':evidence_state(m,c,meta['target']),'mastery':round(m,3),'confidence':round(c,3),'target':meta['target']})
    sessions=db.list_finished_sessions(user_id,100,ascending=True)
    assessments=[{'date':r['finished_at'],'mode':r['mode'],'score':round(r['correct']/max(1,r['answered']),3),'skill':r['target_skill']} for r in sessions]
    completed=sum(1 for p in progress.values() if p['status']=='completed')
    return {'readiness':plan['readiness'],'confidence':plan['confidence'],'verified':plan['verified_count'],'developing':plan['developing_count'],
            'unverified':plan['unverified_count'],'completed_resources':completed,'skills':skills,'assessments':assessments[-10:],'activity':db.get_activity(user_id,20),
            'milestones':milestone_progress(user_id,plan),'learning_pattern':learning_pattern_summary(user_id)}


def mentor_context(user_id:str):
    user=db.row_user(user_id); plan=build_plan(user_id)
    if not user or not plan:return None
    na=plan['next_action']
    active=db.active_learning_session(user_id)
    cp=db.get_career_profile(user_id)
    alternatives=[]
    if cp:
        live_claims=dict(cp.get('claimed_skills',{}))
        for skill,row in db.list_states(user_id).items(): live_claims[skill]=max(live_claims.get(skill,0),mastery_of(row))
        cprof={'claimed_skills':live_claims,'interests':cp.get('interests',[]),'work_preferences':cp.get('work_preferences',[]),'goals':cp.get('goals',[]),'weekly_hours':user['weekly_hours'],'deadline_weeks':user['deadline_weeks']}
        alternatives=[{'career':x['label'],'fit':x['fit_label'],'transition_hours':[x['transition_hours_low'],x['transition_hours_high']]} for x in rank_candidates(cprof,load_bootstrap(),5)][:3]
    return {'goal':plan['goal_title'],'weekly_hours':user['weekly_hours'],'deadline_weeks':user['deadline_weeks'],'career_alternatives':alternatives,
            'readiness_state':{'verified':plan['verified_count'],'developing':plan['developing_count'],'unverified':plan['unverified_count']},
            'time_estimate_hours':[plan['remaining_hours_low'],plan['remaining_hours_high']],'observed_pace_factor':plan.get('pace_factor',1.0),
            'interests':plan.get('interests',[]),'next_action':None if not na else {k:na.get(k) for k in ('skill','action_type','reason','evidence_state','blocked_by','unlock_count')},
            'active_learning_session':None if not active else {'skill':active['skill'],'phase':active['phase'],'focus_minutes':round((active['elapsed_seconds'] or 0)/60)},
            'upcoming_skills':[x['skill'] for x in plan['items'][:6]]}


def mentor_reply(user_id:str,message:str):
    plan=build_plan(user_id)
    if not plan:return None
    na=plan['next_action']; low=message.lower()
    if not na:return 'Your current route has no unresolved competency requirements. The next useful step is an integrated capstone or external validation.'
    if any(x in low for x in ('career','alternative','switch','other path')):
        ctx=mentor_context(user_id); alts=(ctx or {}).get('career_alternatives',[])
        if alts:
            summary='; '.join(f"{x['career']} ({x['fit']}, about {x['transition_hours'][0]}–{x['transition_hours'][1]}h of missing learning)" for x in alts)
            return f"Your selected direction is {plan['goal_title']}. Nearby alternatives from the same profile are {summary}. Open Compare to inspect what transfers and what changes."
    if 'why' in low:return f"{na['skill']} is next because {na['reason']} It currently unlocks {na['unlock_count']} downstream skills."
    if any(x in low for x in ('time','deadline','finish','hours')):
        return f"The current route is estimated at about {plan['remaining_hours_low']}–{plan['remaining_hours_high']} hours. At your current weekly budget that is roughly {plan['estimated_weeks_low']}–{plan['estimated_weeks_high']} weeks."
    if any(x in low for x in ('skip','already know')):
        return f"If you already know {na['skill']}, use a check-in instead of repeating content. Verified evidence can remove it from the route automatically."
    if any(x in low for x in ('next','today','focus')):
        return f"Your clearest next move is {na['skill']}. " + ('Take a short check-in so the planner can decide whether you can skip it.' if na['action_type']=='check' else f"{na['reason']}")
    return f"Your route is currently centered on {na['skill']}. Ask why it is next, whether you can skip it, what to do today, or whether your timeline is realistic."


def learning_pack(user_id: str, resource: dict):
    """Build a compact guided learning workflow from the resource + learner context.

    This is intentionally deterministic: the live AI mentor may explain or generate examples,
    but completing the workflow itself never depends on a model call.
    """
    spec=get_learning_spec(user_id) or {}
    skill=resource['skill']
    meta=(spec.get('skills') or {}).get(skill,{})
    interests=spec.get('interests') or []
    context=interests[0] if interests else 'a realistic problem you care about'
    desc=meta.get('description') or SKILLS.get(skill) or resource.get('description','')
    graph=graph_for_user(user_id) if spec else None
    prereqs=list((graph.parents.get(skill,{}) if graph else {}).keys())
    downstream=sorted(list(graph.descendants(skill)))[:5] if graph else []
    rtype=resource.get('type','interactive')

    if rtype=='project':
        practice=f"Build a small artifact that uses {skill} in the context of {context}. Define the input, the decision you are making, and how you will verify the result."
        deliverable=f"A working mini-project plus a 3–5 sentence explanation of where {skill} affected your design."
    elif rtype=='practice':
        practice=f"Solve three progressively harder examples using {skill}. For the last one, connect it to {context} and explain why your approach works."
        deliverable=f"Three worked examples and one short error-analysis note."
    else:
        practice=f"Use {skill} on one concrete example related to {context}. Change one assumption and predict how the outcome should change before checking it."
        deliverable=f"A worked example and a short explanation in your own words."

    objectives=[
        f"Explain the core idea of {skill} without copying a definition.",
        f"Apply {skill} to a concrete scenario and justify the choice you made.",
        f"Recognize one common mistake or failure mode in {skill}.",
    ]
    return {
        'resource':resource,
        'skill':skill,
        'description':desc,
        'context':context,
        'prerequisites':prereqs,
        'downstream':downstream,
        'objectives':objectives,
        'phases':[
            {'id':'understand','label':'Understand','prompt':desc,'done_when':'You can restate the idea and why it matters.'},
            {'id':'practice','label':'Practice','prompt':practice,'done_when':deliverable},
            {'id':'explain','label':'Explain','prompt':f"Explain {skill} as if you were helping a teammate who understands the prerequisites but has not learned this skill yet.",'done_when':'Your explanation includes the idea, one example, and one common mistake.'},
            {'id':'verify','label':'Verify','prompt':f"Run a short check-in for {skill}. The check-in—not lesson completion—decides whether the route can mark this competency as verified.",'done_when':'Complete the check-in or save the session and return later.'},
        ],
        'estimated_minutes':max(15,round(float(resource.get('duration_hours',1))*60)),
    }
