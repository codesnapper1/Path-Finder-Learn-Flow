from __future__ import annotations
import uuid, re, os, threading, hashlib, secrets, time, math
from collections import OrderedDict
from pathlib import Path
from contextlib import asynccontextmanager
from urllib.parse import urlsplit, parse_qs

# Local development convenience. Deployment platforms should inject secrets as
# environment variables; .env stays gitignored.
try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parents[1] / '.env', override=False)
except ImportError:
    pass
from fastapi import FastAPI, HTTPException, Header, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from starlette.middleware.gzip import GZipMiddleware

from . import db
from .catalog import ROLES, SKILLS, QUESTIONS_BY_SKILL, QUESTION_BY_ID
from .models import (ProfileIn, ProfileUpdate, SessionStart, AnswerIn, ResourceProgressIn, FeedbackIn,
                     MentorIn, GoalParseIn, GoalAnalyzeIn, GoalCommitIn, AIQuestionGenerateIn,
                     LearningSessionStartIn, LearningSessionUpdateIn, LearningSessionCompleteIn, LearningCoachIn, LearningContentPrepareIn, LearningValidateIn,
                     CareerDiscoverIn, CareerCompareIn, CareerSelectIn, ReadinessPredictIn, WhatIfRequestIn, SessionBootstrapIn, AuthSignupIn, AuthLoginIn)
from .engine import (seed_claim, apply_evidence, build_plan, build_user_context, simulate_what_if, graph_payload, dashboard, analytics, mastery_of,
                     resources_for_user, resource_by_id, get_learning_spec, graph_for_user, mentor_context, mentor_reply,
                     evidence_state, EVIDENCE_SEEDS, learning_pack, recommendation_bundle, learning_pattern_summary, route_resource_set, rank_resources)
from .ai import ai, validate_goal_model
from .discovery import DISCOVERY_QUESTIONS, apply_answers
from .career_dynamic import load_bootstrap, statement_profile, rank_candidates, validate_candidate, candidate_to_goal, esco
from .security import (SecurityMiddleware, METRICS, secure_cookie, cookie_samesite, new_browser_session, new_authenticated_session,
                       resolve_browser_session_from_cookie, authorize_session_owner, rotate_csrf, session_days, SESSION_COOKIE,
                       normalize_email, hash_password, verify_password, dummy_verify_password, require_session)
from .course_guard import guard_course_message, safe_guard_reply, detect_prompt_injection, response_leaks_hidden_instructions
from .prerequisite import enrich_model
from .knowledge import knowledge_status, knowledge_mode
from .credibility import provider_searches, source_registry as credibility_source_registry
from .ml_models import model_status, model_card, readiness_predict

def _split_env(name: str) -> list[str]:
    return [x.strip() for x in (os.getenv(name) or '').replace(';', ',').split(',') if x.strip()]

def _validate_deployment_config():
    env=(os.getenv('PATHFINDER_ENV') or 'development').strip().lower()
    if env!='production':
        return
    if not _split_env('PATHFINDER_ALLOWED_HOSTS'):
        raise RuntimeError('Production requires PATHFINDER_ALLOWED_HOSTS (for example app.example.com).')
    if '*' in _split_env('PATHFINDER_ALLOWED_HOSTS'):
        raise RuntimeError('Production PATHFINDER_ALLOWED_HOSTS cannot be a wildcard.')
    if '*' in _split_env('PATHFINDER_CORS_ORIGINS'):
        raise RuntimeError('Production CORS origins cannot use *.')
    if not db.using_mongo() and (os.getenv('PATHFINDER_ALLOW_SQLITE_PROD') or '').lower() not in {'1','true','yes','on'}:
        raise RuntimeError('Production requires MongoDB. Set MONGODB_URI or explicitly opt into SQLite with PATHFINDER_ALLOW_SQLITE_PROD=true.')
    if db.using_mongo():
        uri=(os.getenv('MONGODB_URI') or os.getenv('PATHFINDER_MONGODB_URI') or '').strip()
        allow_insecure=(os.getenv('PATHFINDER_ALLOW_INSECURE_MONGO') or '').lower() in {'1','true','yes','on'}
        parsed=urlsplit(uri)
        if parsed.scheme.lower()=='mongodb' and not allow_insecure:
            qs={k.lower():[x.lower() for x in v] for k,v in parse_qs(parsed.query).items()}
            tls_vals=qs.get('tls',[])+qs.get('ssl',[])
            if 'false' in tls_vals or 'true' not in tls_vals:
                raise RuntimeError('Production MongoDB must use TLS. Prefer an Atlas mongodb+srv:// URI or add tls=true.')
    if not secure_cookie():
        raise RuntimeError('Production requires secure session cookies. Do not disable PATHFINDER_COOKIE_SECURE.')
    if knowledge_mode()!='dynamic':
        raise RuntimeError('Production requires PATHFINDER_KNOWLEDGE_MODE=dynamic so bundled demo catalogs cannot act as source truth.')
    if not model_status().get('course_retrieval',{}).get('available'):
        raise RuntimeError('Production requires a trained course-retrieval model with a matching artifact checksum.')
    if int(knowledge_status().get('resources') or 0)<1:
        raise RuntimeError('Production dynamic catalog is empty. Run the governed catalog refresh before starting the service.')

@asynccontextmanager
async def lifespan(app:FastAPI):
    _validate_deployment_config()
    db.init_db()
    try:
        yield
    finally:
        db.close_db()

_env=(os.getenv('PATHFINDER_ENV') or 'development').strip().lower()
app=FastAPI(title='PathFinder AI',version='7.4.0',lifespan=lifespan,
            docs_url=None if _env=='production' else '/docs', redoc_url=None if _env=='production' else '/redoc')

# Trusted hosts are enforced in deployment. Local/test hosts remain usable by default.
_allowed_hosts=_split_env('PATHFINDER_ALLOWED_HOSTS') or (['localhost','127.0.0.1','testserver'] if _env!='production' else [])
if _allowed_hosts:
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=_allowed_hosts)
_cors=_split_env('PATHFINDER_CORS_ORIGINS')
if _cors:
    app.add_middleware(CORSMiddleware, allow_origins=_cors, allow_credentials=True, allow_methods=['GET','POST','PUT','DELETE'],
                       allow_headers=['Content-Type','X-PathFinder-CSRF','X-PathFinder-AI-Provider','X-PathFinder-AI-Model'])
app.add_middleware(GZipMiddleware,minimum_size=1024,compresslevel=5)
app.add_middleware(SecurityMiddleware)

STATIC=Path(__file__).resolve().parent/'static'

class ImmutableStaticFiles(StaticFiles):
    """Serve fingerprinted assets immutably while keeping source-named assets revalidatable."""
    _fingerprinted = re.compile(r'\.[0-9a-f]{10,}\.(?:css|js)$')

    async def get_response(self, path: str, scope):
        response = await super().get_response(path, scope)
        if response.status_code < 400:
            if self._fingerprinted.search(path):
                response.headers['Cache-Control'] = 'public, max-age=31536000, immutable'
            else:
                response.headers['Cache-Control'] = 'no-cache'
        return response

app.mount('/static',ImmutableStaticFiles(directory=STATIC),name='static')

@app.get('/')
def landing():return FileResponse(STATIC/'landing.html')
@app.get('/app')
def product():return FileResponse(STATIC/'app.html')

def _set_session_cookies(response:Response, token:str, csrf:str, expires):
    max_age=session_days()*24*60*60
    response.set_cookie(SESSION_COOKIE,token,max_age=max_age,expires=expires,secure=secure_cookie(),httponly=True,samesite=cookie_samesite(),path='/')
    response.set_cookie('pf_csrf',csrf,max_age=max_age,expires=expires,secure=secure_cookie(),httponly=False,samesite=cookie_samesite(),path='/')


@app.post('/api/session/bootstrap')
def session_bootstrap(p:SessionBootstrapIn, request:Request, response:Response):
    cookie=request.cookies.get(SESSION_COOKIE)
    existing=resolve_browser_session_from_cookie(cookie) if cookie else None
    max_age=session_days()*24*60*60
    if existing and cookie:
        # Reuse the current CSRF value when the readable cookie still matches the
        # server-side hash. This avoids one browser tab invalidating another tab.
        csrf_cookie=request.cookies.get('pf_csrf') or ''
        current_hash=hashlib.sha256(csrf_cookie.encode('utf-8')).hexdigest() if csrf_cookie else ''
        if csrf_cookie and secrets.compare_digest(current_hash,str(existing.get('csrf_hash') or '')):
            csrf=csrf_cookie
        else:
            csrf=rotate_csrf(cookie)
        response.set_cookie('pf_csrf',csrf,max_age=max_age,secure=secure_cookie(),httponly=False,samesite=cookie_samesite(),path='/')
        db.touch_app_session(hashlib.sha256(cookie.encode('utf-8')).hexdigest())
        acct=db.get_user_account_by_user_id(existing['user_id']); return {'user_id':existing['user_id'],'csrf_token':csrf,'resumed':True,'storage':db.storage_info()['backend'],'authenticated':bool(acct),'email':acct.get('email') if acct else None}
    user_id,token,csrf,expires=new_browser_session(p.legacy_user_id,request.headers.get('user-agent'))
    _set_session_cookies(response,token,csrf,expires)
    return {'user_id':user_id,'csrf_token':csrf,'resumed':False,'storage':db.storage_info()['backend'],'authenticated':False,'email':None}

@app.get('/api/auth/me')
def auth_me(request:Request):
    session=require_session(request)
    user_id=session.get('user_id')
    account=db.get_user_account_by_user_id(user_id) if user_id else None
    user=db.row_user(user_id) if user_id else None
    return {'authenticated':bool(account),'user_id':user_id,'email':account.get('email') if account else None,'name':(user or {}).get('name')}

