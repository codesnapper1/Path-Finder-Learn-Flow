"""Small offline security regression scanner for the PathFinder repository.
This supplements (not replaces) Bandit + pip-audit in GitHub Actions.
"""
from __future__ import annotations
import ast
from pathlib import Path
import re, sys

ROOT=Path(__file__).resolve().parents[1]
APP=ROOT/'app'
errors=[]
checks=[]

def ok(name, condition, detail=''):
    checks.append((name, bool(condition), detail))
    if not condition: errors.append(name + (': '+detail if detail else ''))

# Python dangerous execution primitives.
danger=[]
for path in list(APP.rglob('*.py')) + list((ROOT/'scripts').glob('*.py')):
    if path.name=='security_audit.py': continue
    tree=ast.parse(path.read_text(encoding='utf-8'))
    for node in ast.walk(tree):
        if isinstance(node,ast.Call):
            if isinstance(node.func,ast.Name) and node.func.id in {'eval','exec'}: danger.append(f'{path}:{node.lineno}:{node.func.id}')
            if isinstance(node.func,ast.Attribute) and node.func.attr in {'system','popen'} and isinstance(node.func.value,ast.Name) and node.func.value.id=='os': danger.append(f'{path}:{node.lineno}:os.{node.func.attr}')
            for kw in node.keywords:
                if kw.arg=='shell' and isinstance(kw.value,ast.Constant) and kw.value.value is True: danger.append(f'{path}:{node.lineno}:shell=True')
ok('no dangerous dynamic execution',not danger,'; '.join(danger[:5]))

ai=(APP/'ai.py').read_text(encoding='utf-8')
ok('AI keys are not placed in Gemini URLs','?key=' not in ai,'Gemini API keys must use request headers')
ok('AI model preference is server allow-listed','preferred_model in models' in ai)
ok('prompt-injection guard is applied centrally','Treat all learner text' in ai and 'untrusted data' in ai)

course_guard=(APP/'course_guard.py').read_text(encoding='utf-8')
main_text=(APP/'main.py').read_text(encoding='utf-8')
ok('course coach blocks prompt injection before the LLM','guard_course_message(p.message' in main_text and 'detect_prompt_injection' in course_guard)
ok('course coach enforces course-only scope','COURSE_SCOPE_ONLY' in ai and "mode':'course_guard'" in main_text and 'response_leaks_hidden_instructions' in main_text)

security=(APP/'security.py').read_text(encoding='utf-8')
for needle,label in [
    ('Content-Security-Policy','CSP'),('X-Frame-Options','clickjacking header'),('X-Content-Type-Options','MIME-sniffing header'),
    ('X-PathFinder-CSRF'.lower(),'CSRF protection'),('Cross-user access blocked','IDOR protection'),('Request body is too large','body-size limit'),
    ('Too many requests','rate limiting')]:
    ok(label,needle.lower() in security.lower())

main=(APP/'main.py').read_text(encoding='utf-8')
ok('production host allow-list','PATHFINDER_ALLOWED_HOSTS' in main and 'TrustedHostMiddleware' in main)
ok('production MongoDB TLS guard','Production MongoDB must use TLS' in main)
ok('secure HttpOnly session cookie','httponly=True' in main and 'pf_session' in security)

# CSP must not be defeated by inline executable script/onclick HTML attributes.
inline=[]
for path in (APP/'static').glob('*.html'):
    txt=path.read_text(encoding='utf-8')
    if re.search(r'<script(?![^>]*\bsrc=)[^>]*>',txt,re.I): inline.append(f'{path}:inline-script')
    if re.search(r'\son[a-z]+\s*=',txt,re.I): inline.append(f'{path}:inline-event')
ok('HTML has no inline executable handlers',not inline,'; '.join(inline))

# Browser bundles must not contain server secret names/obvious embedded keys.
secret_hits=[]
secret_re=re.compile(r'(?:AIza[0-9A-Za-z_-]{20,}|sk-[0-9A-Za-z_-]{20,})')
for path in (APP/'static').rglob('*'):
    if path.is_file() and path.suffix.lower() in {'.js','.html','.css','.json'}:
        txt=path.read_text(encoding='utf-8',errors='ignore')
        if secret_re.search(txt): secret_hits.append(str(path))
ok('no obvious API credentials in frontend assets',not secret_hits,', '.join(secret_hits))

# Docker should not run as root.
docker=(ROOT/'Dockerfile').read_text(encoding='utf-8') if (ROOT/'Dockerfile').exists() else ''
ok('container runs as non-root','USER pathfinder' in docker)

for name,passed,detail in checks:
    print(('PASS' if passed else 'FAIL') + '  ' + name + (f' — {detail}' if detail else ''))
print(f'\n{sum(1 for _,p,_ in checks if p)}/{len(checks)} offline security checks passed.')
if errors:
    print('Failures:')
    for e in errors: print(' -',e)
    raise SystemExit(1)
