from fastapi.testclient import TestClient
from app.main import app
import app.main as mainmod
import time
from app import db

client=TestClient(app); UID='api-test-user'

def setup_function():
    db.init_db(); db.clear_user(UID)
    with mainmod._ASSESSMENT_PREP_GUARD:
        mainmod._ASSESSMENT_PREP_JOBS.clear()



def install_fake_ai(monkeypatch):
    def status():
        return {'available':True,'provider':'groq','model':'openai/gpt-oss-20b','last_route':{'provider':'groq','model':'openai/gpt-oss-20b'},'providers':[]}
    def questions(skill, description, goal, count=6, preferred_provider=None, preferred_model=None):
        return [
            {'difficulty':1+(i%3),'prompt':f'{skill} generated scenario {i+1}?','options':['A','B','C','D'],'answer':0,'explanation':'Generated test explanation.'}
            for i in range(count)
        ]
    def lesson(skill, description, goal, context, prerequisites, preferred_provider=None, preferred_model=None):
        return {
            'title':f'{skill} guided lesson','intro':f'Learn {skill} by understanding and applying it.',
            'topics':[
                {'id':'topic-1','title':'Core idea','explanation':['First readable paragraph.','Second readable paragraph.'],'key_points':['Point A','Point B'],'example':'Worked example one.','check_prompt':'Explain the core idea.','rubric':['Mention A','Explain B'],'hint':'Think about A and B.'},
                {'id':'topic-2','title':'How it works','explanation':['Mechanism paragraph one.','Mechanism paragraph two.'],'key_points':['Point C','Point D'],'example':'Worked example two.','check_prompt':'Explain how it works.','rubric':['Mention C','Explain D'],'hint':'Connect C to D.'},
                {'id':'topic-3','title':'When to use it','explanation':['Use-case paragraph one.','Use-case paragraph two.'],'key_points':['Point E','Point F'],'example':'Worked example three.','check_prompt':'When would you use it?','rubric':['Choose a suitable case','Give a reason'],'hint':'Name the situation and why.'},
            ],
            'practice':{'id':'practice','title':'Apply it','prompt':'Apply the skill to a scenario.','rubric':['Correct approach','Justification'],'hint':'State the approach and why.'},
            'explain':{'id':'explain','title':'Teach it back','prompt':'Teach the skill to a teammate.','rubric':['Core idea','Example','Mistake to avoid'],'hint':'Explain, exemplify, warn.'},
            'takeaways':['Takeaway one','Takeaway two']
        }
    def evaluate(**kwargs):
        good='good' in kwargs['response'].lower() or 'correct' in kwargs['response'].lower()
        return {'score':90 if good else 45,'can_proceed':good,'summary':'Good reasoning.' if good else 'The answer is incomplete.',
                'correct_points':['One correct idea'] if good else [],'missing_or_incorrect':[] if good else ['Missing a required idea'],
                'hint':'Add the missing idea.' if not good else ''}
    monkeypatch.setattr(mainmod.ai,'status',status)
    monkeypatch.setattr(mainmod.ai,'generate_questions',questions)
    monkeypatch.setattr(mainmod.ai,'generate_lesson',lesson)
    monkeypatch.setattr(mainmod.ai,'evaluate_learning_response',evaluate)

def prepare_ai_check(skill='SQL'):
    r=client.post('/api/assessment/prepare',json={'user_id':UID,'skill':skill})
    assert r.status_code==200
    for _ in range(50):
        s=client.get('/api/assessment/prepare/status',params={'user_id':UID,'skill':skill})
        assert s.status_code==200
        if s.json().get('ready'):
            return s.json()
        if s.json().get('status')=='error':
            raise AssertionError(s.json())
        time.sleep(.01)
    raise AssertionError('AI check did not become ready')

def create_user():
    disc=client.post('/api/careers/discover',json={'statement':'I know some Python and SQL and enjoy data analytics','claimed_skills':{'Python':.55,'SQL':.35},'interests':['data','analytics'],'weekly_hours':6,'deadline_weeks':16,'use_ai':False})
    assert disc.status_code==200
    d=disc.json(); career=next(x for x in d['recommendations'] if x['label']=='Data Analyst')
    r=client.post('/api/careers/select',json={'user_id':UID,'name':'API Test','career_id':career['id'],'career':career,'statement':'I know some Python and SQL and enjoy data analytics','profile':d['profile'],'answers':{},'weekly_hours':6,'deadline_weeks':16,'preferred_formats':['interactive','project']})
    assert r.status_code==200