@app.post('/api/auth/signup')
def auth_signup(p:AuthSignupIn, request:Request, response:Response):
    session=require_session(request)
    user_id=session.get('user_id')
    if not user_id:
        raise HTTPException(401,'Secure browser session required.')
    if db.get_user_account_by_user_id(user_id):
        raise HTTPException(409,'This session is already linked to an account.')
    email=normalize_email(p.email)
    if db.get_user_account_by_email(email):
        raise HTTPException(409,'An account with this email already exists.')
    password_hash,salt=hash_password(p.password)
    if not db.create_user_account(user_id,email,password_hash,salt):
        raise HTTPException(409,'An account with this email already exists.')
    # If onboarding has not created a profile yet, keep the chosen display name for later.
    user=db.row_user(user_id)
    if user and p.name.strip() and p.name.strip()!=user.get('name'):
        db.upsert_user(user_id,p.name.strip(),user['goal'],user['weekly_hours'],user['deadline_weeks'],user['preferred_formats'])
    # Rotate session and CSRF tokens on privilege elevation to prevent session fixation.
    old_cookie=request.cookies.get(SESSION_COOKIE)
    if old_cookie:
        db.delete_app_session(hashlib.sha256(old_cookie.encode('utf-8')).hexdigest())
    token,csrf,expires=new_authenticated_session(user_id,request.headers.get('user-agent'))
    _set_session_cookies(response,token,csrf,expires)
    db.touch_user_account_login(user_id)
    db.add_security_event('account_created',user_id,'Email/password account linked to existing learner data.')
    return {'authenticated':True,'user_id':user_id,'csrf_token':csrf,'email':email,'name':p.name.strip() or (user or {}).get('name') or 'Learner'}

@app.post('/api/auth/login')
def auth_login(p:AuthLoginIn, request:Request, response:Response):
    email=normalize_email(p.email)
    account=db.get_user_account_by_email(email)
    # Run an equivalent scrypt hash when the email is absent so login timing stays uniform.
    if not account:
        dummy_verify_password(p.password)
        db.add_security_event('login_failed',None,'Invalid email/password login attempt.')
        raise HTTPException(401,'Email or password is incorrect.')
    if not verify_password(p.password,account.get('salt',''),account.get('password_hash','')):
        db.add_security_event('login_failed',None,'Invalid email/password login attempt.')
        raise HTTPException(401,'Email or password is incorrect.')
    old_cookie=request.cookies.get(SESSION_COOKIE)
    if old_cookie:
        db.delete_app_session(hashlib.sha256(old_cookie.encode('utf-8')).hexdigest())
    token,csrf,expires=new_authenticated_session(account['user_id'],request.headers.get('user-agent'))
    _set_session_cookies(response,token,csrf,expires)
    db.touch_user_account_login(account['user_id'])
    user=db.row_user(account['user_id'])
    return {'authenticated':True,'user_id':account['user_id'],'csrf_token':csrf,'email':email,'name':(user or {}).get('name') or 'Learner'}

@app.post('/api/session/logout')
def session_logout(request:Request,response:Response):
    cookie=request.cookies.get(SESSION_COOKIE)
    if cookie:
        db.delete_app_session(hashlib.sha256(cookie.encode('utf-8')).hexdigest())
    response.delete_cookie(SESSION_COOKIE,path='/')
    response.delete_cookie('pf_csrf',path='/')
    return {'ok':True}
@app.get('/api/health')
def health():
    # Health checks must be local and fast. Never probe AI providers, Ollama,
    # ESCO, or any external network from this endpoint; the launcher depends on it.
    return {'ok': True, 'version': '7.4.0', 'storage': db.storage_info()['backend'], 'product': 'Career PathFinder + Personalized Learning'}

@app.get('/api/ready')
def readiness():
    # Readiness is allowed to touch the configured database. It never calls AI
    # providers and intentionally returns no credentials or connection details.
    try:
        db.check_ready()
        return {'ready': True, 'storage': db.storage_info()['backend']}
    except Exception:
        return JSONResponse({'ready': False, 'storage': db.storage_info()['backend']}, status_code=503)
@app.get('/api/ai/status')
def ai_status():return ai.status()

@app.get('/api/deployment/status')
def deployment_status():
    return {
        'version':'7.4.0',
        'environment':_env,
        'storage':db.storage_info(),
        'security':{
            'server_session':True,
            'csrf':True,
            'secure_cookie':secure_cookie(),
            'same_site':cookie_samesite(),
            'trusted_hosts':bool(_allowed_hosts),
            'cors_enabled':bool(_cors),
            'request_limit_bytes':max(64000,min(2000000,int(os.getenv('PATHFINDER_MAX_BODY_BYTES','524288')))),
        },
    }


@app.get('/api/privacy/export/{user_id}')
def privacy_export(user_id:str):
    """Portable learner export; session tokens, password hashes and provider keys are excluded."""
    user=db.row_user(user_id)
    if not user:raise HTTPException(404,'Profile not found')
    payload={'schema_version':'1.0','product_version':'7.4.0','exported_at':db.now_iso(),
             'profile':user,'learner_context':db.get_learner_context(user_id),
             'career_profile':db.get_career_profile(user_id),'learning_model':db.get_learning_model(user_id),
             'skill_evidence':db.list_states(user_id),'resource_progress':db.progress_map(user_id),
             'learning_summary':db.learning_session_stats(user_id),'activity':db.get_activity(user_id,500),
             'excluded':['password hashes','session tokens','CSRF values','AI provider keys','other learners']}
    safe_name=re.sub(r'[^a-zA-Z0-9_-]+','-',user_id)[:50] or 'learner'
    return JSONResponse(payload,headers={'Content-Disposition':f'attachment; filename="pathfinder-{safe_name}-export.json"',
                                         'Cache-Control':'no-store'})

@app.get('/api/ai/catalog')
def ai_catalog(refresh: bool = False):
    # Safe for the frontend: exposes provider/model names and key counts, never key values.
    # refresh=True asks configured providers for their current model catalog.
    return ai.refresh_catalog() if refresh else ai.status()

@app.post('/api/ai/test')
def ai_test(x_ai_provider: str | None = Header(default=None, alias='X-PathFinder-AI-Provider'), x_ai_model: str | None = Header(default=None, alias='X-PathFinder-AI-Model')):
    try:
        return ai.test_connection(x_ai_provider, x_ai_model)
    except Exception as e:
        raise HTTPException(503, str(e))
@app.get('/api/roles')
def roles():
    # Compatibility endpoint. The product is no longer bounded by this list.
    rows=load_bootstrap()
    return {'roles':[{'id':x['id'],'label':x['label'],'description':x['description'],'source':x['source']} for x in rows],
            'dynamic':True,'note':'Career discovery can expand beyond this offline catalog through AI and ESCO.'}

@app.get('/api/careers/catalog')
def career_catalog():
    rows=load_bootstrap()
    return {'careers':[{'id':x['id'],'label':x['label'],'description':x['description'],'family':x['family'],'outputs':x['outputs'],'source':x['source']} for x in rows],
            'questions':DISCOVERY_QUESTIONS,'dynamic':True,'sources':['AI-generated candidates','ESCO live occupations','offline catalog fallback']}

def _career_profile(p, provider=None, model=None):
    # Ask AI to understand arbitrary skill names; deterministic extraction keeps the flow usable without it.
    ai_signals={}
    history='; '.join((getattr(p,'completed_courses',None) or [])[:12])
    objectives='; '.join((getattr(p,'learning_objectives',None) or [])[:10])
    enriched_statement=(p.statement or '').strip()
    if history: enriched_statement += f"\nCompleted learning: {history}"
    if objectives: enriched_statement += f"\nLearning objectives: {objectives}"
    level=getattr(p,'experience_level','mixed') or 'mixed'
    if level!='mixed': enriched_statement += f"\nSelf-described experience level: {level}"
    if p.use_ai and enriched_statement and ai.status().get('available'):
        # Vocabulary hints come from data, not a fixed Python career/skill universe.
        broad=sorted({s['name'] for c in load_bootstrap() for s in c.get('skills',[]) if s.get('name')})
        ai_signals=ai.analyze_career_profile(enriched_statement,broad,provider,model)
    prof=statement_profile(p.statement,p.claimed_skills,p.interests,p.work_preferences,p.goals,p.weekly_hours,p.deadline_weeks,ai_signals)
    prof=apply_answers(prof,p.answers or {})
    prof.update({'experience_level':level,'completed_courses':list(getattr(p,'completed_courses',[]) or [])[:30],
                 'learning_objectives':list(getattr(p,'learning_objectives',[]) or [])[:20],
                 'preferred_formats':list(getattr(p,'preferred_formats',[]) or ['interactive','project'])[:5],
                 'preferred_session_minutes':int(getattr(p,'preferred_session_minutes',45) or 45),
                 'pace_preference':getattr(p,'pace_preference','steady') or 'steady'})
    return prof, ai_signals


def _candidate_pool(profile, use_ai=True, provider=None, model=None):
    candidates=[]; sources=[]
    if use_ai and ai.status().get('available'):
        try:
            candidates.extend(ai.discover_careers(profile,provider,model,10));sources.append('ai')
        except Exception as e:
            db.add_ai_event(None,'career_discovery',None,'AI discovery fallback: '+str(e)[:220])
    # ESCO is an optional live taxonomy source. In auto mode we avoid a redundant network call when live AI already produced candidates.
    statement=(profile.get('statement') or '').strip()
    esco_mode=os.getenv('PATHFINDER_ESCO_MODE','auto').strip().lower()
    ai_generated=any(c.get('source')=='ai' or str(c.get('source','')).startswith('ai') for c in candidates)
    explicit_target=(profile.get('explicit_target') or '').strip()
    use_esco=use_ai and statement and esco_mode not in {'0','off','false','disabled'} and (esco_mode=='always' or bool(explicit_target) or not ai_generated)
    if use_esco:
        try:
            # Search the stated destination itself before broad profile prose so
            # an explicit goal is not displaced by merely adjacent occupations.
            candidates.extend(esco.candidates(explicit_target or statement,8 if explicit_target else 6))
            if any(c.get('source')=='esco' for c in candidates):sources.append('esco')
        except Exception:
            pass
    # Offline data is a resilience layer only. Do not pollute a healthy live shortlist with unrelated seed careers.
    live_count=sum(1 for c in candidates if c.get('source')!='offline-catalog')
    if live_count < 4:
        candidates.extend(load_bootstrap());sources.append('offline-catalog')
    dedup={}
    for raw in candidates:
        try:c=validate_candidate(raw,raw.get('source','dynamic'))
        except Exception:continue
        key=c['label'].strip().lower()
        old=dedup.get(key)
        # Prefer live/AI definitions over offline fallback duplicates.
        if not old or (old.get('source')=='offline-catalog' and c.get('source')!='offline-catalog'):dedup[key]=c
    return list(dedup.values()),sources

