'use strict';
const root=document.documentElement;
const themeBtn=document.getElementById('landingTheme');
const LANDING_THEMES=[['dark','Obsidian'],['light','Paper'],['aurora','Aurora'],['forest','Forest'],['sand','Sand']];
const reduceMotion=matchMedia('(prefers-reduced-motion: reduce)');
function setLandingTheme(id){
  if(!LANDING_THEMES.some(x=>x[0]===id))id='dark';root.dataset.theme=id;localStorage.setItem('learnflow_theme',id);
  if(themeBtn){const name=(LANDING_THEMES.find(x=>x[0]===id)||[])[1]||id;themeBtn.title=`Theme: ${name}`;themeBtn.setAttribute('aria-label',`Choose theme. Current theme: ${name}`)}
}
function closeLandingThemes(){const menu=document.getElementById('landingThemeMenu');menu?.remove();themeBtn?.setAttribute('aria-expanded','false')}
function openLandingThemes(){
  const existing=document.getElementById('landingThemeMenu');if(existing){closeLandingThemes();return}
  const menu=document.createElement('div');menu.id='landingThemeMenu';menu.className='landing-theme-menu';menu.setAttribute('role','menu');menu.setAttribute('aria-label','Choose theme');
  menu.innerHTML=LANDING_THEMES.map(([id,name])=>`<button type="button" role="menuitemradio" aria-checked="${root.dataset.theme===id}" data-landing-theme="${id}" class="${root.dataset.theme===id?'active':''}"><i class="theme-dot ${id}" aria-hidden="true"></i><span>${name}</span></button>`).join('');
  themeBtn.parentElement.appendChild(menu);themeBtn.setAttribute('aria-expanded','true');
  menu.querySelectorAll('button').forEach(b=>b.onclick=e=>{e.stopPropagation();setLandingTheme(b.dataset.landingTheme);closeLandingThemes()});menu.querySelector('button')?.focus()
}
if(themeBtn){themeBtn.textContent='◐';themeBtn.onclick=e=>{e.stopPropagation();openLandingThemes()}}
setLandingTheme(root.dataset.theme||'dark');document.addEventListener('click',closeLandingThemes);document.addEventListener('keydown',e=>{if(e.key==='Escape')closeLandingThemes()});

// Scroll reveals are disabled when the user requests reduced motion.
if(reduceMotion.matches){document.querySelectorAll('.reveal').forEach(x=>x.classList.add('in'))}
else if('IntersectionObserver' in window){const io=new IntersectionObserver(es=>es.forEach(e=>{if(e.isIntersecting){e.target.classList.add('in');io.unobserve(e.target)}}),{threshold:.12});document.querySelectorAll('.reveal').forEach(x=>io.observe(x))}
else document.querySelectorAll('.reveal').forEach(x=>x.classList.add('in'));