def test_dashboard_graph_and_clear_next_action():
    create_user();d=client.get(f'/api/dashboard/{UID}');g=client.get(f'/api/graph/{UID}')
    assert d.status_code==200 and d.json()['next_action'] is not None
    assert g.status_code==200 and len(g.json()['nodes'])>3
    assert d.json()['summary']['hours_low'] <= d.json()['summary']['hours_high']

def test_resource_completion_is_supporting_evidence_and_persists():
    create_user();r=client.get(f'/api/resources?user_id={UID}&skill=SQL').json()['resources'][0]
    done=client.post(f"/api/resources/{r['id']}/progress",json={'user_id':UID,'progress':1})
    assert done.status_code==200 and done.json()['status']=='completed'
    again=client.get(f'/api/resources?user_id={UID}&skill=SQL').json()['resources'];assert next(x for x in again if x['id']==r['id'])['progress']['status']=='completed'

def test_checkin_updates_persistent_evidence(monkeypatch):
    install_fake_ai(monkeypatch);create_user();prepare_ai_check('SQL');s=client.post('/api/assessment/start',json={'user_id':UID,'skill':'SQL'});assert s.status_code==200;sid=s.json()['session_id']
    before=client.get(f'/api/profile/{UID}').json()['skills']['SQL']['evidence_count']
    for _ in range(10):
        n=client.get(f'/api/sessions/{sid}/next').json()
        if n['done']:break
        client.post(f'/api/sessions/{sid}/answer',json={'selected':0})
    fin=client.post(f'/api/sessions/{sid}/finish');assert fin.status_code==200
    after=client.get(f'/api/profile/{UID}').json()['skills']['SQL']['evidence_count']
    assert after>before

def test_natural_language_career_discovery_and_commit():
    text='I know basic Python and SQL. I enjoy analytics and business decisions. I can study 6 hours a week.'
    r=client.post('/api/careers/discover',json={'statement':text,'weekly_hours':6,'deadline_weeks':18,'use_ai':False});assert r.status_code==200
    d=r.json();assert len(d['recommendations'])>=5
    career=next(x for x in d['recommendations'] if x['label']=='Data Analyst')
    c=client.post('/api/careers/select',json={'user_id':UID,'name':'Learner','career_id':career['id'],'career':career,'statement':text,'profile':d['profile'],'weekly_hours':6,'deadline_weeks':18,'preferred_formats':['project']})
    assert c.status_code==200 and c.json()['dashboard']['goal']['title']=='Data Analyst'


def test_mentor_is_grounded_even_without_live_ai():
    create_user();r=client.post('/api/mentor',json={'user_id':UID,'message':'Why is this skill next?'})
    assert r.status_code==200 and len(r.json()['reply'])>20 and r.json()['mode'] in ('planner','live_ai')

def test_guided_learning_session_teaches_validates_and_gates_completion(monkeypatch):
    install_fake_ai(monkeypatch);create_user()
    r=client.get(f'/api/resources?user_id={UID}&skill=SQL').json()['resources'][0]
    started=client.post('/api/learning/sessions/start',json={'user_id':UID,'resource_id':r['id']})
    assert started.status_code==200
    sid=started.json()['session']['session_id']
    # Lesson generation is asynchronous but cached.
    for _ in range(80):
        data=client.get(f'/api/learning/sessions/{sid}').json()
        if data.get('lesson_state',{}).get('ready'):break
        time.sleep(.01)
    assert data['lesson_state']['ready'] is True
    assert len(data['lesson']['topics'])>=3
    assert len(data['lesson']['topics'][0]['explanation'])>=2
    saved=client.put(f'/api/learning/sessions/{sid}',json={'notes':'LEFT JOIN preserves left rows','elapsed_seconds':95})
    assert saved.status_code==200 and saved.json()['session']['notes'].startswith('LEFT JOIN')
    # Completion cannot bypass the learning checks.
    blocked=client.post(f'/api/learning/sessions/{sid}/complete',json={'reflection':'Trying to skip'})
    assert blocked.status_code==409
    steps=[x['id'] for x in data['lesson']['topics']]+['practice','explain']
    # A weak response is rejected and does not unlock the next step.
    bad=client.post(f'/api/learning/sessions/{sid}/validate',json={'step_id':steps[0],'response':'vague answer'})
    assert bad.status_code==200 and bad.json()['result']['can_proceed'] is False
    assert bad.json()['next_step']['id']==steps[0]
    # Each accepted response unlocks exactly the next course step.
    for step in steps:
        ok=client.post(f'/api/learning/sessions/{sid}/validate',json={'step_id':step,'response':'good correct reasoning with specifics'})
        assert ok.status_code==200 and ok.json()['result']['can_proceed'] is True
    done=client.post(f'/api/learning/sessions/{sid}/complete',json={'confidence_after':4,'reflection':'I can teach this back.'})
    assert done.status_code==200 and done.json()['session']['status']=='completed'
    resources=client.get(f'/api/resources?user_id={UID}&skill=SQL').json()['resources']
    assert next(x for x in resources if x['id']==r['id'])['progress']['status']=='completed'
    analytics=client.get(f'/api/analytics/{UID}').json()['learning_sessions']
    assert analytics['completed_sessions']>=1 and analytics['total_focus_seconds']>=95