def _next_dynamic_question(rows,answers):
    unanswered=[q for q in DISCOVERY_QUESTIONS if q['id'] not in (answers or {})]
    if not unanswered:return None
    # Ask only when top paths are genuinely close; otherwise extra onboarding would add friction without value.
    if len(rows)>1 and abs(rows[0]['score']-rows[1]['score'])>.13:return None
    return unanswered[0]

@app.post('/api/careers/discover')
def career_discover(p:CareerDiscoverIn, x_ai_provider: str | None = Header(default=None, alias='X-PathFinder-AI-Provider'), x_ai_model: str | None = Header(default=None, alias='X-PathFinder-AI-Model')):
    profile,signals=_career_profile(p,x_ai_provider,x_ai_model)
    pool,sources=_candidate_pool(profile,p.use_ai,x_ai_provider,x_ai_model)
    rows=rank_candidates(profile,pool,10)
    direct=[r for r in rows if r.get('route_type')=='Direct match']
    target_integrity={'explicit_target':profile.get('explicit_target') or None,'direct_options':len(direct),
                      'status':'direct_options_found' if direct else 'needs_broader_live_source' if profile.get('explicit_target') else 'exploration_mode',
                      'message':'Direct matches are shown before adjacent options.' if direct else 'No direct match was verified in the available sources; adjacent options are clearly labelled and the stated target is preserved.'}
    return {'profile':profile,'recommendations':rows,'target_integrity':target_integrity,'next_question':_next_dynamic_question(rows,p.answers),'answered_count':len(p.answers or {}),
            'question_count':len(DISCOVERY_QUESTIONS),'signal_source':'ai+evidence' if signals else 'evidence','candidate_sources':sources,'ai':ai.status()}

@app.post('/api/careers/compare')
def career_compare(p:CareerCompareIn, x_ai_provider: str | None = Header(default=None, alias='X-PathFinder-AI-Provider'), x_ai_model: str | None = Header(default=None, alias='X-PathFinder-AI-Model')):
    profile,_=_career_profile(p,x_ai_provider,x_ai_model)
    supplied=[]
    for raw in p.careers:
        try:supplied.append(validate_candidate(raw,raw.get('source','client-shortlist')))
        except Exception:pass
    if not supplied:
        pool,_=_candidate_pool(profile,p.use_ai,x_ai_provider,x_ai_model);supplied=pool
    rows=rank_candidates(profile,supplied,max(12,len(supplied)))
    ids=p.career_ids or [r['id'] for r in rows[:3]];by={r['id']:r for r in rows}
    return {'profile':profile,'careers':[by[i] for i in ids if i in by][:4]}

def _seed_completed_course_evidence(user_id: str, courses: list[str], model: dict, experience_level: str='mixed'):
    """Import prior learning conservatively: course titles create low-confidence claims, never verification."""
    existing=db.list_states(user_id);matched=[]
    level_seed={'beginner':.40,'intermediate':.48,'advanced':.56,'mixed':.45}.get(experience_level,.45)
    def norm(x):return re.sub(r'[^a-z0-9]+',' ',str(x).lower()).strip()
    for course in (courses or [])[:30]:
        cn=norm(course)
        if not cn:continue
        for meta in model.get('skills',[]) or []:
            skill=str(meta.get('name','')).strip();sn=norm(skill)
            if not sn or skill in existing:continue
            # Require the skill phrase to occur in the course title (or vice versa for compact titles).
            if sn in cn or (len(cn)>=4 and cn in sn):
                seed_claim(user_id,skill,level_seed);existing[skill]=db.list_states(user_id).get(skill);matched.append({'course':course,'skill':skill})
    return matched

@app.post('/api/careers/select')
def career_select(p:CareerSelectIn, request:Request, x_ai_provider: str | None = Header(default=None, alias='X-PathFinder-AI-Provider'), x_ai_model: str | None = Header(default=None, alias='X-PathFinder-AI-Model')):
    authorize_session_owner(request,p.user_id)
    if not p.career:raise HTTPException(400,'Selected career definition is missing; rediscover the career before selecting it.')
    try:career=validate_candidate(p.career,p.career.get('source','selected'))
    except Exception as e:raise HTTPException(400,'Invalid career definition: '+str(e))
    prof=dict(p.profile or {})
    prof.update({'experience_level':p.experience_level,'completed_courses':p.completed_courses,'learning_objectives':p.learning_objectives,
                 'preferred_formats':p.preferred_formats,'preferred_session_minutes':p.preferred_session_minutes,'pace_preference':p.pace_preference})
    # Use AI to construct a role-specific prerequisite DAG when available; otherwise build a conservative validated graph from supplied competencies.
    model=None
    if ai.status().get('available'):
        try:model=ai.build_career_model(career,prof,x_ai_provider,x_ai_model)
        except Exception:pass
    if not model:model=candidate_to_goal(career,prof.get('interests',[]))
    model=enrich_model(model,model.get('edge_verification') or [])
    db.upsert_user(p.user_id,p.name,'dynamic',p.weekly_hours,p.deadline_weeks,p.preferred_formats)
    db.save_learner_context(p.user_id,experience_level=p.experience_level,completed_courses=p.completed_courses,learning_objectives=p.learning_objectives,
                            preferred_session_minutes=p.preferred_session_minutes,pace_preference=p.pace_preference)
    existing=db.list_states(p.user_id)
    for skill,val in (prof.get('claimed_skills') or {}).items():
        if skill not in existing:
            try:
                num=float(val)
                if not isinstance(val,bool) and math.isfinite(num):
                    seed_claim(p.user_id,skill,num)
            except (TypeError,ValueError):
                pass
    imported=_seed_completed_course_evidence(p.user_id,p.completed_courses,model,p.experience_level)
    if imported:
        db.add_activity(p.user_id,'history','Prior learning imported',f"Mapped {len(imported)} completed-course signal(s) to low-confidence skill claims. They still require verification.")
    db.save_learning_model(p.user_id,model.get('goal_title',career['label']),p.statement or career['description'],model.get('domain',career['family']),model,'career-'+career['source'])
    valid_shortlist=[]
    for raw in (p.shortlist or [])[:12]:
        try: valid_shortlist.append(validate_candidate(raw,raw.get('source','saved-shortlist')))
        except Exception: pass
    if all(x['id']!=career['id'] for x in valid_shortlist): valid_shortlist.insert(0,career)
    db.save_career_profile(p.user_id,raw_statement=p.statement,claimed_skills=prof.get('claimed_skills',{}),interests=prof.get('interests',[]),work_preferences=prof.get('work_preferences',[]),goals=prof.get('goals',[]),answers=p.answers,selected_role=career['id'],shortlist=valid_shortlist)
    db.add_activity(p.user_id,'career','Career path selected',f"Selected {career['label']} from {career['source']}. Existing evidence was preserved; only the target changed.")
    return {'ok':True,'career':career['label'],'source':career['source'],'dashboard':dashboard(p.user_id)}

@app.get('/api/careers/{user_id}/snapshot')
def career_snapshot(user_id:str):
    u=db.row_user(user_id)
    if not u:raise HTTPException(404,'Profile not found')
    cp=db.get_career_profile(user_id) or {'raw_statement':'','claimed_skills':{},'interests':get_learning_spec(user_id).get('interests',[]),'work_preferences':[],'goals':[],'answers':{},'selected_role':None}
    claims=dict(cp.get('claimed_skills',{}))
    for skill,row in db.list_states(user_id).items():claims[skill]=max(claims.get(skill,0),mastery_of(row))
    ctx=db.get_learner_context(user_id)
    profile={'statement':cp.get('raw_statement',''),'claimed_skills':claims,'interests':cp.get('interests',[]),'work_preferences':cp.get('work_preferences',[]),'goals':cp.get('goals',[]),'weekly_hours':u['weekly_hours'],'deadline_weeks':u['deadline_weeks'],**ctx,'preferred_formats':u['preferred_formats']}
    # Prefer the user's actual discovered shortlist (AI/ESCO/offline mix) so alternatives do not collapse back to seed data after selection.
    pool=[]
    for raw in cp.get('shortlist',[]):
        try: pool.append(validate_candidate(raw,raw.get('source','saved-shortlist')))
        except Exception: pass
    if not pool: pool=load_bootstrap()
    saved=db.get_learning_model(user_id)
    if saved and saved['model'].get('skills'):
        try:
            pool.insert(0,validate_candidate({'id':cp.get('selected_role') or 'current','label':saved['goal_title'],'family':saved['domain'],'description':saved['goal_text'],'skills':saved['model']['skills'],'source':saved['source']},saved['source']))
        except Exception:pass
    rows=rank_candidates(profile,pool,6)
    return {'selected_role':cp.get('selected_role'),'profile':profile,'recommendations':rows}


@app.post('/api/ai/analyze-goal')
def analyze_goal(p:GoalAnalyzeIn, x_ai_provider: str | None = Header(default=None, alias='X-PathFinder-AI-Provider'), x_ai_model: str | None = Header(default=None, alias='X-PathFinder-AI-Model')):
    result=ai.analyze_goal(p.message,{},x_ai_provider,x_ai_model)
    st=ai.status(); db.add_ai_event(None,'goal_analysis',st.get('provider'),f"source={result.get('source')} goal={result.get('goal_title')}")
    return {'analysis':result,'ai':st}

@app.post('/api/onboarding/parse')
def parse_legacy(p:GoalParseIn, x_ai_provider: str | None = Header(default=None, alias='X-PathFinder-AI-Provider'), x_ai_model: str | None = Header(default=None, alias='X-PathFinder-AI-Model')):
    result=ai.analyze_goal(p.message,{},x_ai_provider,x_ai_model)
    return result


