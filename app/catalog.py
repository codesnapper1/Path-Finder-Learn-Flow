from __future__ import annotations

from .knowledge import skill_map as _skill_map, prerequisite_edges as _prerequisite_edges, resource_catalog as _resource_catalog, knowledge_mode as _knowledge_mode
from urllib.parse import urlparse as _urlparse

# Core recommendation knowledge is data-driven. Edit/import JSON under data/, not Python constants.
SKILLS = {name: row.get("description", "") for name, row in _skill_map().items()}
PREREQUISITES = {}
for _edge in _prerequisite_edges():
    if not _edge.get("drives_path", True):
        continue
    PREREQUISITES.setdefault(_edge["to"], {})[_edge["from"]] = float(_edge.get("threshold", .58))

# Legacy/demo route data is loaded from a data file; normal Career Pathfinder discovery is dynamic.
import json as _json
from pathlib import Path as _Path
_ROUTES_PATH = _Path(__file__).resolve().parent.parent / 'data' / 'demo_routes.json'
ROLES = _json.loads(_ROUTES_PATH.read_text(encoding='utf-8')) if _knowledge_mode()!='dynamic' and _ROUTES_PATH.exists() else {}



# Human-authored assessment items. Difficulty: 1 beginner, 2 intermediate, 3 advanced.
QUESTIONS = [
    {"id":"q_pf_1","skill":"Programming Fundamentals","difficulty":1,"prompt":"Which construct is best for repeating an operation while a condition remains true?","options":["A loop","A class","A comment","An import"],"answer":0,"explanation":"Loops repeat operations; a while-loop specifically continues while its condition remains true."},
    {"id":"q_pf_2","skill":"Programming Fundamentals","difficulty":2,"prompt":"Why is splitting a large task into small functions useful?","options":["It guarantees faster CPU execution","It improves reuse, testing and reasoning","It removes the need for variables","It prevents all runtime errors"],"answer":1,"explanation":"Smaller functions are easier to test, reuse and reason about independently."},
    {"id":"q_git_1","skill":"Git","difficulty":1,"prompt":"What does a Git commit represent?","options":["A saved project snapshot with metadata","A remote repository","A deleted branch","A compiler output"],"answer":0,"explanation":"A commit records a versioned snapshot plus metadata such as author and message."},
    {"id":"q_git_2","skill":"Git","difficulty":2,"prompt":"You want to develop a feature without affecting main. What should you usually create?","options":["A branch","A tag","A stash only","A new Git installation"],"answer":0,"explanation":"A branch isolates a line of development until it is ready to merge."},
    {"id":"q_py_1","skill":"Python","difficulty":1,"prompt":"Which Python type is mutable?","options":["tuple","str","list","int"],"answer":2,"explanation":"Lists are mutable; tuples, strings and integers are immutable."},
    {"id":"q_py_2","skill":"Python","difficulty":2,"prompt":"What does a dictionary primarily store?","options":["Only sorted numbers","Key-value pairs","Only unique values without keys","Executable bytecode"],"answer":1,"explanation":"Python dictionaries map keys to values."},
    {"id":"q_py_3","skill":"Python","difficulty":3,"prompt":"Why is a generator often preferable to building a large list?","options":["It always runs in parallel","It can produce values lazily and reduce memory use","It automatically sorts values","It prevents exceptions"],"answer":1,"explanation":"Generators yield values on demand instead of materializing all values at once."},
    {"id":"q_np_1","skill":"NumPy","difficulty":1,"prompt":"What is NumPy vectorization mainly used for?","options":["Applying array operations without explicit Python loops","Storing HTML","Creating database tables","Managing Git branches"],"answer":0,"explanation":"Vectorized NumPy operations execute over arrays efficiently without manual Python iteration."},
    {"id":"q_np_2","skill":"NumPy","difficulty":2,"prompt":"What does broadcasting allow?","options":["Arrays of compatible shapes to participate in arithmetic","Models to deploy automatically","SQL tables to merge","Files to upload faster"],"answer":0,"explanation":"Broadcasting expands compatible dimensions conceptually so arrays can interact element-wise."},
    {"id":"q_pd_1","skill":"Pandas","difficulty":1,"prompt":"Which Pandas object represents tabular rows and columns?","options":["DataFrame","Generator","Tuple","Socket"],"answer":0,"explanation":"A DataFrame is Pandas' primary two-dimensional labeled table structure."},
    {"id":"q_pd_2","skill":"Pandas","difficulty":2,"prompt":"Which operation is commonly used to combine tables using matching keys?","options":["merge","explode only","astype","describe"],"answer":0,"explanation":"merge performs database-style joins between DataFrames using keys."},
    {"id":"q_sql_1","skill":"SQL","difficulty":1,"prompt":"Which clause filters rows before grouping?","options":["WHERE","ORDER BY","HAVING only","CREATE"],"answer":0,"explanation":"WHERE filters rows before aggregation; HAVING filters groups after aggregation."},
    {"id":"q_sql_2","skill":"SQL","difficulty":2,"prompt":"Which join keeps every row from the left table even when no match exists on the right?","options":["INNER JOIN","LEFT JOIN","CROSS JOIN only","SELF JOIN only"],"answer":1,"explanation":"LEFT JOIN preserves all left-side rows and fills unmatched right-side columns with NULL."},
    {"id":"q_viz_1","skill":"Data Visualization","difficulty":1,"prompt":"Which chart is usually appropriate for comparing values across discrete categories?","options":["Bar chart","Scatter plot only","Network graph","Gauge always"],"answer":0,"explanation":"Bar charts clearly compare magnitudes across categories."},
    {"id":"q_viz_2","skill":"Data Visualization","difficulty":2,"prompt":"Why should a chart avoid unnecessary decorative elements?","options":["They can distract from the data signal","They always reduce file size","They change the underlying dataset","They make axes illegal"],"answer":0,"explanation":"Unnecessary visual decoration can increase cognitive load and hide the data story."},
    {"id":"q_prob_1","skill":"Probability","difficulty":1,"prompt":"If a fair coin is flipped once, what is P(heads)?","options":["0","0.25","0.5","1"],"answer":2,"explanation":"A fair coin has two equally likely outcomes, so the probability of heads is 1/2."},
    {"id":"q_prob_2","skill":"Probability","difficulty":2,"prompt":"If events A and B are independent, which statement is true?","options":["P(A and B)=P(A)P(B)","P(A)=P(B) always","They cannot occur together","P(A and B)=0"],"answer":0,"explanation":"Independence means the joint probability factors into the product of marginal probabilities."},
    {"id":"q_prob_3","skill":"Probability","difficulty":3,"prompt":"What does conditional probability P(A|B) describe?","options":["Probability of A given that B occurred","Probability of A and B never occurring","Average of P(A) and P(B)","Probability that B is impossible"],"answer":0,"explanation":"Conditional probability updates the probability of A under the information that B occurred."},
    {"id":"q_stat_1","skill":"Statistics","difficulty":1,"prompt":"Which statistic describes the middle value of an ordered dataset?","options":["Median","Variance","Range only","Standard error"],"answer":0,"explanation":"The median is the middle ordered observation (or average of the two middle observations)."},
    {"id":"q_stat_2","skill":"Statistics","difficulty":2,"prompt":"What does a confidence interval communicate?","options":["A range produced by a procedure intended to capture a population parameter at a stated rate","The probability every individual value lies in the interval","A guarantee the sample mean is correct","The number of rows in a dataset"],"answer":0,"explanation":"A confidence interval comes from a repeated-sampling procedure with a stated coverage level."},
    {"id":"q_la_1","skill":"Linear Algebra","difficulty":1,"prompt":"A vector can be interpreted as what?","options":["An ordered collection of numbers","Only a database row","A browser event","A Git branch"],"answer":0,"explanation":"Vectors are ordered numerical objects used to represent quantities and directions."},
    {"id":"q_la_2","skill":"Linear Algebra","difficulty":2,"prompt":"What must be true to multiply an m×n matrix by an n×p matrix?","options":["The inner dimensions match","All dimensions are equal","Both matrices are square","All entries are positive"],"answer":0,"explanation":"Matrix multiplication requires the columns of the first matrix to equal the rows of the second."},
    {"id":"q_ml_1","skill":"Machine Learning","difficulty":1,"prompt":"In supervised learning, training examples typically include what?","options":["Inputs and target labels/values","Only unlabeled inputs","Only database schemas","Only model predictions"],"answer":0,"explanation":"Supervised learning learns from examples paired with known targets."},
    {"id":"q_ml_2","skill":"Machine Learning","difficulty":2,"prompt":"Why separate training and validation data?","options":["To estimate generalization on unseen data","To increase the number of labels automatically","To remove all bias","To guarantee perfect accuracy"],"answer":0,"explanation":"Validation data helps estimate how choices generalize beyond the training examples."},
    {"id":"q_ml_3","skill":"Machine Learning","difficulty":3,"prompt":"What is overfitting?","options":["A model learns training-specific patterns and generalizes poorly","A model is too small to load","A database has too many rows","A model uses cross-validation"],"answer":0,"explanation":"Overfit models capture noise or training-specific details instead of generalizable patterns."},
    {"id":"q_eval_1","skill":"Model Evaluation","difficulty":1,"prompt":"For a highly imbalanced binary classification task, why can accuracy be misleading?","options":["A majority-class predictor can score highly while missing the minority class","Accuracy cannot be calculated for binary tasks","It always equals recall","It only works for regression"],"answer":0,"explanation":"On imbalanced data, high accuracy may come from predicting the dominant class almost exclusively."},
    {"id":"q_eval_2","skill":"Model Evaluation","difficulty":2,"prompt":"What problem does cross-validation help assess?","options":["How performance varies across different train/validation splits","Whether Python is installed","Whether SQL syntax is valid","Whether a UI is responsive"],"answer":0,"explanation":"Cross-validation measures model performance across multiple data partitions."},
    {"id":"q_feat_1","skill":"Feature Engineering","difficulty":1,"prompt":"Why might categorical variables need encoding for many ML models?","options":["Models often require numerical representations","Encoding always removes missing values","It guarantees causality","It converts labels into images"],"answer":0,"explanation":"Many algorithms expect numerical inputs, so categories need suitable numerical representations."},
    {"id":"q_feat_2","skill":"Feature Engineering","difficulty":2,"prompt":"Why must feature transformations be fit only on training data?","options":["To avoid leaking information from validation/test data","To make code shorter","To increase dataset size","To remove the need for evaluation"],"answer":0,"explanation":"Fitting transformations on all data can leak information and inflate evaluation results."},
    {"id":"q_api_1","skill":"REST APIs","difficulty":1,"prompt":"Which HTTP method is commonly used to retrieve a resource?","options":["GET","DELETE","PATCH only","CONNECT only"],"answer":0,"explanation":"GET requests retrieve representations of resources."},
    {"id":"q_api_2","skill":"REST APIs","difficulty":2,"prompt":"Which status code family usually indicates a client error?","options":["2xx","3xx","4xx","1xx"],"answer":2,"explanation":"4xx status codes indicate issues with the client's request or authorization."},
    {"id":"q_dep_1","skill":"Deployment","difficulty":1,"prompt":"Why should secrets such as API keys stay out of frontend source code?","options":["Frontend code can be inspected by users","Browsers cannot read strings","Secrets make CSS invalid","They prevent caching entirely"],"answer":0,"explanation":"Anything delivered to the browser can be inspected, so confidential credentials must remain server-side."},
    {"id":"q_dep_2","skill":"Deployment","difficulty":2,"prompt":"What benefit does containerization commonly provide?","options":["A repeatable runtime environment with declared dependencies","Guaranteed zero bugs","Automatic ML training","A replacement for source control"],"answer":0,"explanation":"Containers package application runtime dependencies to improve environment consistency."},
    {"id":"q_html_1","skill":"HTML","difficulty":1,"prompt":"Which element is semantically appropriate for the main page heading?","options":["<h1>","<div> always","<span>","<script>"],"answer":0,"explanation":"Heading elements provide semantic document structure; h1 is typically the primary page heading."},
    {"id":"q_html_2","skill":"HTML","difficulty":2,"prompt":"Why should a form input usually have an associated label?","options":["It improves usability and accessibility","It makes JavaScript unnecessary","It forces uppercase input","It automatically validates every rule"],"answer":0,"explanation":"Labels provide an accessible name and a larger interaction target for form controls."},
    {"id":"q_css_1","skill":"CSS","difficulty":1,"prompt":"Which layout system is well suited to one-dimensional alignment along a row or column?","options":["Flexbox","SQL","Git","JSON"],"answer":0,"explanation":"Flexbox is designed for one-dimensional layout and alignment."},
    {"id":"q_css_2","skill":"CSS","difficulty":2,"prompt":"What does `box-sizing: border-box` change?","options":["Declared width/height include padding and border","It disables padding","It converts elements to flex containers","It removes margins"],"answer":0,"explanation":"border-box includes padding and border inside the declared dimensions."},
    {"id":"q_js_1","skill":"JavaScript","difficulty":1,"prompt":"Which keyword declares a block-scoped variable that can be reassigned?","options":["let","const only","class","import"],"answer":0,"explanation":"let creates a block-scoped binding that may be reassigned."},
    {"id":"q_js_2","skill":"JavaScript","difficulty":2,"prompt":"What does an `async` function always return?","options":["A Promise","A DOM node","A CSS rule","A database table"],"answer":0,"explanation":"An async function wraps its returned value in a Promise."},
    {"id":"q_js_3","skill":"JavaScript","difficulty":3,"prompt":"What is a closure?","options":["A function retaining access to variables from its lexical scope","A way to close the browser","A JSON serializer","A CSS selector"],"answer":0,"explanation":"Closures let functions retain access to variables from the scope in which they were created."},
    {"id":"q_dom_1","skill":"DOM","difficulty":1,"prompt":"What is `addEventListener` used for?","options":["Registering a handler for an event","Creating a database index","Compiling CSS","Starting a Git branch"],"answer":0,"explanation":"addEventListener registers callbacks for DOM/browser events."},
    {"id":"q_dom_2","skill":"DOM","difficulty":2,"prompt":"Why is event delegation useful for dynamic lists?","options":["A parent handler can respond to events from present and future child elements","It makes HTML unnecessary","It blocks event bubbling","It guarantees no re-rendering"],"answer":0,"explanation":"Delegation leverages event bubbling so one parent handler can cover many children, including added ones."},
    {"id":"q_react_1","skill":"React","difficulty":1,"prompt":"What is a React component?","options":["A reusable unit that returns UI","A database schema","A CSS preprocessor","A Git commit"],"answer":0,"explanation":"Components encapsulate reusable UI behavior and presentation."},
    {"id":"q_react_2","skill":"React","difficulty":2,"prompt":"Why should React state updates be treated immutably?","options":["It makes changes predictable and detectable","It disables rendering","It is required by HTTP","It prevents using arrays"],"answer":0,"explanation":"Immutable updates make state changes explicit and work with React's change detection patterns."},
    {"id":"q_ts_1","skill":"TypeScript","difficulty":1,"prompt":"What is the main purpose of TypeScript?","options":["Add static type checking to JavaScript","Replace HTML","Host databases","Compile Python"],"answer":0,"explanation":"TypeScript adds a static type system and tooling on top of JavaScript."},
    {"id":"q_ts_2","skill":"TypeScript","difficulty":2,"prompt":"What does an interface commonly describe?","options":["The expected shape of an object","A network port","A CSS animation only","A Git remote"],"answer":0,"explanation":"Interfaces define structural contracts for object-like values."},
    {"id":"q_test_1","skill":"Frontend Testing","difficulty":1,"prompt":"A useful UI test should primarily verify what?","options":["Observable behavior from the user's perspective","Private variable names","Exact implementation details whenever possible","The developer's editor settings"],"answer":0,"explanation":"Behavior-focused tests are more resilient than tests coupled to internal implementation details."},
    {"id":"q_test_2","skill":"Frontend Testing","difficulty":2,"prompt":"Why mock a network request in a unit/component test?","options":["To make the test deterministic and isolate external dependencies","To make production requests faster","To disable assertions","To replace component rendering"],"answer":0,"explanation":"Mocks isolate external systems and make tests repeatable."},
    {"id":"q_a11y_1","skill":"Accessibility","difficulty":1,"prompt":"Which users benefit from keyboard-accessible controls?","options":["People who cannot or prefer not to use a mouse, among others","Only developers","Only search engines","Nobody if a screen reader exists"],"answer":0,"explanation":"Keyboard access is fundamental for many motor, vision and power users."},
    {"id":"q_a11y_2","skill":"Accessibility","difficulty":2,"prompt":"Why is color alone a weak way to communicate an error state?","options":["Some users may not perceive the color distinction","Browsers cannot display red","It increases bundle size","It breaks semantic HTML"],"answer":0,"explanation":"Error states should include text/icon/semantic cues in addition to color."},
    {"id":"q_state_1","skill":"State Management","difficulty":1,"prompt":"What is derived state?","options":["A value computed from other existing state","State stored only on a server","A CSS variable","A database backup"],"answer":0,"explanation":"Derived state can be computed from source state and often should not be duplicated."},
    {"id":"q_state_2","skill":"State Management","difficulty":2,"prompt":"Why can duplicating the same state in multiple places be risky?","options":["Copies can drift out of sync","It guarantees faster rendering","It prevents network requests","It removes dependencies"],"answer":0,"explanation":"Duplicated state creates multiple sources of truth that can become inconsistent."},
    {"id":"q_perf_1","skill":"Web Performance","difficulty":1,"prompt":"What does lazy loading aim to do?","options":["Delay loading non-critical resources until needed","Load every resource immediately","Disable caching","Increase image resolution"],"answer":0,"explanation":"Lazy loading reduces initial work by deferring resources that are not immediately needed."},
    {"id":"q_perf_2","skill":"Web Performance","difficulty":2,"prompt":"Why can a very large JavaScript bundle hurt user experience?","options":["It increases download, parse and execution work","It always improves caching","It reduces network usage","It prevents hydration"],"answer":0,"explanation":"Large bundles require more network and CPU work before the application becomes interactive."},
    {"id":"q_sys_1","skill":"System Design","difficulty":1,"prompt":"What is caching primarily used for?","options":["Reuse previously computed/fetched data to reduce latency or load","Encrypt every database row","Replace authentication","Eliminate all failures"],"answer":0,"explanation":"Caching trades freshness/complexity for lower latency and reduced downstream work."},
    {"id":"q_sys_2","skill":"System Design","difficulty":2,"prompt":"Why are stateless API servers easier to scale horizontally?","options":["Any instance can often handle a request without relying on local session state","They never use databases","They require no networking","They cannot fail"],"answer":0,"explanation":"Keeping request state outside individual server processes allows traffic to be distributed across replicas."},
]

