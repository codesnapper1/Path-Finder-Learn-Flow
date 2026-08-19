(function(){
class PathFinderGraph{
  constructor(stage,data,onSelect){
    this.stage=stage;this.data=data;this.onSelect=onSelect||(()=>{});this.svg=stage.querySelector('svg');
    this.tip=stage.querySelector('.node-tooltip');this.nodes=new Map();this.positions=new Map();this.edges=[];this.view={x:0,y:0,scale:1};this.drag=null;this.pan=null;this.t=0;
    this.resize=()=>this.layout(true);window.addEventListener('resize',this.resize);this.bind();this.layout(false);this.loop();
  }
  destroy(){cancelAnimationFrame(this.raf);window.removeEventListener('resize',this.resize)}
  bind(){
    this.stage.addEventListener('pointerdown',e=>{if(e.target.closest('.gnode'))return;this.pan={sx:e.clientX,sy:e.clientY,x:this.view.x,y:this.view.y};this.stage.setPointerCapture?.(e.pointerId)});
    this.stage.addEventListener('pointermove',e=>{if(this.pan){this.view.x=this.pan.x+(e.clientX-this.pan.sx);this.view.y=this.pan.y+(e.clientY-this.pan.sy);this.applyTransform()}});
    this.stage.addEventListener('pointerup',()=>{this.pan=null;this.drag=null});
    this.stage.addEventListener('wheel',e=>{e.preventDefault();const old=this.view.scale,next=Math.max(.5,Math.min(2.1,old*(e.deltaY<0?1.09:.92)));const r=this.stage.getBoundingClientRect(),mx=e.clientX-r.left,my=e.clientY-r.top;this.view.x=mx-(mx-this.view.x)*(next/old);this.view.y=my-(my-this.view.y)*(next/old);this.view.scale=next;this.applyTransform()},{passive:false});
  }
  topoDepth(){
    const parents=new Map(this.data.nodes.map(n=>[n.id,Array.isArray(n.parents)?n.parents:Object.keys(n.parents||{})]));const memo=new Map(),visiting=new Set();
    const depth=id=>{if(memo.has(id))return memo.get(id);if(visiting.has(id))return 0;visiting.add(id);const ps=parents.get(id)||[];const d=ps.length?1+Math.max(...ps.map(depth)):0;visiting.delete(id);memo.set(id,d);return d};
    this.data.nodes.forEach(n=>depth(n.id));return memo;
  }
  layout(keep){
    const w=this.stage.clientWidth||800,h=this.stage.clientHeight||580;if(!keep||!this.positions.size){const depths=this.topoDepth(),groups={};this.data.nodes.forEach(n=>{const d=depths.get(n.id)||0;(groups[d]||(groups[d]=[])).push(n)});const maxD=Math.max(...Object.keys(groups).map(Number),1);Object.entries(groups).forEach(([ds,arr])=>{const d=Number(ds),x=100+(w-210)*(d/maxD);arr.sort((a,b)=>a.label.localeCompare(b.label));arr.forEach((n,i)=>{const y=80+(h-160)*((i+1)/(arr.length+1));this.positions.set(n.id,{x,y,baseY:y})})})}this.render();this.fit();
  }
  render(){
    const ns='http://www.w3.org/2000/svg';this.svg.innerHTML='';this.nodes.clear();this.edges=[];this.root=document.createElementNS(ns,'g');this.root.classList.add('graph-root');this.svg.appendChild(this.root);const edgeLayer=document.createElementNS(ns,'g'),nodeLayer=document.createElementNS(ns,'g');this.root.append(edgeLayer,nodeLayer);
    this.data.edges.forEach(e=>{const p=document.createElementNS(ns,'path');p.classList.add('edge');p.dataset.source=e.source;p.dataset.target=e.target;edgeLayer.appendChild(p);this.edges.push({el:p,data:e})});
    this.data.nodes.forEach(n=>{const g=document.createElementNS(ns,'g');g.classList.add('gnode',n.status||n.state);g.dataset.id=n.id;
      const halo=document.createElementNS(ns,'circle');halo.setAttribute('r','31');halo.classList.add('halo');const body=document.createElementNS(ns,'circle');body.setAttribute('r','21');body.classList.add('body');
      const icon=document.createElementNS(ns,'text');icon.setAttribute('text-anchor','middle');icon.setAttribute('y','4');icon.classList.add('node-icon');icon.textContent=n.status==='recommended'?'→':n.state==='verified'?'✓':n.state==='unverified'?'?':'•';
      const label=document.createElementNS(ns,'text');label.setAttribute('text-anchor','middle');label.setAttribute('y','39');label.classList.add('node-label');label.textContent=n.label.length>19?n.label.slice(0,18)+'…':n.label;
      g.append(halo,body,icon,label);nodeLayer.appendChild(g);this.nodes.set(n.id,{el:g,data:n});
      g.addEventListener('pointerenter',e=>this.focus(n.id,e));g.addEventListener('pointerleave',()=>this.unfocus());g.addEventListener('pointerdown',e=>{e.stopPropagation();const pt=this.clientToGraph(e.clientX,e.clientY),pos=this.positions.get(n.id);this.drag={id:n.id,dx:pt.x-pos.x,dy:pt.y-pos.y};g.setPointerCapture?.(e.pointerId)});g.addEventListener('pointermove',e=>{if(this.drag?.id===n.id){const pt=this.clientToGraph(e.clientX,e.clientY),p=this.positions.get(n.id);p.x=pt.x-this.drag.dx;p.y=pt.y-this.drag.dy;p.baseY=p.y;this.updateGeometry();this.showTip(n,e)}});g.addEventListener('pointerup',e=>{if(this.drag?.id===n.id)this.drag=null;g.releasePointerCapture?.(e.pointerId)});g.addEventListener('click',e=>{e.stopPropagation();this.select(n.id)});
    });this.updateGeometry();this.applyTransform();
  }
  clientToGraph(cx,cy){const r=this.stage.getBoundingClientRect();return{x:(cx-r.left-this.view.x)/this.view.scale,y:(cy-r.top-this.view.y)/this.view.scale}}
  path(a,b){const dx=b.x-a.x,curve=Math.max(48,Math.abs(dx)*.4);return`M ${a.x} ${a.y} C ${a.x+curve} ${a.y}, ${b.x-curve} ${b.y}, ${b.x} ${b.y}`}
  updateGeometry(){this.nodes.forEach((o,id)=>{const p=this.positions.get(id);o.el.setAttribute('transform',`translate(${p.x},${p.y})`)});this.edges.forEach(o=>{const a=this.positions.get(o.data.source),b=this.positions.get(o.data.target);if(a&&b)o.el.setAttribute('d',this.path(a,b));const t=this.nodes.get(o.data.target)?.data;o.el.classList.toggle('recommended',t?.status==='recommended')})}
  applyTransform(){this.root?.setAttribute('transform',`translate(${this.view.x},${this.view.y}) scale(${this.view.scale})`)}
  connected(id){const set=new Set([id]);this.data.edges.forEach(e=>{if(e.source===id){set.add(e.target)}if(e.target===id){set.add(e.source)}});return set}
  focus(id,e){const c=this.connected(id);this.nodes.forEach((o,k)=>{o.el.classList.toggle('dim',!c.has(k));o.el.classList.toggle('hover',k===id)});this.edges.forEach(o=>{const hit=o.data.source===id||o.data.target===id;o.el.classList.toggle('dim',!hit);o.el.classList.toggle('focus',hit)});this.showTip(this.nodes.get(id).data,e)}
  unfocus(){if(this.drag)return;this.nodes.forEach(o=>o.el.classList.remove('dim','hover'));this.edges.forEach(o=>o.el.classList.remove('dim','focus'));this.tip?.classList.remove('show')}
  showTip(n,e){if(!this.tip)return;const state=String(n.state||n.status||'').replaceAll('_',' ');this.tip.replaceChildren();const title=document.createElement('b'),desc=document.createElement('small'),meta=document.createElement('div'),st=document.createElement('span'),down=document.createElement('span');title.textContent=String(n.label||'');desc.textContent=String(n.description||'');meta.className='tip-meta';st.textContent=state;down.textContent=`${Number(n.unlock_count)||0} downstream`;meta.append(st,down);this.tip.append(title,desc,meta);const r=this.stage.getBoundingClientRect();let x=e.clientX-r.left+16,y=e.clientY-r.top+16;if(x+250>r.width)x-=265;if(y+120>r.height)y-=135;this.tip.style.left=x+'px';this.tip.style.top=y+'px';this.tip.classList.add('show')}
  select(id){this.nodes.forEach((o,k)=>o.el.classList.toggle('selected',k===id));this.onSelect(this.nodes.get(id).data)}
  zoom(f){this.view.scale=Math.max(.5,Math.min(2.1,this.view.scale*f));this.applyTransform()}
  fit(){const w=this.stage.clientWidth,h=this.stage.clientHeight;if(!this.positions.size)return;const xs=[...this.positions.values()].map(p=>p.x),ys=[...this.positions.values()].map(p=>p.y);const minX=Math.min(...xs)-55,maxX=Math.max(...xs)+55,minY=Math.min(...ys)-55,maxY=Math.max(...ys)+55,s=Math.min((w-35)/(maxX-minX),(h-35)/(maxY-minY),1.2);this.view.scale=s;this.view.x=(w-(minX+maxX)*s)/2;this.view.y=(h-(minY+maxY)*s)/2;this.applyTransform()}
  loop(){this.t+=.012;if(!this.drag){this.nodes.forEach((o,id)=>{const p=this.positions.get(id);if(!p)return;const amp=o.data.status==='recommended'?1.8:.7;p.y=p.baseY+Math.sin(this.t+(id.length%9))*amp});this.updateGeometry()}this.raf=requestAnimationFrame(()=>this.loop())}
}
window.PathFinderGraph=PathFinderGraph;
})();