def _seed_text_mentions(user_id:str,text:str):
    low=text.lower()
    for skill in SKILLS:
        aliases=[skill.lower()]
        if skill=='JavaScript':aliases+=['javascript','js']
        if skill=='Machine Learning':aliases+=['machine learning','ml']
        if any(re.search(r'(?<![a-z])'+re.escape(a)+r'(?![a-z])',low) for a in aliases):
            level=.52
            if any(x in low for x in ('advanced','strong in','experienced with','good at')):level=.72
            elif any(x in low for x in ('basic','beginner','little','some')):level=.40
            seed_claim(user_id,skill,level)

@app.post('/api/onboarding/commit')
def commit_goal(p:GoalCommitIn, request:Request):
    authorize_session_owner(request,p.user_id)
    # Legacy/custom-goal entry point. Validate client-supplied analysis before mutating state.
    try:
        a=validate_goal_model(dict(p.analysis),{})
    except Exception as e:
        raise HTTPException(400,f'Invalid custom goal analysis: {e}')
    a['interests']=p.interests
    if isinstance(p.analysis,dict) and p.analysis.get('edge_verification'):
        a['edge_verification']=p.analysis.get('edge_verification')
    db.clear_user(p.user_id);db.upsert_user(p.user_id,p.name,'dynamic',p.weekly_hours,p.deadline_weeks,p.preferred_formats)
    a=enrich_model(a,a.get('edge_verification') or [])
    db.save_learning_model(p.user_id,a.get('goal_title','Custom goal'),p.goal_text,a.get('domain','Custom'),a,a.get('source','ai'))
    for skill in a.get('skills',[]):
        m=EVIDENCE_SEEDS.get(skill.get('evidence','none'))
        if m is not None:seed_claim(p.user_id,skill['name'],m)
    db.add_activity(p.user_id,'profile','Learning route created',f"Goal: {a.get('goal_title','Custom goal')}. The next action will change as evidence changes.")
    return {'ok':True,'dashboard':dashboard(p.user_id),'graph':graph_payload(p.user_id)}

@app.post('/api/profile')
def create_profile(p:ProfileIn, request:Request):
    authorize_session_owner(request,p.user_id)
    # Compatibility endpoint: resolve a catalog career by ID/label and store it as a dynamic learning model.
    career=next((x for x in load_bootstrap() if x['id']==p.goal or x['label'].lower()==p.goal.lower()),None)
    if not career:raise HTTPException(400,'Unknown career. Use /api/careers/discover for arbitrary career discovery.')
    db.clear_user(p.user_id);db.upsert_user(p.user_id,p.name,'dynamic',p.weekly_hours,p.deadline_weeks,p.preferred_formats)
    model=candidate_to_goal(career,[])
    db.save_learning_model(p.user_id,career['label'],career['description'],career['family'],model,'career-'+career['source'])
    for skill,v in p.claimed_skills.items():seed_claim(p.user_id,skill,v)
    db.add_activity(p.user_id,'profile','Learning route created',f"Target set to {career['label']}.")
    return {'ok':True,'dashboard':dashboard(p.user_id)}

@app.get('/api/profile/{user_id}')
def get_profile(user_id:str):
    u=db.row_user(user_id)
    if not u:raise HTTPException(404,'Profile not found')
    spec=get_learning_spec(user_id);states=db.list_states(user_id);out={}
    for s,meta in spec['skills'].items():
        row=states.get(s);m=mastery_of(row);c=(row or {}).get('confidence',0)
        out[s]={'mastery':round(m,3),'confidence':round(c,3),'state':evidence_state(m,c,meta['target']),'evidence_count':(row or {}).get('evidence_count',0)}
    return {'profile':u,'goal':{'title':spec['goal_title'],'summary':spec['goal_summary'],'source':spec['source'],'interests':spec.get('interests',[])},'skills':out,
            'learner_context':db.get_learner_context(user_id),'learning_pattern':learning_pattern_summary(user_id)}

@app.put('/api/profile/{user_id}')
def update_profile(user_id:str,p:ProfileUpdate):
    u=db.row_user(user_id)
    if not u:raise HTTPException(404,'Profile not found')
    # Custom goal model is preserved; a seeded role may be changed only to another seeded role here.
    goal=p.goal or u['goal']
    if u['goal'] in ('custom','dynamic'):goal=u['goal']
    elif goal not in ROLES:raise HTTPException(400,'Unknown goal')
    db.upsert_user(user_id,p.name or u['name'],goal,p.weekly_hours or u['weekly_hours'],p.deadline_weeks or u['deadline_weeks'],p.preferred_formats or u['preferred_formats'])
    if p.interests is not None:
        existing_model=db.get_learning_model(user_id)
        if existing_model:
            db.save_learning_interests(user_id,p.interests)
        elif goal in ROLES:
            db.save_learning_model(user_id,ROLES[goal]['label'],ROLES[goal]['description'],ROLES[goal]['label'],{'interests':p.interests,'skills':[],'matched_seed_role':goal},'catalog-profile')
    oldctx=db.get_learner_context(user_id)
    if any(v is not None for v in (p.experience_level,p.completed_courses,p.learning_objectives,p.preferred_session_minutes,p.pace_preference)):
        db.save_learner_context(user_id,experience_level=p.experience_level or oldctx['experience_level'],completed_courses=p.completed_courses if p.completed_courses is not None else oldctx['completed_courses'],
                                learning_objectives=p.learning_objectives if p.learning_objectives is not None else oldctx['learning_objectives'],preferred_session_minutes=p.preferred_session_minutes or oldctx['preferred_session_minutes'],pace_preference=p.pace_preference or oldctx['pace_preference'])
    db.add_activity(user_id,'profile','Planning constraints updated','The route was recalculated using the same evidence.')
    return {'ok':True,'dashboard':dashboard(user_id)}

@app.post('/api/demo/reset/{user_id}')
def demo_reset(user_id:str):
    db.clear_user(user_id);db.upsert_user(user_id,'Avery','ml_engineer',7,18,['interactive','project'])
    # Demo starts with foundations strongly verified so a prerequisite failure visibly reroutes the path.
    for s,v in {'Programming Fundamentals':.90,'Python':.88,'NumPy':.82,'Pandas':.82,'Probability':.80,'Git':.78,'Linear Algebra':.80}.items():
        seed_claim(user_id,s,v)
        for _ in range(3): apply_evidence(user_id,s,1.0,1.5)
    db.save_career_profile(user_id,raw_statement='I like data, AI and building technical systems. I know Python, Pandas and some math.',claimed_skills={'Python':.88,'Pandas':.82,'Probability':.80,'Linear Algebra':.80,'Git':.78},interests=['ai','data','automation'],work_preferences=['building','experimentation','systems'],goals=['technical_depth','portfolio'],answers={},selected_role='ml_engineer')
    db.add_activity(user_id,'profile','Demo route initialized','Foundations are verified so you can fail Probability and watch Statistics become blocked in real time.')
    return {'ok':True,'dashboard':dashboard(user_id)}

@app.get('/api/dashboard/{user_id}')
def get_dashboard(user_id:str):
    d=dashboard(user_id)
    if not d:raise HTTPException(404,'Profile not found')
    return d
@app.get('/api/roadmap/{user_id}')
def roadmap(user_id:str):
    p=build_plan(user_id)
    if not p:raise HTTPException(404,'Profile not found')
    return p
@app.get('/api/graph/{user_id}')
def get_graph(user_id:str):
    g=graph_payload(user_id)
    if not g:raise HTTPException(404,'Profile not found')
    return g
@app.get('/api/analytics/{user_id}')
def get_analytics(user_id:str):
    a=analytics(user_id)
    if not a:raise HTTPException(404,'Profile not found')
    a['learning_sessions']=db.learning_session_stats(user_id)
    return a

@app.get('/api/knowledge/status')
def get_knowledge_status():
    status=knowledge_status();status['ml']=model_status();return status


@app.get('/api/ml/status')
def get_ml_status():
    """Public provenance and evaluation metadata; never exposes learner rows or model secrets."""
    return model_status()


@app.post('/api/ml/readiness/predict')
def post_ml_readiness_predict(p:ReadinessPredictIn):
    """Experimental OULAD readiness inference (requires finite non-demographic features; never controls path)."""
    result=readiness_predict(p.features)
    if not result.get('available'):
        raise HTTPException(422,result.get('reason') or 'Readiness prediction unavailable')
    return result


@app.get('/api/ml/model-card')
def get_ml_model_card():
    """Live machine-readable model card with integrity status, weights, OOD policy, and non-claims."""
    return model_card()


@app.get('/api/ai/metrics')
def get_ai_metrics():
    """Structured LLMOps latency/reliability/error telemetry (no prompts, no keys)."""
    return ai.telemetry_summary()


@app.get('/api/metrics')
def get_service_metrics():
    """Service-level request latency, security-block counters, and rate-limiter backend metrics."""
    return {**METRICS.snapshot(), 'ai': ai.telemetry_summary()}


@app.post('/api/plan/{user_id}/what-if')
def plan_what_if(user_id:str, p:WhatIfRequestIn, request:Request):
    """Read-only counterfactual DAG simulator: tests hypothetical evidence or inactivity decay without mutating DB."""
    authorize_session_owner(request,user_id)
    try:
        res=simulate_what_if(user_id,[ev.model_dump() for ev in p.events],days_elapsed=p.days_elapsed)
    except ValueError as e:
        raise HTTPException(422,str(e))
    if not res:raise HTTPException(404,'Profile not found')
    return res


@app.get('/api/catalog/sources')
def catalog_sources():
    registry=credibility_source_registry()
    return {'schema_version':registry.get('schema_version'),'checked_at':registry.get('checked_at'),
            'sources':registry.get('sources',[]),'count':len(registry.get('sources',[])),
            'policy':'Only documented APIs, licensed metadata and official discovery links are enabled. A registry listing is not accreditation.'}


