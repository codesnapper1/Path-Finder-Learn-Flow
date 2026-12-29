"""Structural evaluation for Career PathFinder.

These checks validate engineering invariants only. They do not claim real-world
career-fit accuracy or improved learning outcomes.
"""
from __future__ import annotations
import argparse, json, random, shutil, sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from app import db
from app.engine import seed_claim, build_plan, apply_evidence, resources_for_user
from app.career_dynamic import statement_profile, rank_candidates, load_bootstrap, candidate_to_goal, validate_candidate

ap = argparse.ArgumentParser()
ap.add_argument('--temp-db', action='store_true', help='Run against an isolated temporary SQLite DB')
args = ap.parse_args()
_tmpdir = None
if args.temp_db:
    _tmpdir = Path(tempfile.mkdtemp(prefix='pf_eval_'))
    db.close_db()
    db.DB_PATH = _tmpdir / 'eval.db'

random.seed(42)
results={};uids=[]


def install_career(uid:str, career:dict, hours=6, weeks=24):
    career=validate_candidate(career,career.get('source','evaluation'))
    db.clear_user(uid)
    db.upsert_user(uid,'Eval','dynamic',hours,weeks,['interactive','project'])
    model=candidate_to_goal(career,[])
    db.save_learning_model(uid,career['label'],career['description'],career['family'],model,'eval-'+career['source'])
    return career

try:
    db.init_db(); violations=0; checked=0; backed=0; refs=0
    pool=load_bootstrap()
    if not pool: raise RuntimeError('Fallback career catalog is empty')

    # 60 profiles use data-loaded careers and the exact same dynamic planner path as normal users.
    for i in range(60):
        uid=f'eval-{i}';uids.append(uid);career=install_career(uid,pool[i%len(pool)],random.choice([4,6,8,10]),random.choice([10,16,24]))
        for meta in career['skills']:
            if random.random()<.38:seed_claim(uid,meta['name'],random.uniform(.2,.9))
        plan=build_plan(uid)
        if plan and plan['next_action']:
            checked+=1
            if plan['next_action']['blocked_by']:violations+=1
        valid_ids={r['id'] for r in resources_for_user(uid)}
        for item in (plan or {}).get('items',[]):
            if item.get('resource'):
                refs+=1
                if item['resource']['id'] in valid_ids:backed+=1
    results['synthetic_profiles']=60
    results['next_actions_checked']=checked
    results['prerequisite_violation_rate']=round(violations/max(1,checked),4)
    results['route_backed_resource_rate']=round(backed/max(1,refs),4)

    # Rerouting is tested on a completely dynamic career model, not a seeded demo role.
    uid='eval-adapt';uids.append(uid)
    career=validate_candidate({
        'label':'Applied Predictive Systems Specialist','family':'Applied AI','description':'Build and evaluate predictive systems.',
        'skills':[
            {'name':'Python Foundations','importance':1,'target':'strong','hours_low':2,'hours_high':4},
            {'name':'Probability Reasoning','importance':1,'target':'strong','hours_low':3,'hours_high':5},
            {'name':'Statistical Inference','importance':2,'target':'strong','hours_low':4,'hours_high':7},
            {'name':'Predictive Modeling','importance':3,'target':'strong','hours_low':5,'hours_high':9},
        ],'source':'evaluation',
    })
    install_career(uid,career,7,18)
    model=db.get_learning_model(uid)['model']
    edges=[{'from':'Probability Reasoning','to':'Statistical Inference'},{'from':'Statistical Inference','to':'Predictive Modeling'},{'from':'Python Foundations','to':'Predictive Modeling'}]
    model['edges']=edges
    # First confirm unverified novel edges remain display-only under authored_or_verified_only policy.
    db.save_learning_model(uid,career['label'],career['description'],career['family'],model,'eval-dynamic')
    from app.engine import get_learning_spec
    unverified_display_only = len(get_learning_spec(uid)['edges']) == 0
    # Then attach independent verifier acceptance so the verified DAG drives rerouting.
    model['edge_verification']=[{**e,'keep':True,'confidence':0.9,'rationale':'verified prerequisite for eval'} for e in edges]
    db.save_learning_model(uid,career['label'],career['description'],career['family'],model,'eval-dynamic')
    for s in ('Python Foundations','Probability Reasoning'):
        seed_claim(uid,s,.88)
        for _ in range(4):apply_evidence(uid,s,1,1.4)
    before=build_plan(uid)
    for _ in range(3):apply_evidence(uid,'Probability Reasoning',0,2.5)
    after=build_plan(uid)
    names=[x['skill'] for x in after['items']]
    results['adaptation_case']={
        'unverified_edges_stay_display_only':unverified_display_only,
        'prerequisite_precedes_dependent':names.index('Probability Reasoning')<names.index('Statistical Inference'),
        'next_after_failure':after['next_action']['skill'] if after['next_action'] else None,
        'route_changed':before['next_action']['skill']!=after['next_action']['skill'] if before['next_action'] and after['next_action'] else True,
    }

    # A role that does not exist in the fallback catalog must still run through the full planner.
    uid='eval-novel';uids.append(uid)
    novel=validate_candidate({
        'label':'Spatial Computing Engineer','family':'Spatial computing','description':'Build interactive spatial applications.',
        'skills':[
            {'name':'3D Interaction Fundamentals','importance':1,'hours_low':3,'hours_high':5},
            {'name':'Scene Graphs','importance':2,'hours_low':4,'hours_high':7},
            {'name':'Spatial UI Prototyping','importance':3,'hours_low':5,'hours_high':8},
        ],'source':'evaluation-novel'
    })
    install_career(uid,novel,5,16)
    novel_plan=build_plan(uid)
    results['novel_career_case']={
        'works':bool(novel_plan and novel_plan['next_action']),
        'goal_title':novel_plan['goal_title'],
        'resource_count':len(resources_for_user(uid)),
        'not_in_fallback_catalog':all(x['label']!=novel['label'] for x in pool),
    }

    # Career discovery benchmark: check broad intent-family behavior without fixing product logic to specific titles.
    benchmark=[
        ('analytics',statement_profile('I know Python and SQL and enjoy analytics and business decisions',interests=['data','business'],work=['analysis'],weekly_hours=6),{'Data','Product'}),
        ('interface',statement_profile('I know JavaScript and CSS and enjoy design and building web products',interests=['design','web'],work=['building','visual'],weekly_hours=6),{'Software','Product'}),
        ('systems',statement_profile('I know Python and Git and like automation backend systems reliability',interests=['automation','systems'],work=['systems','reliability'],weekly_hours=6),{'Infrastructure','Software','Data'}),
        ('security',statement_profile('I like security, systems and investigating technical weaknesses',interests=['security','systems'],work=['analysis'],weekly_hours=6),{'Security'}),
    ]
    hits=0;details=[]
    for name,profile,expected_families in benchmark:
        ranked=rank_candidates(profile,pool,5)
        top3=ranked[:3]
        hit=any(r.get('family') in expected_families for r in top3);hits+=int(hit)
        details.append({'case':name,'top3':[r['label'] for r in top3],'families':[r['family'] for r in top3],'expected_family_hit':hit})
    results['career_discovery_benchmark']={'cases':details,'top3_family_hit_rate':round(hits/len(benchmark),3)}
finally:
    for uid in uids:db.clear_user(uid)
    if _tmpdir is not None:
        db.close_db()
        shutil.rmtree(_tmpdir, ignore_errors=True)

out=Path(__file__).resolve().parent.parent/'evaluation_results.json'
out.write_text(json.dumps(results,indent=2),encoding='utf-8')
print(json.dumps(results,indent=2))
