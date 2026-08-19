from app.career_dynamic import statement_profile, rank_candidates, load_bootstrap
from app.discovery import DISCOVERY_QUESTIONS, apply_answers
from app import db
from app.main import app
from fastapi.testclient import TestClient

client=TestClient(app)

def test_data_profile_prefers_data_routes():
    p=statement_profile('I know Python and SQL and I enjoy analytics and business decisions. I want a realistic transition.',weekly_hours=6,deadline_weeks=24,interests=['data','business'],work=['analysis'])
    rows=rank_candidates(p,load_bootstrap(),5)
    labels=[x['label'] for x in rows[:4]]
    assert any(x in labels for x in ('Data Analyst','Product Analyst','BI Analyst'))
    assert all(r['transition_hours_low'] <= r['transition_hours_high'] for r in rows)
    assert all(r['top_gaps'] for r in rows)

def test_discovery_questions_are_data_driven():
    assert len(DISCOVERY_QUESTIONS)>=3
    p=statement_profile('I like technology but I am not sure which path fits.',weekly_hours=5)
    q=DISCOVERY_QUESTIONS[0]
    updated=apply_answers(p,{q['id']:q['options'][0]['id']})
    assert updated!=p

def test_select_career_preserves_existing_evidence(tmp_path, monkeypatch):
    monkeypatch.setattr(db,'DB_PATH',tmp_path/'career.db')
    with TestClient(app) as c:
        uid='career-preserve'
        c.post('/api/demo/reset/'+uid)
        before=c.get('/api/profile/'+uid).json()['skills']['Python']['evidence_count']
        disc=c.post('/api/careers/discover',json={'statement':'I know Python and like backend systems','weekly_hours':6,'deadline_weeks':24,'use_ai':False}).json()
        prof=disc['profile']
        career=next(x for x in disc['recommendations'] if x['label']=='Backend Developer')
        r=c.post('/api/careers/select',json={'user_id':uid,'name':'Avery','career_id':career['id'],'career':career,'statement':'I know Python and like backend systems','profile':prof,'answers':{},'weekly_hours':6,'deadline_weeks':24,'preferred_formats':['project']})
        assert r.status_code==200
        after=c.get('/api/profile/'+uid).json()['skills']['Python']['evidence_count']
        assert after >= before
        assert c.get('/api/careers/'+uid+'/snapshot').json()['selected_role']==career['id']

def test_select_completely_dynamic_career_not_in_catalog(tmp_path, monkeypatch):
    monkeypatch.setattr(db,'DB_PATH',tmp_path/'dynamic-career.db')
    dynamic={
        'id':'ai-spatial-computing-engineer-x1',
        'label':'Spatial Computing Engineer',
        'family':'Emerging Software',
        'description':'Build interactive software that combines 3D interfaces, sensors and spatial interaction.',
        'outputs':'Spatial applications and interactive systems',
        'source':'ai',
        'interests':['3d','products'],
        'work':['building','systems'],
        'goals':['portfolio','technical_depth'],
        'skills':[
            {'name':'3D Interaction Fundamentals','target':'strong','importance':1,'hours_low':3,'hours_high':6},
            {'name':'Scene Graphs','target':'strong','importance':2,'hours_low':4,'hours_high':8},
            {'name':'Spatial UI Prototyping','target':'strong','importance':3,'hours_low':5,'hours_high':10},
        ]
    }
    with TestClient(app) as c:
        r=c.post('/api/careers/select',json={'user_id':'dyn-user','name':'Kai','career_id':dynamic['id'],'career':dynamic,
            'statement':'I want to build spatial interfaces','profile':{'claimed_skills':{},'interests':['3d']},'answers':{},
            'weekly_hours':5,'deadline_weeks':20,'preferred_formats':['project']})
        assert r.status_code==200
        dash=c.get('/api/dashboard/dyn-user').json()
        assert dash['goal']['title']=='Spatial Computing Engineer'
        graph=c.get('/api/graph/dyn-user').json()
        assert {n['id'] for n in graph['nodes']} >= {'3D Interaction Fundamentals','Scene Graphs','Spatial UI Prototyping'}
        resources=c.get('/api/resources',params={'user_id':'dyn-user'}).json()['resources']
        assert len(resources)>=9