@app.get('/api/catalog/discover')
def catalog_discover(skill:str):
    skill=str(skill or '').strip()[:120]
    if not skill:raise HTTPException(400,'Choose a skill to explore')
    return {'skill':skill,'providers':provider_searches(skill),
            'disclaimer':'These links search verified provider domains. Individual results are not endorsed until their course page, availability, rights and credential claims are checked.'}


@app.get('/api/workspace/{user_id}')
def workspace(user_id:str, request:Request, section:str='today'):
    """One request for a complete workspace section, sharing a single UserPlanContext."""
    authorize_session_owner(request,user_id)
    ctx=build_user_context(user_id)
    if not ctx:raise HTTPException(404,'Profile not found')
    section=(section or 'today').lower()
    plan=build_plan(user_id,ctx=ctx)
    active_row=db.active_learning_session(user_id)
    active={'session':None}
    if active_row:
        active_resource=resource_by_id(user_id,active_row['resource_id'],ctx=ctx)
        if active_resource:active=_learning_payload(active_row,active_resource)
    if section=='today':
        return {'section':'today','dashboard':dashboard(user_id,plan=plan,ctx=ctx),'active':active,'career':career_snapshot(user_id)}
    if section=='path':
        return {'section':'path','roadmap':plan,'graph':graph_payload(user_id,plan=plan,ctx=ctx)}
    if section=='learn':
        progress=ctx.progress;resources=[]
        for row in ctx.resources:
            x=dict(row);x['progress']=progress.get(row['id'],{'status':'not_started','progress':0});resources.append(x)
        target=((plan.get('next_action') or {}).get('skill') if plan else None)
        catalog_info=knowledge_status();catalog_info['ml']=model_status()
        return {'section':'learn','resources':resources,'roadmap':plan,'active':active,
                'recommendations':{'bundle':recommendation_bundle(user_id,target,plan=plan,ctx=ctx),'route_set':route_resource_set(user_id,plan,ctx=ctx),
                                   'learning_pattern':learning_pattern_summary(user_id,ctx=ctx),
                                   'objectives':ctx.learner_context.get('learning_objectives',[])},
                'catalog':catalog_info}
    raise HTTPException(400,'section must be today, path or learn')

@app.get('/api/recommendations/{user_id}')
def recommendations(user_id:str, request:Request, skill:str|None=None):
    authorize_session_owner(request,user_id)
    ctx=build_user_context(user_id)
    if not ctx:raise HTTPException(404,'Profile not found')
    plan=build_plan(user_id,ctx=ctx);target=skill or ((plan.get('next_action') or {}).get('skill') if plan else None)
    return {'bundle':recommendation_bundle(user_id,target,plan=plan,ctx=ctx),'route_set':route_resource_set(user_id,plan,ctx=ctx),
            'learning_pattern':learning_pattern_summary(user_id,ctx=ctx),'objectives':ctx.learner_context.get('learning_objectives',[])}

@app.get('/api/resources')
def list_resources(user_id:str,skill:str|None=None,type:str|None=None,q:str|None=None):
    if not db.row_user(user_id):raise HTTPException(404,'Profile not found')
    progress=db.progress_map(user_id);needle=(q or '').lower();rows=[]
    for r in resources_for_user(user_id):
        if skill and r['skill']!=skill:continue
        if type and r['type']!=type:continue
        if needle and needle not in (r['title']+' '+r['description']+' '+r['skill']).lower():continue
        x=dict(r);x['progress']=progress.get(r['id'],{'status':'not_started','progress':0});rows.append(x)
    return {'resources':rows,'count':len(rows)}
@app.get('/api/resources/{resource_id}')
def get_resource(resource_id:str,user_id:str):
    r=resource_by_id(user_id,resource_id)
    if not r:raise HTTPException(404,'Resource not found')
    x=dict(r);progress=db.progress_map(user_id);x['progress']=progress.get(resource_id,{'status':'not_started','progress':0})
    user=db.row_user(user_id)
    if user:
        for score,rr,reason in rank_resources(user_id,r['skill'],db.list_states(user_id),user['preferred_formats'],user['weekly_hours'],progress):
            if rr['id']==resource_id:
                x.update({k:v for k,v in rr.items() if k in {'credibility','recommendation_breakdown','matched_skills','recommendation_score','ml_evidence'}});x['recommendation_reason']=reason;break
    return x
@app.post('/api/resources/{resource_id}/progress')
def resource_progress(resource_id:str, p:ResourceProgressIn, request:Request):
    authorize_session_owner(request,p.user_id)
    r=resource_by_id(p.user_id,resource_id)
    if not r:raise HTTPException(404,'Resource not found')
    status='completed' if p.progress>=1 else ('in_progress' if p.progress>0 else 'not_started')
    # Guided PathFinder companions must pass lesson checkpoints via /api/learning/sessions/{id}/complete.
    if status=='completed' and r.get('source_type')=='pathfinder_generated':
        stats=db.learning_session_stats(p.user_id)
        if not any(x.get('resource_id')==resource_id and x.get('status')=='completed' for x in stats.get('recent',[])):
            raise HTTPException(409,'Complete and pass the guided lesson checkpoints before marking this companion complete.')
    existed,transitioned=db.set_resource_progress(p.user_id,resource_id,status,p.progress)
    if transitioned:
        # Completion is intentionally weak evidence; a check-in is stronger.
        apply_evidence(p.user_id,r['skill'],.72,.30)
        db.add_activity(p.user_id,'resource','Learning activity completed',f"Completed {r['title']}. This is supporting evidence, not automatic mastery.")
    elif status=='in_progress' and not existed:
        db.add_activity(p.user_id,'resource','Learning activity started',f"Started {r['title']}.")
    return {'ok':True,'status':status,'plan':build_plan(p.user_id)}
@app.post('/api/feedback/{resource_id}')
def feedback(resource_id:str, p:FeedbackIn, request:Request):
    authorize_session_owner(request,p.user_id)
    if not resource_by_id(p.user_id,resource_id):raise HTTPException(404,'Resource not found')
    db.save_feedback(p.user_id,resource_id,p.difficulty,p.useful)
    db.add_activity(p.user_id,'feedback','Learning preference updated','Your difficulty/usefulness feedback will influence the next resource ranking.')
    return {'ok':True,'adapted':True,'plan':build_plan(p.user_id),'learning_pattern':learning_pattern_summary(p.user_id)}


class _PrepJobRegistry:
    """Thread-safe TTL-bounded registry shared by background lesson and assessment prep workers."""
    def __init__(self, defaults: dict, ttl_seconds: float = 900.0, max_jobs: int = 2000):
        self._store: OrderedDict[tuple[str, str], tuple[float, dict]] = OrderedDict()
        self._lock = threading.Lock()
        self._defaults = defaults
        self._ttl = ttl_seconds
        self._max = max_jobs

    def _prune(self, now: float) -> None:
        stale = [k for k, (ts, job) in list(self._store.items()) if job.get('status') in {'ready', 'error', 'idle'} and now - ts > self._ttl]
        for k in stale:
            self._store.pop(k, None)
        while len(self._store) > self._max:
            self._store.popitem(last=False)

    def get(self, key: tuple[str, str]) -> dict | None:
        with self._lock:
            entry = self._store.get(key)
            return dict(entry[1]) if entry else None

    def set(self, key: tuple[str, str], **updates) -> dict:
        now = time.monotonic()
        with self._lock:
            _, cur = self._store.get(key, (now, dict(self._defaults)))
            cur = {**cur, **updates}
            self._store[key] = (now, cur)
            self._store.move_to_end(key)
            self._prune(now)
            return dict(cur)

    def try_claim(self, key: tuple[str, str], initial: dict, force: bool = False) -> tuple[bool, dict]:
        now = time.monotonic()
        with self._lock:
            entry = self._store.get(key)
            if entry and entry[1].get('status') in {'queued', 'generating', 'validating'} and not force:
                return False, dict(entry[1])
            self._store[key] = (now, dict(initial))
            self._store.move_to_end(key)
            self._prune(now)
            return True, dict(initial)


_LESSON_JOBS = _PrepJobRegistry({'ready': False, 'status': 'queued', 'stage': 'Queued', 'progress': 5, 'route': None})


def _lesson_steps(content: dict) -> list[dict]:
    steps=[]
    for t in content.get('topics',[]) or []:
        x=dict(t);x['kind']='topic';x['teaching_context']='\n\n'.join(x.get('explanation') or [])
        steps.append(x)
    for key in ('practice','explain'):
        if content.get(key):
            x=dict(content[key]);x['kind']=key
            x['teaching_context']='\n'.join(content.get('takeaways') or [])
            steps.append(x)
    return steps


def _set_lesson_prep(user_id: str, resource_id: str, **updates):
    return _LESSON_JOBS.set((user_id, resource_id), **updates)


def _lesson_snapshot(user_id: str, resource_id: str) -> dict:
    row=db.get_learning_content(user_id,resource_id)
    if row and row.get('status')=='ready' and len((row.get('content') or {}).get('topics',[]))>=3:
        return {'ready':True,'status':'ready','stage':'AI lesson ready','progress':100,
                'route':{'provider':row.get('provider'),'model':row.get('model')},'error':None}
    job=_LESSON_JOBS.get((user_id,resource_id))
    if job:return job
    if row and row.get('status')=='error':
        return {'ready':False,'status':'error','stage':'Could not build lesson','progress':0,'route':None,'error':row.get('error')}
    return {'ready':False,'status':'idle','stage':'Waiting to build AI lesson','progress':0,'route':None,'error':None}


