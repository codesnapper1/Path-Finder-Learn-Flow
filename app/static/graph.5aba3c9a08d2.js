(function(){
'use strict';
class PathFinderGraph{
  constructor(stage,data,onSelect){
    this.stage=stage;this.data=data;this.onSelect=onSelect||(()=>{});this.svg=stage.querySelector('svg');
    this.tip=stage.querySelector('.node-tooltip');this.scaleLabel=stage.closest('.graph-card')?.querySelector('[data-graph-scale]')||stage.querySelector('[data-graph-scale]');this.nodes=new Map();this.positions=new Map();this.edges=[];this.view={x:0,y:0,scale:1};this.lastSize={w:0,h:0};this.drag=null;this.pan=null;this.pointers=new Map();this.pinch=null;this.destroyed=false;
    if(this.svg){this.svg.setAttribute('role','group');this.svg.setAttribute('aria-label','Career prerequisite skill graph')}
    this.onPointerDown=e=>this.handlePointerDown(e);this.onPointerMove=e=>this.handlePointerMove(e);this.onPointerUp=e=>this.handlePointerUp(e);this.onWheel=e=>this.handleWheel(e);this.onKeyDown=e=>this.handleKeyDown(e);this.onDoubleClick=e=>this.handleDoubleClick(e);
    stage.addEventListener('pointerdown',this.onPointerDown);stage.addEventListener('pointermove',this.onPointerMove);stage.addEventListener('pointerup',this.onPointerUp);stage.addEventListener('pointercancel',this.onPointerUp);stage.addEventListener('wheel',this.onWheel,{passive:false});stage.addEventListener('keydown',this.onKeyDown);stage.addEventListener('dblclick',this.onDoubleClick);
    this.resizeObserver=new ResizeObserver(()=>{const w=this.stage.clientWidth||0,h=this.stage.clientHeight||0;if(Math.abs(w-this.lastSize.w)>4||Math.abs(h-this.lastSize.h)>4)this.layout(true)});this.resizeObserver.observe(stage);this.layout(false)
  }
  destroy(){
    if(this.destroyed)return;this.destroyed=true;this.resizeObserver?.disconnect();
    this.stage.removeEventListener('pointerdown',this.onPointerDown);this.stage.removeEventListener('pointermove',this.onPointerMove);this.stage.removeEventListener('pointerup',this.onPointerUp);this.stage.removeEventListener('pointercancel',this.onPointerUp);this.stage.removeEventListener('wheel',this.onWheel);this.stage.removeEventListener('keydown',this.onKeyDown);this.stage.removeEventListener('dblclick',this.onDoubleClick)
  }
  handlePointerDown(e){
    if(e.pointerType==='touch'){
      this.pointers.set(e.pointerId,{x:e.clientX,y:e.clientY});this.stage.setPointerCapture?.(e.pointerId);
      if(this.pointers.size===2){const [a,b]=[...this.pointers.values()],r=this.stage.getBoundingClientRect();this.pinch={distance:Math.hypot(a.x-b.x,a.y-b.y),scale:this.view.scale,centerX:(a.x+b.x)/2-r.left,centerY:(a.y+b.y)/2-r.top,x:this.view.x,y:this.view.y};this.pan=null}
      else if(!e.target.closest('.gnode'))this.pan={sx:e.clientX,sy:e.clientY,x:this.view.x,y:this.view.y,pointerId:e.pointerId};
      return
    }
    if(e.target.closest('.gnode'))return;this.pan={sx:e.clientX,sy:e.clientY,x:this.view.x,y:this.view.y,pointerId:e.pointerId};this.stage.setPointerCapture?.(e.pointerId)
  }
  handlePointerMove(e){
    if(e.pointerType==='touch'&&this.pointers.has(e.pointerId)){
      this.pointers.set(e.pointerId,{x:e.clientX,y:e.clientY});
      if(this.pinch&&this.pointers.size>=2){const [a,b]=[...this.pointers.values()],distance=Math.max(12,Math.hypot(a.x-b.x,a.y-b.y)),old=this.view.scale,next=Math.max(.42,Math.min(2.8,this.pinch.scale*distance/Math.max(12,this.pinch.distance)));this.view.x=this.pinch.centerX-(this.pinch.centerX-this.pinch.x)*(next/this.pinch.scale);this.view.y=this.pinch.centerY-(this.pinch.centerY-this.pinch.y)*(next/this.pinch.scale);this.view.scale=next;this.applyTransform();return}
    }
    if(this.pan&&this.pan.pointerId===e.pointerId){this.view.x=this.pan.x+(e.clientX-this.pan.sx);this.view.y=this.pan.y+(e.clientY-this.pan.sy);this.applyTransform()}
  }
  handlePointerUp(e){this.pointers.delete(e.pointerId);if(this.pointers.size<2)this.pinch=null;if(this.pan?.pointerId===e.pointerId){this.stage.releasePointerCapture?.(e.pointerId);this.pan=null}this.drag=null}
  handleWheel(e){
    // Preserve ordinary vertical page scrolling. Zoom is deliberate with Ctrl/Command + wheel/trackpad.
    if(!e.ctrlKey&&!e.metaKey)return;e.preventDefault();
    const old=this.view.scale,next=Math.max(.42,Math.min(2.8,old*(e.deltaY<0?1.1:.91)));const r=this.stage.getBoundingClientRect(),mx=e.clientX-r.left,my=e.clientY-r.top;
    this.view.x=mx-(mx-this.view.x)*(next/old);this.view.y=my-(my-this.view.y)*(next/old);this.view.scale=next;this.applyTransform()
  }
  handleKeyDown(e){if(!e.target.closest('.graph-stage'))return;if(e.key==='+'||e.key==='='){e.preventDefault();this.zoom(1.15)}else if(e.key==='-'){e.preventDefault();this.zoom(.87)}else if(e.key==='0'){e.preventDefault();this.fit()}}
  handleDoubleClick(e){if(e.target.closest('.graph-controls'))return;e.preventDefault();this.zoomAt(1.3,e.clientX,e.clientY)}
  zoomAt(f,cx,cy){const old=this.view.scale,next=Math.max(.42,Math.min(2.8,old*f)),r=this.stage.getBoundingClientRect(),mx=cx-r.left,my=cy-r.top;this.view.x=mx-(mx-this.view.x)*(next/old);this.view.y=my-(my-this.view.y)*(next/old);this.view.scale=next;this.applyTransform()}
  topoDepth(){
    const parents=new Map(this.data.nodes.map(n=>[n.id,Array.isArray(n.parents)?n.parents:Object.keys(n.parents||{})]));const memo=new Map(),visiting=new Set();
    const depth=id=>{if(memo.has(id))return memo.get(id);if(visiting.has(id))return 0;visiting.add(id);const ps=parents.get(id)||[];const d=ps.length?1+Math.max(...ps.map(depth)):0;visiting.delete(id);memo.set(id,d);return d};this.data.nodes.forEach(n=>depth(n.id));return memo
  }
  layout(keep){
    if(this.destroyed)return;const w=this.stage.clientWidth||800,h=this.stage.clientHeight||580;
    this.lastSize={w,h};
    if(!keep||!this.positions.size){const depths=this.topoDepth(),groups={};this.data.nodes.forEach(n=>{const milestone=n.milestone_index!==null&&n.milestone_index!==undefined&&Number.isFinite(Number(n.milestone_index))?Number(n.milestone_index):null,d=milestone==null?(depths.get(n.id)||0):milestone;(groups[d]||(groups[d]=[])).push(n)});const keys=Object.keys(groups).map(Number).sort((a,b)=>a-b),maxD=Math.max(keys.length-1,1),canvasW=Math.max(w,Math.min(1900,220+keys.length*250)),canvasH=Math.max(h,Math.min(1100,180+Math.max(...Object.values(groups).map(a=>a.length))*115));keys.forEach((key,column)=>{const arr=groups[key],x=110+(canvasW-220)*(column/maxD);arr.sort((a,b)=>(depths.get(a.id)||0)-(depths.get(b.id)||0)||String(a.label).localeCompare(String(b.label)));arr.forEach((n,i)=>{const y=90+(canvasH-180)*((i+1)/(arr.length+1));this.positions.set(n.id,{x,y,baseY:y})})})}
    this.render();this.fit()
  }
  render(){
    if(!this.svg)return;const ns='http://www.w3.org/2000/svg';this.svg.replaceChildren();this.nodes.clear();this.edges=[];this.root=document.createElementNS(ns,'g');this.root.classList.add('graph-root');this.svg.appendChild(this.root);const edgeLayer=document.createElementNS(ns,'g'),nodeLayer=document.createElementNS(ns,'g');edgeLayer.setAttribute('aria-hidden','true');this.root.append(edgeLayer,nodeLayer);
    this.data.edges.forEach(e=>{const p=document.createElementNS(ns,'path');p.classList.add('edge');if(e.drives_path===false)p.classList.add('display-only');if(e.origin==='authored')p.classList.add('authored-edge');if(e.status==='ai_verified')p.classList.add('verified-ai-edge');if(e.origin==='mined')p.classList.add('evidence-edge');p.dataset.source=e.source;p.dataset.target=e.target;const title=document.createElementNS(ns,'title');const conf=e.confidence==null?'':` · ${Math.round(Number(e.confidence)*100)}% verifier confidence`;title.textContent=`${e.source} → ${e.target} · ${String(e.status||e.origin||'edge').replaceAll('_',' ')}${conf}${e.drives_path===false?' · display only':''}${e.caveat?' · '+e.caveat:''}`;p.appendChild(title);edgeLayer.appendChild(p);this.edges.push({el:p,data:e})});
    this.data.nodes.forEach(n=>{const g=document.createElementNS(ns,'g');g.classList.add('gnode',n.status||n.state);g.dataset.id=n.id;g.setAttribute('role','button');g.setAttribute('tabindex','0');g.setAttribute('aria-label',`${n.label}. ${String(n.state||n.status||'skill').replaceAll('_',' ')}. ${Number(n.unlock_count)||0} downstream skills. Open skill details.`);
      const halo=document.createElementNS(ns,'circle');halo.setAttribute('r','31');halo.classList.add('halo');halo.setAttribute('aria-hidden','true');const body=document.createElementNS(ns,'circle');body.setAttribute('r','21');body.classList.add('body');body.setAttribute('aria-hidden','true');
      const icon=document.createElementNS(ns,'text');icon.setAttribute('text-anchor','middle');icon.setAttribute('y','4');icon.classList.add('node-icon');icon.setAttribute('aria-hidden','true');icon.textContent=n.status==='recommended'?'→':n.state==='verified'?'✓':n.state==='unverified'?'?':'•';
      const label=document.createElementNS(ns,'text');label.setAttribute('text-anchor','middle');label.setAttribute('y','39');label.classList.add('node-label');label.setAttribute('aria-hidden','true');label.textContent=n.label.length>19?n.label.slice(0,18)+'…':n.label;
      g.append(halo,body,icon,label);nodeLayer.appendChild(g);this.nodes.set(n.id,{el:g,data:n});
      g.addEventListener('pointerenter',e=>this.focus(n.id,e));g.addEventListener('pointerleave',()=>this.unfocus());g.addEventListener('focus',()=>this.focus(n.id,null));g.addEventListener('blur',()=>this.unfocus());
      g.addEventListener('pointerdown',e=>{if(e.pointerType==='touch')return;e.stopPropagation();const pt=this.clientToGraph(e.clientX,e.clientY),pos=this.positions.get(n.id);this.drag={id:n.id,dx:pt.x-pos.x,dy:pt.y-pos.y,pointerId:e.pointerId};g.setPointerCapture?.(e.pointerId)});
      g.addEventListener('pointermove',e=>{if(this.drag?.id===n.id&&this.drag.pointerId===e.pointerId){const pt=this.clientToGraph(e.clientX,e.clientY),p=this.positions.get(n.id);p.x=pt.x-this.drag.dx;p.y=pt.y-this.drag.dy;p.baseY=p.y;this.updateGeometry();this.showTip(n,e)}});
      g.addEventListener('pointerup',e=>{if(this.drag?.id===n.id){this.drag=null;g.releasePointerCapture?.(e.pointerId)}});g.addEventListener('click',e=>{e.stopPropagation();this.select(n.id)});
      g.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();this.select(n.id)}else if(e.key==='ArrowRight'||e.key==='ArrowDown'||e.key==='ArrowLeft'||e.key==='ArrowUp'){e.preventDefault();this.focusAdjacent(n.id,e.key)}})
    });this.updateGeometry();this.applyTransform()
  }
  focusAdjacent(id,key){const order=[...this.nodes.keys()],index=order.indexOf(id),delta=(key==='ArrowRight'||key==='ArrowDown')?1:-1;const next=order[(index+delta+order.length)%order.length];this.nodes.get(next)?.el.focus()}
  clientToGraph(cx,cy){const r=this.stage.getBoundingClientRect();return{x:(cx-r.left-this.view.x)/this.view.scale,y:(cy-r.top-this.view.y)/this.view.scale}}
  path(a,b){const dx=b.x-a.x,curve=Math.max(48,Math.abs(dx)*.4);return`M ${a.x} ${a.y} C ${a.x+curve} ${a.y}, ${b.x-curve} ${b.y}, ${b.x} ${b.y}`}
  updateGeometry(){this.nodes.forEach((o,id)=>{const p=this.positions.get(id);o.el.setAttribute('transform',`translate(${p.x},${p.y})`)});this.edges.forEach(o=>{const a=this.positions.get(o.data.source),b=this.positions.get(o.data.target);if(a&&b)o.el.setAttribute('d',this.path(a,b));const t=this.nodes.get(o.data.target)?.data;o.el.classList.toggle('recommended',t?.status==='recommended')})}
  applyTransform(){this.root?.setAttribute('transform',`translate(${this.view.x},${this.view.y}) scale(${this.view.scale})`);if(this.scaleLabel)this.scaleLabel.textContent=`${Math.round(this.view.scale*100)}%`}
  connected(id){const set=new Set([id]);this.data.edges.forEach(e=>{if(e.source===id)set.add(e.target);if(e.target===id)set.add(e.source)});return set}
  focus(id,e){const c=this.connected(id);this.nodes.forEach((o,k)=>{o.el.classList.toggle('dim',!c.has(k));o.el.classList.toggle('hover',k===id)});this.edges.forEach(o=>{const hit=o.data.source===id||o.data.target===id;o.el.classList.toggle('dim',!hit);o.el.classList.toggle('focus',hit)});this.showTip(this.nodes.get(id).data,e)}
  unfocus(){if(this.drag)return;this.nodes.forEach(o=>o.el.classList.remove('dim','hover'));this.edges.forEach(o=>o.el.classList.remove('dim','focus'));this.tip?.classList.remove('show')}
  showTip(n,e){
    if(!this.tip)return;const state=String(n.state||n.status||'').replaceAll('_',' ');this.tip.replaceChildren();const title=document.createElement('b'),desc=document.createElement('small'),meta=document.createElement('div'),st=document.createElement('span'),down=document.createElement('span');title.textContent=String(n.label||'');desc.textContent=String(n.description||'');meta.className='tip-meta';st.textContent=state;down.textContent=`${Number(n.unlock_count)||0} downstream`;meta.append(st,down);this.tip.append(title,desc,meta);
    // Keep the tooltip in a deterministic CSS-anchored position. This avoids
    // inline style writes, prevents viewport clipping and keeps a strict CSP.
    this.tip.classList.add('show')
  }
  select(id){this.nodes.forEach((o,k)=>o.el.classList.toggle('selected',k===id));const node=this.nodes.get(id);if(node)this.onSelect(node.data)}
  zoom(f){const r=this.stage.getBoundingClientRect();this.zoomAt(f,r.left+r.width/2,r.top+r.height/2)}
  fit(){
    const w=this.stage.clientWidth,h=this.stage.clientHeight;if(!this.positions.size||!w||!h)return;
    const xs=[...this.positions.values()].map(p=>p.x),ys=[...this.positions.values()].map(p=>p.y);
    const minX=Math.min(...xs)-70,maxX=Math.max(...xs)+70,minY=Math.min(...ys)-64,maxY=Math.max(...ys)+64;
    const fitScale=Math.min((w-32)/Math.max(1,maxX-minX),(h-32)/Math.max(1,maxY-minY),1.2);
    if(w<640&&fitScale<0.72){
      const s=0.72;this.view.scale=s;
      const focus=this.data.nodes.find(n=>n.status==='recommended')||this.data.nodes[0];
      const fp=focus&&this.positions.get(focus.id);
      if(fp){
        this.view.x=Math.max(w-maxX*s-16,Math.min(16-minX*s,w/2-fp.x*s));
        this.view.y=Math.max(h-maxY*s-16,Math.min(16-minY*s,h/2-fp.y*s));
      }else{
        this.view.x=16-minX*s;this.view.y=(h-(minY+maxY)*s)/2;
      }
    }else{
      this.view.scale=fitScale;this.view.x=(w-(minX+maxX)*fitScale)/2;this.view.y=(h-(minY+maxY)*fitScale)/2;
    }
    this.applyTransform()
  }
}
window.PathFinderGraph=PathFinderGraph;
})();