# External learning resources come from the governed runtime cache in production.
# The bundled file is available only in development/test hybrid or explicit demo mode.
def _resource_row(r):
    primary = str(r.get("primary_skill") or ((r.get("skills_taught") or [""])[0])).strip()[:80]
    req = {str(x)[:80]: .58 for x in (r.get("skills_required") or []) if str(x).strip()}
    raw_url = str(r.get("url") or "").strip()[:1000]
    try:
        _parsed = _urlparse(raw_url)
        safe_url = raw_url if _parsed.scheme in {"http", "https"} and _parsed.netloc else ""
    except Exception:
        safe_url = ""
    return {
        "id": str(r["id"]), "title": str(r["title"]), "skill": primary,
        "type": str(r.get("format") or "reading"), "difficulty": float(r.get("difficulty") or 2.5),
        "duration_hours": float(r.get("duration_hours") or 2), "quality": float(r.get("quality_prior") or .75),
        "description": str(r.get("description") or ""), "prerequisites": req,
        "provider": str(r.get("provider") or "")[:160], "url": safe_url,
        "source_type": str(r.get("source_type") or "unknown"), "cost": str(r.get("cost") or "unknown"),
        "skills_taught": list(r.get("skills_taught") or ([primary] if primary else [])),
        "skills_required": list(r.get("skills_required") or []), "kind": str(r.get("kind") or "course"),
        "quality_basis": str(r.get("quality_basis") or ""), "duration_basis": str(r.get("duration_basis") or ""),
        "checked_at": r.get("checked_at"), "license_note": str(r.get("license_note") or ""),
        "provider_id": str(r.get("provider_id") or "")[:80], "dataset_id": str(r.get("dataset_id") or "")[:120],
        "access_mode": str(r.get("access_mode") or "link_only")[:60], "license_id": str(r.get("license_id") or "")[:100],
        "license_url": str(r.get("license_url") or "")[:1000], "commercial_use": r.get("commercial_use"),
        "provider_verified": bool(r.get("provider_verified")), "license_verified": bool(r.get("license_verified")),
        "official_domain": bool(r.get("official_domain")),
    }

RESOURCES = [_resource_row(r) for r in _resource_catalog() if r.get("id") and r.get("title") and (r.get("primary_skill") or r.get("skills_taught"))]

if _knowledge_mode()=='dynamic':
    QUESTIONS=[]

QUESTION_BY_ID = {q["id"]: q for q in QUESTIONS}
QUESTIONS_BY_SKILL = {}
for q in QUESTIONS:
    QUESTIONS_BY_SKILL.setdefault(q["skill"], []).append(q)
for arr in QUESTIONS_BY_SKILL.values():
    arr.sort(key=lambda q: q["difficulty"])

RESOURCE_BY_ID = {r["id"]: r for r in RESOURCES}