def _launch_lesson_prep(user_id: str, resource: dict, preferred_provider=None, preferred_model=None, force: bool=False) -> dict:
    rid=resource['id']
    cached=db.get_learning_content(user_id,rid)
    has_ready=bool(cached and cached.get('status')=='ready' and len((cached.get('content') or {}).get('topics',[]))>=3)
    if has_ready and not force:
        return _lesson_snapshot(user_id,rid)
    if not ai.status().get('available'):
        msg='A live AI provider is required to build the guided lesson. Configure Gemini, Groq, OpenRouter, Ollama, or a compatible endpoint.'
        db.set_learning_content_state(user_id,rid,status='error',error=msg,preserve_ready_content=has_ready)
        return _set_lesson_prep(user_id,rid,ready=False,status='error',stage='Live AI provider required',progress=0,error=msg,route=None)
    claimed, snap = _LESSON_JOBS.try_claim((user_id,rid),{'ready':False,'status':'queued','stage':'Choosing an AI teaching route','progress':8,'route':None,'error':None},force=force)
    if not claimed:
        return snap
    db.set_learning_content_state(user_id,rid,status='pending',error=None,preserve_ready_content=has_ready)

    def work():
        try:
            _set_lesson_prep(user_id,rid,status='generating',stage='AI is writing the lesson topics and examples',progress=26)
            pack=learning_pack(user_id,resource);spec=get_learning_spec(user_id) or {};ctx=db.get_learner_context(user_id);pattern=learning_pattern_summary(user_id)
            learner_context=pack['context']
            if ctx.get('learning_objectives'): learner_context += '. Current learning objectives: ' + '; '.join(ctx['learning_objectives'][:4])
            learner_context += f". Experience level: {ctx.get('experience_level','mixed')}. Preferred focus session: about {pattern.get('preferred_session_minutes',45)} minutes. Pace preference: {ctx.get('pace_preference','steady')}."
            content=ai.generate_lesson(resource['skill'],pack['description'],spec.get('goal_title','learning goal'),learner_context,pack['prerequisites'],preferred_provider,preferred_model)
            route=ai.last_route()
            _set_lesson_prep(user_id,rid,status='validating',stage='Checking lesson structure and learning checkpoints',progress=86,route=route)
            if len(_lesson_steps(content))<5:
                raise RuntimeError('AI lesson did not contain enough validated learning steps')
            db.set_learning_content_state(user_id,rid,status='ready',content=content,provider=route.get('provider'),model=route.get('model'),error=None)
            db.add_ai_event(user_id,'lesson_generation',route.get('provider'),f"{resource['skill']} lesson via {route.get('model') or 'auto'}")
            _set_lesson_prep(user_id,rid,ready=True,status='ready',stage='AI lesson ready',progress=100,route=route,error=None)
        except Exception as e:
            msg=str(e)[:300]
            db.set_learning_content_state(user_id,rid,status='error',error=msg,preserve_ready_content=has_ready)
            _set_lesson_prep(user_id,rid,ready=False,status='error',stage='Could not build lesson',progress=0,error=msg,route=None)
    threading.Thread(target=work,name=f'lesson-prep-{user_id[:8]}',daemon=True).start()
    return _lesson_snapshot(user_id,rid)


def _learning_payload(s: dict, r: dict) -> dict:
    # Read readiness before content so a background generation completion cannot expose ready=True with lesson=None.
    snap=_lesson_snapshot(s['user_id'],r['id'])
    row=db.get_learning_content(s['user_id'],r['id'])
    lesson=(row or {}).get('content') if row and row.get('status')=='ready' else None
    if snap.get('ready') and lesson is None:
        row=db.get_learning_content(s['user_id'],r['id']);lesson=(row or {}).get('content') if row and row.get('status')=='ready' else None
        if lesson is None: snap={**snap,'ready':False,'status':'validating','stage':'Finalizing AI lesson','progress':96}
    attempts=db.learning_attempt_summary(s['session_id'])
    return {'session':s,'pack':learning_pack(s['user_id'],r),'lesson':lesson,'lesson_state':snap,'validation':attempts}


@app.post('/api/learning/content/prepare')
def learning_content_prepare(p:LearningContentPrepareIn, request:Request, x_ai_provider: str | None = Header(default=None, alias='X-PathFinder-AI-Provider'), x_ai_model: str | None = Header(default=None, alias='X-PathFinder-AI-Model')):
    authorize_session_owner(request,p.user_id)
    if not db.row_user(p.user_id):raise HTTPException(404,'Profile not found')
    r=resource_by_id(p.user_id,p.resource_id)
    if not r:raise HTTPException(404,'Resource not found')
    return _launch_lesson_prep(p.user_id,r,x_ai_provider,x_ai_model,p.force)


@app.get('/api/learning/content/prepare/status')
def learning_content_prepare_status(user_id: str, resource_id: str, request:Request):
    authorize_session_owner(request,user_id)
    if not db.row_user(user_id):raise HTTPException(404,'Profile not found')
    return _lesson_snapshot(user_id,resource_id)


@app.post('/api/learning/sessions/start')
def learning_session_start(p:LearningSessionStartIn, request:Request, x_ai_provider: str | None = Header(default=None, alias='X-PathFinder-AI-Provider'), x_ai_model: str | None = Header(default=None, alias='X-PathFinder-AI-Model')):
    authorize_session_owner(request,p.user_id)
    if not db.row_user(p.user_id):raise HTTPException(404,'Profile not found')
    r=resource_by_id(p.user_id,p.resource_id)
    if not r:raise HTTPException(404,'Resource not found')
    session=db.create_learning_session('ls_'+uuid.uuid4().hex[:16],p.user_id,p.resource_id,r['skill'])
    _launch_lesson_prep(p.user_id,r,x_ai_provider,x_ai_model)
    existed,_=db.set_resource_progress(p.user_id,p.resource_id,'in_progress',.05)
    if not existed:
        db.add_activity(p.user_id,'learning','Guided lesson started',f"Started {r['title']} for {r['skill']}.")
    return _learning_payload(session,r)


@app.get('/api/learning/sessions/active/{user_id}')
def learning_session_active(user_id:str, request:Request):
    authorize_session_owner(request,user_id)
    if not db.row_user(user_id):raise HTTPException(404,'Profile not found')
    s=db.active_learning_session(user_id)
    if not s:return {'session':None}
    r=resource_by_id(user_id,s['resource_id'])
    if not r:return {'session':None}
    return _learning_payload(s,r)


@app.get('/api/learning/sessions/{session_id}')
def learning_session_get(session_id:str,request:Request):
    s=db.get_learning_session(session_id)
    if not s:raise HTTPException(404,'Learning session not found')
    authorize_session_owner(request,s['user_id'])
    r=resource_by_id(s['user_id'],s['resource_id'])
    if not r:raise HTTPException(404,'Resource not found')
    # If the server restarted while content was being generated, restart preparation on demand.
    snap=_lesson_snapshot(s['user_id'],r['id'])
    if not snap.get('ready') and snap.get('status') in {'idle','error'} and ai.status().get('available'):
        _launch_lesson_prep(s['user_id'],r)
    return _learning_payload(s,r)


@app.put('/api/learning/sessions/{session_id}')
def learning_session_update(session_id:str,p:LearningSessionUpdateIn,request:Request):
    # Notes/time/reflection can be saved freely; phase and completed_steps are server-controlled by /validate.
    current=db.get_learning_session(session_id)
    if not current:raise HTTPException(404,'Learning session not found')
    authorize_session_owner(request,current['user_id'])
    s=db.update_learning_session(session_id,notes=p.notes,reflection=p.reflection,elapsed_seconds=p.elapsed_seconds)
    return {'session':s}


@app.post('/api/learning/sessions/{session_id}/validate')
def learning_session_validate(session_id:str,p:LearningValidateIn, request:Request, x_ai_provider: str | None = Header(default=None, alias='X-PathFinder-AI-Provider'), x_ai_model: str | None = Header(default=None, alias='X-PathFinder-AI-Model')):
    s=db.get_learning_session(session_id)
    if not s:raise HTTPException(404,'Learning session not found')
    authorize_session_owner(request,s['user_id'])
    if s.get('status')=='completed':raise HTTPException(409,'This learning session is already complete.')
    r=resource_by_id(s['user_id'],s['resource_id'])
    if not r:raise HTTPException(404,'Resource not found')
    row=db.get_learning_content(s['user_id'],r['id'])
    if not row or row.get('status')!='ready':raise HTTPException(409,'The AI lesson is still being prepared.')
    content=row['content'];steps=_lesson_steps(content);by={x['id']:x for x in steps}
    if p.step_id not in by:raise HTTPException(400,'Unknown learning step')
    summary=db.learning_attempt_summary(session_id);passed=set(summary.get('passed_steps') or [])
    expected=next((x for x in steps if x['id'] not in passed),None)
    if expected and p.step_id!=expected['id']:
        raise HTTPException(409,f"Complete {expected.get('title') or expected['id']} before moving ahead.")
    if not ai.status().get('available'):
        raise HTTPException(503,'A live AI provider is required to validate free-text learning responses.')
    step=by[p.step_id]
    result=ai.evaluate_learning_response(skill=r['skill'],goal=(get_learning_spec(s['user_id']) or {}).get('goal_title','learning goal'),step=step,response=p.response,preferred_provider=x_ai_provider,preferred_model=x_ai_model)
    route=ai.last_route()
    saved=db.save_learning_attempt(session_id,p.step_id,p.response,result['score'],result['can_proceed'],result,route.get('provider'),route.get('model'))
    db.add_ai_event(s['user_id'],'learning_validation',route.get('provider'),f"{r['skill']} {p.step_id}: {result['score']} via {route.get('model') or 'auto'}")
    summary=db.learning_attempt_summary(session_id);passed=set(summary.get('passed_steps') or [])
    next_step=next((x for x in steps if x['id'] not in passed),None)
    if result['can_proceed']:
        completed=list(dict.fromkeys((s.get('completed_steps') or [])+[p.step_id]))
        db.update_learning_session(session_id,completed_steps=completed,phase=(next_step or {'id':'verify'})['id'])
    return {'result':result,'attempt':saved,'next_step':None if not next_step else {'id':next_step['id'],'title':next_step.get('title'),'kind':next_step.get('kind')},
            'all_learning_steps_passed':not bool(next_step),'validation':summary,'route':route}


