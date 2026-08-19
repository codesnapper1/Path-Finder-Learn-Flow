from __future__ import annotations
import math, hashlib, re
from collections import defaultdict, deque
from .catalog import SKILLS, PREREQUISITES, ROLES, RESOURCES
from . import db
from .career_dynamic import rank_candidates, load_bootstrap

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
    return {'goal_title':ROLES[role]['label'],'goal_summary':ROLES[role]['description'],'domain':ROLES[role]['label'],
            'skills':skill_meta,'edges':edges,'primary':set(targets),'milestones':milestones,'interests':[],'source':'catalog'}


def get_learning_spec(user_id:str):
    user=db.row_user(user_id)
    if not user:return None
    saved=db.get_learning_model(user_id)
    if saved and saved['model'].get('skills'):
        m=saved['model']; skill_meta={}
        for s in m.get('skills',[]):
            name=s['name']; skill_meta[name]={'name':name,'description':s.get('description',''),
                'target':TARGETS.get(s.get('target','strong'),.76),'importance':int(s.get('importance',2)),
                'hours_low':float(s.get('hours_low',2)),'hours_high':float(s.get('hours_high',4))}
        edges=[{'from':e['from'],'to':e['to'],'threshold':.58} for e in m.get('edges',[]) if e.get('from') in skill_meta and e.get('to') in skill_meta]
        # AI models are all goal-relevant; importance >=2 is a primary target, else supporting prerequisite.
        primary={n for n,x in skill_meta.items() if x['importance']>=2} or set(skill_meta)
        milestones=m.get('milestones',[])
        if not milestones:
            ordered=SkillGraph(skill_meta,edges).topo(); cut=max(1,len(ordered)//3)
            milestones=[{'title':'Foundations','skills':ordered[:cut]},{'title':'Core capability','skills':ordered[cut:cut*2]},{'title':'Apply toward the goal','skills':ordered[cut*2:]}]
        return {'goal_title':saved['goal_title'],'goal_summary':saved['goal_text'],'domain':saved['domain'],'skills':skill_meta,
                'edges':edges,'primary':primary,'milestones':milestones,'interests':m.get('interests',[]),'source':saved['source']}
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
        slug=hashlib.sha1(name.encode()).hexdigest()[:10]
        mid=max(.5,(meta['hours_low']+meta['hours_high'])/2)
        prereqs={e['from']:.58 for e in spec['edges'] if e['to']==name}
        interest = ', '.join(spec.get('interests',[])[:2])
        context = f' Use examples connected to {interest}.' if interest else ''
        out += [
          {'id':f'custom-{slug}-guided','title':f'{name} Focus Lab','skill':name,'type':'interactive','difficulty':2.2,'duration_hours':round(mid*.70,1),'quality':.90,'description':f"Learn the specific {name} capability needed for {spec['goal_title']}. {meta['description']}{context}",'prerequisites':prereqs,
           'objectives':[f'Explain the core ideas behind {name}',f'Apply {name} to a realistic scenario',f'Produce evidence that can be checked']},
          {'id':f'custom-{slug}-practice','title':f'{name} Practice Check','skill':name,'type':'practice','difficulty':2.8,'duration_hours':round(mid*.42,1),'quality':.88,'description':f'Practice {name} using short goal-relevant scenarios.','prerequisites':prereqs,
           'objectives':[f'Practice the most important {name} decisions',f'Identify common mistakes']},
          {'id':f'custom-{slug}-project','title':f'{name} Applied Task','skill':name,'type':'project','difficulty':3.3,'duration_hours':round(mid,1),'quality':.94,'description':f'Create a small artifact demonstrating {name} in the context of {spec["goal_title"]}.','prerequisites':prereqs,
           'objectives':[f'Demonstrate {name} with a concrete output',f'Reflect on trade-offs and limitations']},
        ]
    return out


def resources_for_user(user_id:str):
    spec=get_learning_spec(user_id)
    if not spec:return []
    # Catalog models use curated catalog; custom models use deterministic internal activities.
    if spec['source'] in ('catalog','catalog-profile'):
        out=[]; interests=spec.get('interests',[]); interest=', '.join(interests[:2])
        for r in RESOURCES:
            if r['skill'] not in spec['skills']: continue
            x=dict(r)
            if interest and x['type']=='project':
                x['description']=x['description'] + f' Personalize the project around {interest} where appropriate.'
                x['objectives']=[f'Apply {x["skill"]} in a context connected to {interest}','Produce a concrete artifact','Explain the choices you made']
            out.append(x)
        return out
    return custom_resources(spec)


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
    ctx=db.get_learner_context(user_id); fb=_feedback_profile(user_id)
    pace=ctx.get('pace_preference','steady'); session_minutes=max(15,int(ctx.get('preferred_session_minutes') or 45))
    shift=(-.35 if fb['hard']>fb['easy'] else .35 if fb['easy']>fb['hard'] else 0)
    shift += {'beginner':-.16,'intermediate':0,'advanced':.18,'mixed':0}.get(ctx.get('experience_level','mixed'),0)
    if pace=='accelerated': shift+=.22
    if pace=='deep': shift+=.08
    for r in resources_for_user(user_id):
        if r['skill']!=skill:continue
        if any(mastery.get(p,0)<t for p,t in r.get('prerequisites',{}).items()):continue
        m=mastery.get(skill,0); desired=1.5+m*2.4+shift
        diff=max(0,1-abs(r['difficulty']-desired)/3.5)
        fmt=1 if r['type'] in prefs else .62
        if pace=='deep' and r['type']=='project': fmt=min(1.08,fmt+.08)
        if pace=='accelerated' and r['type'] in {'interactive','practice'}: fmt=min(1.08,fmt+.08)
        time=1 if r['duration_hours']<=weekly_hours else max(.35,weekly_hours/max(r['duration_hours'],.1))
        chunks=max(1,math.ceil(float(r['duration_hours'])*60/session_minutes))
        session_fit=1.0 if chunks<=3 else max(.58,1-(chunks-3)*.07)
        useful=fb['usefulness'].get(r['type'],.5)
        feedback_fit=.82+useful*.18
        done=.15 if progress.get(r['id'],{}).get('status')=='completed' else 1
        score=done*(.24*diff+.22*fmt+.16*time+.12*session_fit+.18*r.get('quality',.85)+.08*feedback_fit)
        reason=[]
        if r['type'] in prefs: reason.append(f"matches your {r['type']} preference")
        reason.append(f"fits your current {skill} evidence")
        reason.append(f"can be split into about {chunks} × {session_minutes}-min focus session{'s' if chunks!=1 else ''}")
        if fb['count']:
            reason.append('uses your previous resource feedback')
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
    chosen=[];seen=set()
    for score,r,reason in ranked:
        typ=r.get('type','interactive')
        if typ in seen:continue
        x=dict(r);x['recommendation_reason']=reason;x['recommendation_score']=round(score,3);chosen.append(x);seen.add(typ)
    order={'interactive':0,'reading':1,'video':1,'practice':2,'project':3}
    chosen.sort(key=lambda x:order.get(x.get('type'),4))
    return {'skill':skill,'items':chosen[:4],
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
            'items':items,'next_action':next_action,'weeks':weeks,'required_skills':order,'milestones':spec.get('milestones',[]),'interests':spec.get('interests',[])}


def graph_payload(user_id:str):
    spec=get_learning_spec(user_id);plan=build_plan(user_id)
    if not spec or not plan:return None
    graph=SkillGraph(spec['skills'],spec['edges']);states=db.list_states(user_id); next_skill=(plan['next_action'] or {}).get('skill')
    nodes=[]
    for s in graph.topo():
        meta=spec['skills'][s];m=mastery_of(states.get(s));c=(states.get(s) or {}).get('confidence',0);st=evidence_state(m,c,meta['target'])
        nodes.append({'id':s,'label':s,'description':meta['description'],'state':st,'mastery':round(m,3),'confidence':round(c,3),'target':meta['target'],
                      'status':'recommended' if s==next_skill else st,'parents':list(graph.parents.get(s,{})),'children':graph.children.get(s,[]),
                      'unlock_count':len(graph.descendants(s)),'importance':meta['importance']})
    edges=[{'source':e['from'],'target':e['to']} for e in spec['edges']]
    return {'nodes':nodes,'edges':edges,'next_skill':next_skill,'goal_title':spec['goal_title']}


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