def test_profile_interests_can_be_updated_and_are_returned():
    create_user()
    u=client.put(f'/api/profile/{UID}',json={'interests':['Formula 1','finance']})
    assert u.status_code==200
    p=client.get(f'/api/profile/{UID}').json()
    assert p['goal']['interests']==['Formula 1','finance']


def test_repeated_assessment_start_reuses_same_unfinished_session(monkeypatch):
    install_fake_ai(monkeypatch);create_user();prepare_ai_check('SQL')
    first=client.post('/api/assessment/start',json={'user_id':UID,'skill':'SQL'})
    second=client.post('/api/assessment/start',json={'user_id':UID,'skill':'SQL'})
    assert first.status_code==200 and second.status_code==200
    assert first.json()['session_id']==second.json()['session_id']
    assert second.json().get('resumed') is True

def test_assessment_prepare_is_ai_generated_and_cached(monkeypatch):
    install_fake_ai(monkeypatch);create_user()
    ready=prepare_ai_check('SQL')
    assert ready['ready'] is True
    assert ready['source'] in ('ai','ai_cache')
    generated=db.list_generated_questions(UID,'SQL')
    assert len(generated)>=4
    assert all(q['source']=='groq' for q in generated)


def test_concurrent_assessment_starts_collapse_to_one_session(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    install_fake_ai(monkeypatch);create_user();prepare_ai_check('SQL')
    def start_once(_):
        return client.post('/api/assessment/start',json={'user_id':UID,'skill':'SQL'}).json()['session_id']
    with ThreadPoolExecutor(max_workers=6) as ex:
        session_ids=list(ex.map(start_once,range(6)))
    assert len(set(session_ids))==1


def test_course_check_never_uses_static_question_bank():
    create_user()
    # SQL has curated diagnostic questions in the repository, but course checks must not use them.
    start=client.post('/api/assessment/start',json={'user_id':UID,'skill':'SQL'})
    assert start.status_code in (409,503)
    assert not start.json().get('session_id')


def test_assessment_retry_combines_partial_ai_cache(monkeypatch):
    create_user()
    def status():
        return {'available':True,'provider':'gemini','model':'test-model','last_route':{'provider':'gemini','model':'test-model'},'providers':[]}
    def partial_questions(skill, description, goal, count=6, preferred_provider=None, preferred_model=None):
        # Simulate a model/router that only yields two validated questions per background attempt.
        return [
            {'difficulty':1,'prompt':f'{skill} partial generated {time.time_ns()}-{i}?','options':['A','B','C','D'],'answer':0,'explanation':'AI explanation.'}
            for i in range(min(2,count))
        ]
    monkeypatch.setattr(mainmod.ai,'status',status)
    monkeypatch.setattr(mainmod.ai,'generate_questions',partial_questions)

    first=client.post('/api/assessment/prepare',json={'user_id':UID,'skill':'SQL'})
    assert first.status_code==200
    for _ in range(60):
        state=client.get('/api/assessment/prepare/status',params={'user_id':UID,'skill':'SQL'}).json()
        if state.get('status')=='error':
            break
        time.sleep(.01)
    assert state.get('status')=='error'
    assert len(db.list_generated_questions(UID,'SQL'))==2

    second=client.post('/api/assessment/prepare',json={'user_id':UID,'skill':'SQL'})
    assert second.status_code==200
    for _ in range(60):
        state=client.get('/api/assessment/prepare/status',params={'user_id':UID,'skill':'SQL'}).json()
        if state.get('ready'):
            break
        time.sleep(.01)
    assert state.get('ready') is True
    assert len(db.list_generated_questions(UID,'SQL'))>=4