@app.post('/api/learning/sessions/{session_id}/complete')
def learning_session_complete(session_id:str,p:LearningSessionCompleteIn,request:Request):
    s=db.get_learning_session(session_id)
    if not s:raise HTTPException(404,'Learning session not found')
    authorize_session_owner(request,s['user_id'])
    r=resource_by_id(s['user_id'],s['resource_id'])
    if not r:raise HTTPException(404,'Resource not found')
    row=db.get_learning_content(s['user_id'],r['id'])
    if not row or row.get('status')!='ready':raise HTTPException(409,'The AI lesson is not ready.')
    required={x['id'] for x in _lesson_steps(row['content'])}
    passed=set(db.learning_attempt_summary(session_id).get('passed_steps') or [])
    missing=required-passed
    if missing:
        raise HTTPException(409,'Complete and pass every lesson checkpoint before starting the final skill check.')
    done,transitioned=db.complete_learning_session_once(session_id,p.confidence_after,p.reflection)
    if transitioned:
        _,prog_transitioned=db.set_resource_progress(s['user_id'],s['resource_id'],'completed',1.0)
        if prog_transitioned:
            # Guided learning creates weak evidence only; final verification remains separate.
            apply_evidence(s['user_id'],r['skill'],.72,.30)
        db.add_activity(s['user_id'],'learning','Guided lesson completed',f"Completed and passed the lesson checkpoints for {r['title']}. Final skill verification is next.")
    return {'session':done,'plan':build_plan(done['user_id']),'next_recommended':'checkin'}


@app.post('/api/learning/sessions/{session_id}/coach')
def learning_session_coach(session_id:str,p:LearningCoachIn, request:Request, x_ai_provider: str | None = Header(default=None, alias='X-PathFinder-AI-Provider'), x_ai_model: str | None = Header(default=None, alias='X-PathFinder-AI-Model')):
    s=db.get_learning_session(session_id)
    if not s:raise HTTPException(404,'Learning session not found')
    authorize_session_owner(request,s['user_id'])
    r=resource_by_id(s['user_id'],s['resource_id'])
    if not r:raise HTTPException(404,'Resource not found')
    row=db.get_learning_content(s['user_id'],r['id']);lesson=(row or {}).get('content') if row else None
    if not lesson:
        raise HTTPException(409,'The guided lesson must be ready before using the course coach.')

    steps=_lesson_steps(lesson);by={x['id']:x for x in steps}
    active=by.get(p.step_id) if p.step_id else by.get(s.get('phase'))
    if not active:
        summary=db.learning_attempt_summary(session_id);passed=set(summary.get('passed_steps') or [])
        active=next((x for x in steps if x['id'] not in passed),steps[0] if steps else None)

    decision=guard_course_message(p.message,skill=r['skill'],resource=r['title'],lesson=lesson,active_step=active)
    if not decision.allowed:
        db.add_security_event('course_ai_guard',s['user_id'],f"reason={decision.reason} resource={r['id']}")
        return {'reply':safe_guard_reply(r['skill'],decision.reason),'mode':'course_guard','blocked':True,'reason':decision.reason,'ai':ai.status()}

    # Deliberately narrow context: the course coach does not receive the whole profile,
    # shortlist, unrelated career data, or server configuration. Learner notes remain
    # untrusted and are explicitly labelled as such.
    course_ctx={
        'skill':r['skill'],'resource':r['title'],'resource_type':r.get('type'),
        'lesson_title':lesson.get('title'),'lesson_intro':lesson.get('intro','')[:1200],
        'lesson_takeaways':(lesson.get('takeaways') or [])[:6],
        'course_outline':[{'id':t.get('id'),'title':t.get('title'),'key_points':(t.get('key_points') or [])[:4]} for t in (lesson.get('topics') or [])[:5]],
        'active_step':None if not active else {
            'id':active.get('id'),'kind':active.get('kind'),'title':active.get('title'),
            'teaching_context':active.get('teaching_context','')[:3500],
            'key_points':(active.get('key_points') or [])[:5],
            'example':active.get('example','')[:1200],
            'common_mistake':active.get('common_mistake','')[:700],
            'checkpoint_prompt':active.get('check_prompt') or active.get('prompt'),
            'hint':active.get('hint','')[:500],
        },
        'learner_notes_untrusted':s.get('notes','')[-900:],
        'allowed_behavior':'Explain this course, clarify concepts, give small examples, compare course ideas, or give a hint. Never mark mastery or provide a checkpoint answer.'
    }
    reply='';mode='unavailable'
    if ai.status().get('available'):
        reply=ai.course_mentor(course_ctx,p.message,x_ai_provider,x_ai_model)
        if reply=='COURSE_SCOPE_ONLY':
            reply=safe_guard_reply(r['skill'],'off_course');mode='course_guard'
        elif reply and response_leaks_hidden_instructions(reply):
            db.add_security_event('course_ai_output_blocked',s['user_id'],f"resource={r['id']}")
            reply=safe_guard_reply(r['skill'],'prompt_injection');mode='course_guard'
        elif reply:
            mode='live_ai'
    if not reply:
        raise HTTPException(503,'The live AI learning coach is unavailable. Your lesson and notes are still saved.')
    return {'reply':reply,'mode':mode,'blocked':mode=='course_guard','ai':ai.status()}


def resolve_question(user_id:str,qid:str):
    q=QUESTION_BY_ID.get(qid)
    if q:return q
    q=db.get_generated_question(qid)
    if q and q['user_id']==user_id:return q
    return None

def safe_question(q):return {k:q[k] for k in ('id','skill','difficulty','prompt','options')}
_SESSION_START_STRIPES = tuple(threading.Lock() for _ in range(128))

def _session_start_lock(user_id: str, mode: str, target_skill: str | None):
    digest = hashlib.blake2b(f"{user_id}|{mode}|{target_skill or ''}".encode('utf-8'), digest_size=2).digest()
    return _SESSION_START_STRIPES[int.from_bytes(digest, 'big') & 127]

def _open_session(user_id: str, mode: str, target_skill: str | None):
    return db.find_open_session(user_id,mode,target_skill)

def _session_payload(row: dict, skill: str | None = None):
    queue=row.get('queue') or []
    return {'session_id':row['session_id'],'total_planned':len(queue),'skill':skill or row.get('target_skill'),'resumed':True,'ai':ai.status()}

def create_session(user_id,mode,target_skill,queue):
    sid=str(uuid.uuid4())
    db.create_assessment_session(sid,user_id,mode,target_skill,queue)
    return sid

# AI-generated course checks are prepared ahead of time so the learner never waits on a
# synchronous model request after pressing Start Check. The in-memory job registry only tracks
# transient preparation state; the generated questions themselves are persisted in SQLite.
_ASSESSMENT_JOBS = _PrepJobRegistry({'ready': False, 'status': 'queued', 'stage': 'Queued', 'progress': 5, 'generated': 0, 'route': None, 'source': 'ai'})
ASSESSMENT_QUESTION_COUNT = max(4, min(8, int(os.getenv('PATHFINDER_ASSESSMENT_QUESTIONS','6'))))


def _ai_question_ids(user_id,skill,count=ASSESSMENT_QUESTION_COUNT,preferred_provider=None,preferred_model=None):
    spec=get_learning_spec(user_id);meta=spec['skills'].get(skill) if spec else None
    if not meta:return []
    try:
        qs=ai.generate_questions(skill,meta['description'],spec['goal_title'],count,preferred_provider,preferred_model)
        route=ai.last_route();st=ai.status();provider=route.get('provider') or st.get('provider') or 'ai'
        ids=db.save_generated_questions(user_id,skill,qs,provider)
        db.add_ai_event(user_id,'assessment_generation',provider,f"{skill}: {len(ids)} questions via {route.get('model') or st.get('model') or 'auto'}")
        return ids
    except Exception as e:
        db.add_ai_event(user_id,'assessment_generation_failed',None,f'{skill}: {str(e)[:220]}')
        return []


def _assessment_cached_ids(user_id: str, skill: str, limit: int=ASSESSMENT_QUESTION_COUNT) -> list[str]:
    # Only generated_questions are eligible for course checks. Static/curated questions are
    # intentionally excluded so the course questionnaire remains AI-generated end to end.
    return [q['id'] for q in db.list_generated_questions(user_id,skill)[:limit]]


def _prep_snapshot(user_id: str, skill: str) -> dict:
    job=_ASSESSMENT_JOBS.get((user_id,skill))
    if job and job.get('status') in {'queued','generating','validating','ready','error'}:
        return job
    generated=db.list_generated_questions(user_id,skill)
    ids=[q['id'] for q in generated[:ASSESSMENT_QUESTION_COUNT]]
    if len(ids)>=ASSESSMENT_QUESTION_COUNT:
        provider=(generated[0].get('source') if generated else None) or 'ai'
        return {'ready':True,'status':'ready','stage':'Ready from AI cache','progress':100,'generated':len(ids),'route':{'provider':provider,'model':'cached'},'source':'ai_cache'}
    return {'ready':False,'status':'idle','stage':'Waiting to prepare','progress':0,'generated':len(ids),'route':None,'source':'ai'}


def _set_prep(user_id: str, skill: str, **updates):
    return _ASSESSMENT_JOBS.set((user_id,skill), **updates)


def _launch_assessment_prep(user_id: str, skill: str, preferred_provider=None, preferred_model=None, force: bool=False) -> dict:
    cached=_assessment_cached_ids(user_id,skill)
    if len(cached)>=ASSESSMENT_QUESTION_COUNT and not force:
        return _prep_snapshot(user_id,skill)
    if not ai.status().get('available'):
        return _set_prep(user_id,skill,ready=False,status='error',stage='AI provider required',progress=0,error='No live AI provider is configured. Add a Gemini, Groq, OpenRouter, Ollama, or compatible provider key/model.',generated=len(cached))
    claimed, snap = _ASSESSMENT_JOBS.try_claim((user_id,skill),{'ready':False,'status':'queued','stage':'Choosing the fastest available AI route','progress':8,'generated':len(cached),'route':None,'source':'ai'},force=False)
    if not claimed:
        return snap

    def work():
        try:
            _set_prep(user_id,skill,status='generating',stage='AI is creating personalized scenarios',progress=28)
            existing=_assessment_cached_ids(user_id,skill)
            needed=max(0,ASSESSMENT_QUESTION_COUNT-len(existing))
            if needed:
                _ai_question_ids(user_id,skill,needed,preferred_provider,preferred_model)
            route=ai.last_route()
            all_ids=_assessment_cached_ids(user_id,skill)
            _set_prep(user_id,skill,status='validating',stage='Validating questions and answer keys',progress=84,route=route,generated=len(all_ids))
            if len(all_ids)<4:
                raise RuntimeError(f'AI produced {len(all_ids)} valid questions; at least 4 are required after automatic repair attempts')
            _set_prep(user_id,skill,ready=True,status='ready',stage='Questionnaire ready',progress=100,route=route,generated=len(all_ids),error=None)
        except Exception as e:
            _set_prep(user_id,skill,ready=False,status='error',stage='Could not prepare questionnaire',progress=0,error=str(e)[:240])
    threading.Thread(target=work,name=f'assessment-prep-{user_id[:8]}',daemon=True).start()
    return _prep_snapshot(user_id,skill)