// Dependency-free visual skill universe. The semantic route links in landing.html are the accessible equivalent.
const canvas=/** @type {HTMLCanvasElement|null} */(document.getElementById('skillUniverse')),shell=document.getElementById('universeStage')||document.getElementById('universeShell'),card=document.getElementById('universeCard');
function setUniverseCard(eyebrow,title,detail){
  if(!card)return;
  const sm=document.createElement('small'),b=document.createElement('b'),sp=document.createElement('span');
  sm.textContent=eyebrow;b.textContent=title;sp.textContent=detail;
  card.replaceChildren(sm,b,sp);
}
if(canvas&&shell){
  const ctx=canvas.getContext('2d');let dpr=Math.min(devicePixelRatio||1,2),W=0,H=0;let rx=-.16,ry=.34,zoom=1,drag=null,hover=-1,t=0,lastTime=0,raf=0;
  const assetPaths=['code.svg','data.svg','probability.svg','ai.svg','deploy.svg','path.svg'];const assets=assetPaths.map(name=>{const im=new Image();im.decoding='async';im.src='/static/assets/'+name;return im});
  const nodes=[
    {label:'You',sub:'skills + interests',x:-2.15,y:-.05,z:.35,a:5,state:'next'},
    {label:'Data Analyst',sub:'strong route',x:-1.30,y:-1.25,z:.45,a:1,state:'done'},
    {label:'Product Analyst',sub:'nearby option',x:-.70,y:1.25,z:.15,a:1,state:'dev'},
    {label:'Data Scientist',sub:'deeper route',x:.55,y:-.15,z:.85,a:2,state:'dev'},
    {label:'Machine Learning',sub:'selected path',x:1.30,y:1.05,z:.25,a:3,state:'next'},
    {label:'Python',sub:'evidence transfers',x:.95,y:-1.65,z:-.25,a:0,state:'done'},
    {label:'Statistics',sub:'gap to verify',x:2.35,y:-.95,z:-.35,a:2,state:'dev'},
    {label:'Deployment',sub:'later milestone',x:2.55,y:.35,z:-.85,a:4,state:'locked'},
    {label:'Portfolio project',sub:'proof of capability',x:-2.0,y:1.55,z:-.55,a:5,state:'dev'}
  ];
  const edges=[[0,1],[0,2],[0,3],[0,4],[1,5],[2,5],[3,5],[3,6],[4,5],[4,6],[4,7],[2,8]];let projected=[];
  function size(){const r=shell.getBoundingClientRect();W=Math.max(260,r.width);H=Math.max(260,r.height);dpr=Math.min(devicePixelRatio||1,2);canvas.width=Math.round(W*dpr);canvas.height=Math.round(H*dpr);ctx.setTransform(dpr,0,0,dpr,0,0);draw(performance.now(),false)}
  const ro=new ResizeObserver(size);ro.observe(shell);size();
  function rotate(n){let x=n.x,y=n.y,z=n.z;const cy=Math.cos(ry),sy=Math.sin(ry),cx=Math.cos(rx),sx=Math.sin(rx);let x1=x*cy+z*sy,z1=-x*sy+z*cy;let y1=y*cx-z1*sx,z2=y*sx+z1*cx;return{x:x1,y:y1,z:z2}}
  function project(n,i){
    const p=rotate(n),depth=5.4-p.z;
    const baseScale=W<420?Math.min(280,W*.80):W<680?Math.min(410,W*.76):490;
    const scale=(baseScale/depth)*zoom;
    const cx=W*(W<480?.49:.50),cy=H*(W<480?.48:.46);
    const sMin=W<480?.50:.62,sMax=W<480?.88:1.18;
    return{x:cx+p.x*scale,y:cy+p.y*scale*.68,z:p.z,s:Math.max(sMin,Math.min(sMax,4.6/depth)),i};
  }
  function cssv(name){return getComputedStyle(root).getPropertyValue(name).trim()}
  function palette(state){if(state==='done')return[cssv('--good'),cssv('--good-soft')];if(state==='next')return[cssv('--accent'),cssv('--accent-soft')];if(state==='dev')return[cssv('--warn'),cssv('--warn-soft')];return[cssv('--muted'),cssv('--soft-bg')]}
  function roundedRect(x,y,w,h,r){ctx.beginPath();ctx.roundRect(x,y,w,h,r)}
  function draw(now=performance.now(),animate=true){
    if(!W||!H)return;const dt=lastTime?Math.min(40,now-lastTime):16;lastTime=now;if(animate&&!drag&&hover<0&&!reduceMotion.matches)ry+=dt*.00014;t+=dt*.0005;
    ctx.clearRect(0,0,W,H);const css=getComputedStyle(root),text=css.getPropertyValue('--text').trim(),accent=css.getPropertyValue('--accent').trim(),panel=css.getPropertyValue('--panel-bg').trim();
    const orbitScale=W<480?.56:1;
    ctx.save();ctx.translate(W*(W<480?.48:.51),H*(W<480?.46:.47));ctx.strokeStyle=root.dataset.theme==='light'||root.dataset.theme==='sand'?'rgba(37,49,63,.09)':'rgba(174,184,205,.08)';ctx.lineWidth=1;for(let i=0;i<4;i++){ctx.beginPath();ctx.ellipse(0,0,(180+i*48)*orbitScale,(75+i*24)*orbitScale,reduceMotion.matches?0:Math.sin(t*.3+i)*.18,0,Math.PI*2);ctx.stroke()}ctx.restore();
    projected=nodes.map(project);
    edges.forEach(([a,b],ei)=>{const A=projected[a],B=projected[b],active=hover===a||hover===b,next=nodes[b].state==='next';ctx.beginPath();ctx.moveTo(A.x,A.y);const mx=(A.x+B.x)/2;ctx.bezierCurveTo(mx,A.y,mx,B.y,B.x,B.y);ctx.strokeStyle=active?accent:(next?accent:(root.dataset.theme==='light'||root.dataset.theme==='sand'?'rgba(67,78,91,.16)':'rgba(160,173,188,.18)'));ctx.lineWidth=active?2:1;ctx.stroke();if((next||active)&&!reduceMotion.matches){const q=(t*.42+ei*.17)%1,x=(1-q)**3*A.x+3*(1-q)**2*q*mx+3*(1-q)*q*q*mx+q**3*B.x,y=(1-q)**3*A.y+3*(1-q)**2*q*A.y+3*(1-q)*q*q*B.y+q**3*B.y;ctx.fillStyle=accent;ctx.beginPath();ctx.arc(x,y,2.3,0,Math.PI*2);ctx.fill()}});
    [...projected].sort((a,b)=>a.z-b.z).forEach(P=>{const n=nodes[P.i],hov=P.i===hover,[fg]=palette(n.state),compact=W<480,w=hov?(compact?130:158):(compact?114:140),h=hov?(compact?48:56):(compact?42:50),scale=P.s*(hov?1.07:1);ctx.save();ctx.translate(P.x,P.y);ctx.scale(scale,scale);ctx.shadowBlur=reduceMotion.matches?0:(hov?28:(n.state==='next'?18:8));ctx.shadowColor=n.state==='next'?'rgba(143,151,255,.35)':'rgba(0,0,0,.18)';roundedRect(-w/2,-h/2,w,h,14);ctx.fillStyle=panel;ctx.fill();ctx.shadowBlur=0;ctx.strokeStyle=hov?fg:(root.dataset.theme==='light'||root.dataset.theme==='sand'?'rgba(32,43,55,.14)':'rgba(118,130,145,.24)');ctx.stroke();const img=assets[n.a];const iconSize=compact?28:36,iconX=-w/2+(compact?7:9),textX=iconX+iconSize+(compact?6:6);if(img.complete&&img.naturalWidth)ctx.drawImage(img,iconX,-iconSize/2,iconSize,iconSize);else{ctx.fillStyle=fg;ctx.beginPath();ctx.arc(iconX+iconSize/2,0,iconSize/3,0,Math.PI*2);ctx.fill()}ctx.textAlign='left';ctx.fillStyle=text;ctx.font=`600 ${compact?10:11}px system-ui,-apple-system,"Segoe UI",sans-serif`;ctx.fillText(n.label,textX,-3);ctx.fillStyle=fg;ctx.font=`600 ${compact?8:9}px system-ui,-apple-system,"Segoe UI",sans-serif`;ctx.fillText(n.sub.toUpperCase(),textX,11);ctx.restore()});
    if(animate&&!document.hidden&&!reduceMotion.matches)raf=requestAnimationFrame(draw)
  }
  function startAnimation(){cancelAnimationFrame(raf);lastTime=0;if(!document.hidden&&!reduceMotion.matches)raf=requestAnimationFrame(draw);else draw(performance.now(),false)}
  function hit(e){const r=canvas.getBoundingClientRect(),x=e.clientX-r.left,y=e.clientY-r.top;let best=-1,bd=1e9;projected.forEach((p,i)=>{const dx=x-p.x,dy=y-p.y,d=dx*dx+dy*dy;if(d<bd&&d<55*55){bd=d;best=i}});return best}
  canvas.addEventListener('pointerdown',e=>{drag={x:e.clientX,y:e.clientY,rx,ry,pointerId:e.pointerId};if(e.pointerType!=='touch')canvas.setPointerCapture?.(e.pointerId)});
  canvas.addEventListener('pointermove',e=>{
    if(drag&&drag.pointerId===e.pointerId){
      const dx=e.clientX-drag.x,dy=e.clientY-drag.y;
      if(e.pointerType==='touch'&&Math.abs(dy)>Math.abs(dx)*1.3&&Math.abs(dx)<12)return;
      ry=drag.ry+dx*.006;rx=Math.max(-.7,Math.min(.65,drag.rx+dy*.004));hover=-1;draw(performance.now(),false);return;
    }
    if(e.pointerType==='touch')return;
    hover=hit(e);canvas.classList.toggle('is-hot',hover>=0);
    if(hover>=0){
      const n=nodes[hover];
      const desc=n.label==='You'?'Your existing evidence branches into several realistic career routes.':n.state==='next'?'This route is highlighted because its current fit and learning distance are favorable.':'Hover highlights what transfers into this route.';
      setUniverseCard(n.state==='next'?'NEXT BEST ACTION':'SKILL CONTEXT',n.label,`${n.sub}. ${desc}`);
    }else setUniverseCard('EXPLORE A ROUTE','Skill dependencies','Use the route links below for a keyboard-accessible equivalent.');
    draw(performance.now(),false);
  });
  canvas.addEventListener('pointerup',e=>{if(drag?.pointerId===e.pointerId){drag=null;canvas.releasePointerCapture?.(e.pointerId)}});canvas.addEventListener('pointercancel',()=>{drag=null});canvas.addEventListener('pointerleave',()=>{drag=null;hover=-1;draw(performance.now(),false)});
  canvas.addEventListener('wheel',e=>{if(!e.ctrlKey&&!e.metaKey)return;e.preventDefault();zoom=Math.max(.72,Math.min(1.32,zoom*(e.deltaY<0?1.06:.94)));draw(performance.now(),false)},{passive:false});
  document.addEventListener('visibilitychange',startAnimation);reduceMotion.addEventListener?.('change',startAnimation);startAnimation()
}
