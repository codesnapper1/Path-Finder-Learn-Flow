from app import db
from app.engine import build_plan, seed_claim, apply_evidence, graph_for_user, evidence_state

def setup_user(uid='test-engine', goal='ml_engineer'):
    db.init_db(); db.clear_user(uid); db.upsert_user(uid,'Test',goal,7,18,['interactive','project']); return uid

def test_graph_is_acyclic_and_ordered():
    uid=setup_user('test-graph')
    g=graph_for_user(uid); order=g.topo()
    assert order.index('Programming Fundamentals') < order.index('Python')
    assert order.index('Probability') < order.index('Statistics')
    assert order.index('Statistics') < order.index('Machine Learning')

def test_evidence_changes_state():
    uid=setup_user('test-evidence')
    seed_claim(uid,'Python',.5); before=db.list_states(uid)['Python']; apply_evidence(uid,'Python',1,2.0); after=db.list_states(uid)['Python']
    assert after['alpha']>before['alpha'] and after['confidence']>=before['confidence']

def test_plan_blocks_downstream_and_surfaces_frontier():
    uid=setup_user('test-plan')
    for s,v in {'Programming Fundamentals':.9,'Python':.85,'Pandas':.8,'Linear Algebra':.8,'Probability':.20}.items():seed_claim(uid,s,v)
    p=build_plan(uid); names=[x['skill'] for x in p['items']]
    assert names.index('Probability') < names.index('Statistics') < names.index('Machine Learning')
    stats=next(x for x in p['items'] if x['skill']=='Statistics')
    assert 'Probability' in stats['blocked_by']

def test_time_is_a_range_not_fake_precision():
    uid=setup_user('test-time')
    p=build_plan(uid)
    assert p['remaining_hours_low'] <= p['remaining_hours_high']
    assert p['estimated_weeks_low'] <= p['estimated_weeks_high']

def test_learning_sessions_can_personalize_time_estimate_after_enough_history():
    from app import db
    from app.engine import personal_pace_factor
    uid='pace-test-user';db.init_db();db.clear_user(uid)
    db.upsert_user(uid,'Pace','data_analyst',6,16,['interactive'])
    # Two completed SQL sessions at roughly 80% of listed duration should create a bounded pace signal.
    from app.engine import resources_for_user
    rs=[r for r in resources_for_user(uid) if r['skill']=='SQL'][:2]
    for i,r in enumerate(rs):
        sid=f'pace-{i}';db.create_learning_session(sid,uid,r['id'],r['skill'])
        db.update_learning_session(sid,elapsed_seconds=max(300,int(r['duration_hours']*3600*.8)),phase='verify',completed_steps=['understand','practice','explain','verify'])
        db.complete_learning_session(sid,4,'done')
    factor=personal_pace_factor(uid)
    assert .72 <= factor < 1.0