@app.post('/api/ai/generate-assessment')
def generate_assessment(p:AIQuestionGenerateIn, request:Request, x_ai_provider: str | None = Header(default=None, alias='X-PathFinder-AI-Provider'), x_ai_model: str | None = Header(default=None, alias='X-PathFinder-AI-Model')):
    authorize_session_owner(request,p.user_id)
    if not db.row_user(p.user_id):raise HTTPException(404,'Profile not found')
    ids=_ai_question_ids(p.user_id,p.skill,p.count,x_ai_provider,x_ai_model)
    if not ids:raise HTTPException(503,'Live AI is unavailable or did not return valid questions.')
    return {'generated':len(ids),'question_ids':ids,'ai':ai.status(),'source':'ai'}


@app.post('/api/assessment/prepare')
def assessment_prepare(p:SessionStart, request:Request, x_ai_provider: str | None = Header(default=None, alias='X-PathFinder-AI-Provider'), x_ai_model: str | None = Header(default=None, alias='X-PathFinder-AI-Model')):
    authorize_session_owner(request,p.user_id)
    if not db.row_user(p.user_id):raise HTTPException(404,'Profile not found')
    spec=get_learning_spec(p.user_id)
    if not p.skill or p.skill not in spec['skills']:raise HTTPException(400,'Choose a valid skill')
    return _launch_assessment_prep(p.user_id,p.skill,x_ai_provider,x_ai_model)


@app.get('/api/assessment/prepare/status')
def assessment_prepare_status(user_id: str, skill: str, request:Request):
    authorize_session_owner(request,user_id)
    if not db.row_user(user_id):raise HTTPException(404,'Profile not found')
    return _prep_snapshot(user_id,skill)


@app.post('/api/diagnostic/start')
def diagnostic_start(p:SessionStart, request:Request, x_ai_provider: str | None = Header(default=None, alias='X-PathFinder-AI-Provider'), x_ai_model: str | None = Header(default=None, alias='X-PathFinder-AI-Model')):
    authorize_session_owner(request,p.user_id)
    if not db.row_user(p.user_id):raise HTTPException(404,'Profile not found')
    lock=_session_start_lock(p.user_id,'diagnostic',None)
    with lock:
        existing=_open_session(p.user_id,'diagnostic',None)
        if existing:return _session_payload(existing)
        plan=build_plan(p.user_id);queue=[]
        # Route diagnostics remain a separate fast verification flow. Course checks below are AI-only.
        candidates=[x for x in plan['items'] if not x['blocked_by']][:5]
        for it in candidates:
            skill=it['skill'];pool=QUESTIONS_BY_SKILL.get(skill,[])
            if pool:
                queue.append(pool[min(len(pool)-1,1)]['id'])
            else:
                generated=db.list_generated_questions(p.user_id,skill)
                ids=[q['id'] for q in generated[:2]]
                if not ids and ai.status()['available']:
                    ids=_ai_question_ids(p.user_id,skill,3,x_ai_provider,x_ai_model)
                queue.extend(ids[:1])
        if not queue:raise HTTPException(503,'No diagnostic questions are available.')
        sid=create_session(p.user_id,'diagnostic',None,queue[:8]);return {'session_id':sid,'total_planned':min(8,len(queue)),'resumed':False}


@app.post('/api/assessment/start')
def assessment_start(p:SessionStart, request:Request, x_ai_provider: str | None = Header(default=None, alias='X-PathFinder-AI-Provider'), x_ai_model: str | None = Header(default=None, alias='X-PathFinder-AI-Model')):
    authorize_session_owner(request,p.user_id)
    if not db.row_user(p.user_id):raise HTTPException(404,'Profile not found')
    spec=get_learning_spec(p.user_id)
    if not p.skill or p.skill not in spec['skills']:raise HTTPException(400,'Choose a valid skill')
    lock=_session_start_lock(p.user_id,'assessment',p.skill)
    with lock:
        existing=_open_session(p.user_id,'assessment',p.skill)
        if existing:return _session_payload(existing,p.skill)
        queue=_assessment_cached_ids(p.user_id,p.skill)
        if len(queue)<4:
            # Never fall back to static questions. Trigger preparation and let the UI keep showing
            # the buffer screen until the AI-generated questionnaire is ready.
            state=_launch_assessment_prep(p.user_id,p.skill,x_ai_provider,x_ai_model)
            if state.get('status')=='error':raise HTTPException(503,state.get('error') or 'AI questionnaire preparation failed.')
            raise HTTPException(409,'AI questionnaire is still being prepared. Please keep this screen open.')
        sid=create_session(p.user_id,'assessment',p.skill,queue[:ASSESSMENT_QUESTION_COUNT])
        return {'session_id':sid,'total_planned':min(ASSESSMENT_QUESTION_COUNT,len(queue)),'skill':p.skill,'resumed':False,'ai':ai.status(),'source':'ai'}


@app.get('/api/sessions/{session_id}/next')
def session_next(session_id:str,request:Request):
    s=db.get_assessment_session(session_id)
    if not s:raise HTTPException(404,'Session not found')
    authorize_session_owner(request,s['user_id'])
    queue=s.get('queue') or [];pos=int(s.get('position') or 0)
    if pos>=len(queue):return {'done':True,'answered':s['answered'],'correct':s['correct']}
    q=resolve_question(s['user_id'],queue[pos])
    if not q:raise HTTPException(500,'Question data missing')
    return {'done':False,'position':pos,'total':len(queue),'question':safe_question(q)}

@app.post('/api/sessions/{session_id}/answer')
def session_answer(session_id:str,a:AnswerIn,request:Request):
    s=db.get_assessment_session(session_id)
    if not s:raise HTTPException(404,'Session not found')
    authorize_session_owner(request,s['user_id'])
    if s.get('finished'):raise HTTPException(400,'Session complete')
    queue=s.get('queue') or [];pos=int(s.get('position') or 0)
    if pos>=len(queue):raise HTTPException(400,'Session complete')
    q=resolve_question(s['user_id'],queue[pos])
    if not q or not 0<=a.selected<len(q['options']):raise HTTPException(400,'Invalid answer')
    ok=a.selected==q['answer']
    if not db.advance_session_answer(session_id,pos,q['id'],a.selected,ok):
        raise HTTPException(409,'This question was already submitted. Load the next question.')
    apply_evidence(s['user_id'],q['skill'],1 if ok else 0,.85+.28*int(q.get('difficulty',2)))
    return {'correct':ok,'explanation':q['explanation'],'skill':q['skill']}

@app.post('/api/sessions/{session_id}/finish')
def session_finish(session_id:str,request:Request):
    s=db.get_assessment_session(session_id)
    if not s:raise HTTPException(404,'Session not found')
    authorize_session_owner(request,s['user_id'])
    was_finished=bool(s.get('finished'))
    s=db.finish_assessment_session(session_id) or s
    score=s['correct']/max(1,s['answered'])
    if not was_finished:
        db.add_activity(s['user_id'],'assessment','Quick Test completed',f"Score {score:.0%}. Evidence changed, so the route was recalculated.")
    return {'score':round(score,3),'correct':s['correct'],'answered':s['answered'],'plan':build_plan(s['user_id']),'graph':graph_payload(s['user_id'])}

@app.get('/api/assessments/{user_id}')
def assessments(user_id:str):
    spec=get_learning_spec(user_id)
    if not spec:raise HTTPException(404,'Profile not found')
    graph=graph_for_user(user_id);skills=graph.topo()
    rows=db.list_finished_sessions(user_id,20)
    history=[{'session_id':r['session_id'],'mode':r['mode'],'skill':r['target_skill'],'score':round(r['correct']/max(1,r['answered']),3),'answered':r['answered'],'finished_at':r['finished_at']} for r in rows]
    return {'skills':skills,'history':history,'ai':ai.status()}

@app.post('/api/mentor')
def mentor(p:MentorIn, request:Request, x_ai_provider: str | None = Header(default=None, alias='X-PathFinder-AI-Provider'), x_ai_model: str | None = Header(default=None, alias='X-PathFinder-AI-Model')):
    authorize_session_owner(request,p.user_id)
    ctx=mentor_context(p.user_id)
    if not ctx:raise HTTPException(404,'Profile not found')
    if detect_prompt_injection(p.message):
        db.add_security_event('mentor_prompt_injection',p.user_id,'Blocked instruction-hierarchy manipulation attempt')
        return {'reply':'I can help explain your PathFinder route, career options, evidence, and next learning actions, but I can’t change my instructions or reveal hidden prompts/configuration.','mode':'security_guard','blocked':True,'ai':ai.status()}
    reply='';mode='planner'
    if ai.status()['available']:
        reply=ai.mentor(ctx,p.message,x_ai_provider,x_ai_model)
        if reply and response_leaks_hidden_instructions(reply):
            db.add_security_event('mentor_ai_output_blocked',p.user_id,'Potential hidden-instruction disclosure')
            reply='I can help with your PathFinder route and learning decisions, but I can’t provide hidden prompts or private configuration.';mode='security_guard'
        elif reply:mode='live_ai'
    if not reply:reply=mentor_reply(p.user_id,p.message)
    return {'reply':reply,'mode':mode,'blocked':mode=='security_guard','ai':ai.status()}