def test_dynamic_shortlist_is_persisted_for_live_comparison(tmp_path, monkeypatch):
    monkeypatch.setattr(db,'DB_PATH',tmp_path/'shortlist.db')
    selected={
        'id':'ai-robotics-product-engineer-a','label':'Robotics Product Engineer','family':'Robotics',
        'description':'Build software-driven robotics products.','outputs':'Robotics prototypes and products','source':'ai',
        'skills':[{'name':'Robot Interaction','importance':2,'hours_low':3,'hours_high':6},{'name':'Sensor Integration','importance':3,'hours_low':4,'hours_high':8}]
    }
    alternative={
        'id':'esco-human-robot-interaction-b','label':'Human-Robot Interaction Designer','family':'Robotics & Design',
        'description':'Design understandable interactions between people and robots.','outputs':'Interaction prototypes','source':'esco',
        'skills':[{'name':'Interaction Prototyping','importance':2,'hours_low':3,'hours_high':6},{'name':'Robot Interaction','importance':3,'hours_low':4,'hours_high':8}]
    }
    with TestClient(app) as c:
        r=c.post('/api/careers/select',json={'user_id':'short-user','name':'Rin','career_id':selected['id'],'career':selected,
            'shortlist':[selected,alternative],'statement':'I like robots and product design','profile':{'claimed_skills':{},'interests':['robots','design']},
            'answers':{},'weekly_hours':5,'deadline_weeks':20,'preferred_formats':['project']})
        assert r.status_code==200
        snap=c.get('/api/careers/short-user/snapshot').json()
        labels={x['label'] for x in snap['recommendations']}
        assert 'Robotics Product Engineer' in labels
        assert 'Human-Robot Interaction Designer' in labels

def test_explicit_career_intent_filters_unrelated_short_routes():
    p=statement_profile('I want to become a numerologist and I know about Lo Shu grids.',weekly_hours=6)
    candidates=[
        {
            'id':'api','label':'API Engineer','family':'Software','description':'Design reliable developer APIs and backend services.','outputs':'APIs and services','source':'offline-catalog',
            'skills':[{'name':'REST APIs','importance':2,'hours_low':3,'hours_high':6}]
        },
        {
            'id':'num','label':'Professional Numerologist','family':'Numerology','description':'Practice numerology professionally using systems such as Lo Shu grids.','outputs':'Client numerology readings and interpretations','source':'ai',
            'skills':[{'name':'Numerology Principles','importance':3,'hours_low':4,'hours_high':8},{'name':'Lo Shu Grid Interpretation','importance':3,'hours_low':4,'hours_high':8}]
        },
        {
            'id':'tool','label':'Numerology Software Tool Builder','family':'Software','description':'Build digital tools for numerology and Lo Shu chart generation.','outputs':'Numerology software','source':'ai',
            'skills':[{'name':'Numerology Principles','importance':2,'hours_low':4,'hours_high':8},{'name':'Software Development','importance':3,'hours_low':6,'hours_high':12}]
        },
    ]
    rows=rank_candidates(p,[__import__('app.career_dynamic',fromlist=['validate_candidate']).validate_candidate(x,x['source']) for x in candidates],10)
    labels=[r['label'] for r in rows]
    assert 'API Engineer' not in labels
    assert labels[0]=='Professional Numerologist'
    assert rows[0]['route_type']=='Direct match'
    tool=next(r for r in rows if r['label']=='Numerology Software Tool Builder')
    assert tool['route_type']=='Adjacent option'


def test_explicit_target_is_preserved_from_statement():
    p=statement_profile('I want to become a numerologist and know Lo Shu grids')
    assert 'numerologist' in p['explicit_target'].lower()
    assert p['intent_mode']=='direct_practice'
    assert p['intent_confidence']>=.8
