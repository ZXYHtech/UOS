'use strict';
// Build a virtual hierarchy from indexed paths. No filesystem operations.
const atlasMap=(()=>{
 const pane=el('atlasMap');
 let lastInventory='';
 const groups=[
  ['工程研发','电路设计 嵌入式 机械设计 物料清单 测试验证 数据库 网页 网络 人工智能 脚本 配置'],
  ['业务运营','采购 销售 合同 仓储 财务'],
  ['项目资料','说明文档 会议 研究笔记 项目管理 报告 电子表格 演示文稿'],
  ['图像内容','设计素材 含文字 动物 人物 汽车 建筑 食物 截图'],
  ['文件类型',Object.values(kinds).join(' ')],
  ['格式后缀',''],['整理线索','重复']
 ];
 const tones=['#256e62','#ae6718','#4768b2','#9853a8','#207e99','#6753b1','#ba5563'];
 const markers=/^(package\.json|pyproject\.toml|cargo\.toml|go\.mod|cmakelists\.txt|pom\.xml|platformio\.ini|\.project|.+\.(sln|xcodeproj|prjpcb|kicad_pro|uvprojx|ioc))$/i;
 let rows=[],projects=[],byTag,trail=[],term='',tab='tags',focus=null,only=true;
 let nodes=[],expanded=new Set(),pages=new Map(),zoom=1,x=0,y=0,bounds,drag,needsFit=true;
 const button=(action,label,arg='',style='')=>'<button type="button" class="'+style+'" data-map="'+action+'" data-value="'+esc(arg)+'">'+label+'</button>';
 pane.innerHTML='<div class="mtools"><div id="mswitch"></div><div class="sp"></div>'+
  button('back','← 返回')+button('collapse','收起分支')+button('fit','适应画布')+button('full','全屏')+
  '</div><div id="crumbs"></div><div id="viewport" tabindex="0" aria-label="分类思维导图"><div id="world"></div>'+
  '<div id="emptyMap" hidden></div><div class="zoom">'+button('minus','−')+button('one','100%')+button('plus','＋')+
  '</div><span id="hint">滚轮缩放 · 拖动平移 · 点击节点进入</span></div>';
 const viewport=el('viewport'),world=el('world');
 function reset(tag=''){
  tab='tags';focus=tag?{kind:'tag',name:tag}:null;trail=[];only=true;term='';expanded.clear();pages.clear();needsFit=true;
  pane.classList.remove('full')
 }
 function show(items,roots){
  const signature=JSON.stringify([roots,items.map(x=>[x.id,x.updated,x.duplicate])]);
  if(signature===lastInventory&&!needsFit)return;
  lastInventory=signature;
  rows=items.filter(r=>r.kind!=='folder');
  const paths=new Map(roots.map(r=>[r.id,r.path]));
  const marked=new Set(),dirs=new Map(),buckets=new Map();
  byTag=new Map();
  for(const f of items){
   const rootPath=paths.get(f.root_id);
   const sep=rootPath.includes('\\')?'\\':'/';
   const parts=f.path.slice(rootPath.length).split(sep).filter(Boolean);
   const name=parts.pop();
   if(markers.test(name))marked.add(JSON.stringify([f.root_id,...parts]));
   dirs.set(f.id,{rootPath,sep,parts});
  }
  for(const f of rows){
   const {rootPath,sep,parts}=dirs.get(f.id);
   let depth=parts.length;
   while(depth>=0&&!marked.has(JSON.stringify([f.root_id,...parts.slice(0,depth)])))depth--;
   const detected=depth>=0;
   if(!detected)depth=Math.min(1,parts.length);
   const path=[rootPath.replace(/[\\/]$/,''),...parts.slice(0,depth)].join(sep)||rootPath;
   const projectId=JSON.stringify([f.root_id,...parts.slice(0,depth)]);
   if(!buckets.has(projectId))buckets.set(projectId,{name:depth?parts[depth-1]:nameOf(rootPath),path:depth?path:rootPath,projectId,detected,entries:[]});
   const tags=new Set([kinds[f.kind],...f.tags]);
   if(f.ai)tags.add('AI 线索');if(f.duplicate)tags.add('重复');
   for(const t of tags)byTag.set(t,1+(byTag.get(t)||0));
   buckets.get(projectId).entries.push({f,tags,parts:parts.slice(depth)});
  }
  projects=[...buckets.values()].sort((a,b)=>a.name.localeCompare(b.name,'zh'));
  render()
 }
 function groupFor(tag){
  if(tag==='AI 线索')return 6;
  const i=groups.findIndex(g=>g[1].split(' ').includes(tag));
  return i>=0?i:/^[A-Z0-9]+$/.test(tag)?5:3
 }
 function projectNode(p,tag){
  const count=tag?p.entries.filter(e=>e.tags.has(tag)).length:p.entries.length;
  return {label:p.name,sub:p.path,kind:'project',projectId:p.projectId,tag,count,icon:'folder',tone:p.detected?0:1}
 }
 function filesTree(p){
  const prefix=focus.parts||[];
  const entries=p.entries.filter(e=>(!only||!focus.tag||e.tags.has(focus.tag))&&prefix.every((s,i)=>s===e.parts[i]));
  const folders=new Map(),types=new Map();
  for(const {f,parts} of entries){
   const dir=parts[prefix.length];
   if(dir!==undefined){
    if(!folders.has(dir))folders.set(dir,{label:dir,kind:'dir',parts:[...prefix,dir],count:0,icon:'folder',tone:1});
    folders.get(dir).count++;
   }else{
    if(!types.has(f.kind))types.set(f.kind,{label:kinds[f.kind],kind:'type',icon:f.kind,tone:4,children:[],key:'type:'+f.kind});
    types.get(f.kind).children.push({label:f.name,kind:'file',icon:f.kind,sub:f.path,id:f.id,tone:2});
   }
  }
  return {label:prefix.at(-1)||p.name,count:entries.length,children:[...folders.values(),...types.values()].sort((a,b)=>a.label.localeCompare(b.label,'zh'))}
 }
 function tree(){
  if(focus?.kind==='project'){
   const p=projects.find(p=>p.projectId===focus.projectId);
   return p?filesTree(p):{label:'工程已移出',children:[]}
  }
  if(focus?.kind==='tag'){
   return {label:focus.name,count:byTag.get(focus.name)||0,children:projects.map(p=>projectNode(p,focus.name)).filter(n=>n.count)}
  }
  const matches=s=>s.toLowerCase().includes(term.toLowerCase());
  if(tab==='projects')return {label:'工程目录',children:projects.filter(p=>matches(p.path)).map(p=>projectNode(p,''))};
  const categories=groups.map(([label],tone)=>({label,tone,kind:'category',key:'category:'+tone,children:[]}));
  for(const [tag,count] of byTag){
   const tone=groupFor(tag);
   if(matches(tag)||matches(categories[tone].label))categories[tone].children.push({label:tag,kind:'tag',tone,count})
  }
  for(const cat of categories)cat.children.sort((a,b)=>b.count-a.count||a.label.localeCompare(b.label,'zh'));
  return {label:term?'匹配标签':'全部标签',count:categories.reduce((sum,c)=>sum+c.children.length,0),children:categories.filter(c=>c.children.length)}
 }
 function go(next){
  trail.push({focus,tab,term,only});focus=next;term='';el('q').value='';only=true;resetLayout()
 }
 function resetLayout(){expanded.clear();pages.clear();needsFit=true;render()}
 function search(value){term=value.trim();focus=null;trail=[];resetLayout()}
 function pageOf(children,key){
  const total=children.length,limit=key==='root'?18:key.startsWith('category:')?4:8;
  if(total<=limit)return children;
  const page=(pages.get(key)||0)%Math.ceil(total/limit);
  return children.slice(page*limit,(page+1)*limit).concat({label:'换一页 · '+(page+1)+'/'+Math.ceil(total/limit),kind:'more',key,tone:5})
 }
 function render(){
  el('q').placeholder=tab==='tags'?'搜索标签，如采购、嵌入式、PDF…':'搜索工程名或目录路径…';
  el('mswitch').innerHTML=button('tags','分类标签','',''+(tab==='tags'?'chosen':''))+button('projects','工程目录','',tab==='projects'?'chosen':'');
  const project=projects.find(p=>p.projectId===focus?.projectId);
  const tag=focus?.tag||focus?.name;
  el('crumbs').innerHTML=button('home',tab==='tags'?'全部标签':'全部工程')+
   (tag?' / '+button('tag',esc(tag),tag):'')+
   (project?' / '+button('level',esc(project.name),'0')+(focus.parts||[]).map((d,i)=>' / '+button('level',esc(d),i+1)).join(''):'')+
   (project&&tag?button('scope',only?'查看完整工程':'只看标签命中','','scope'):'')+
   '<span class="sp"></span><small>'+esc(project?project.path:focus?'选择工程进入目录':tab==='tags'?byTag.size+' 个标签 · '+rows.length+' 个文件':projects.length+' 个工程与目录')+'</small>';
  pane.querySelector('[data-map="back"]').disabled=!trail.length&&!focus;
  const root=tree();
  const toggle=pane.querySelector('[data-map="collapse"]');
  toggle.hidden=!root.children.some(n=>n.children);toggle.textContent=expanded.size?"展开分支":"收起分支";
  const empty=el('emptyMap');
  empty.hidden=!!root.children.length;
  empty.innerHTML=empty.hidden?'':blank('map',rows.length?'没有匹配项':'还没有文件',rows.length?'试试其他标签，或返回全景。':'请先添加一个包含文件的监测目录。',rows.length?button('home','返回全景','','outline'):btn('add','添加目录','','primary'));
  if(!root.children.length){world.replaceChildren();return}
  layout(root)
 }
 function layout(root){
  const sides=[[],[]],heights=[0,0],lines=[];
  nodes=[];
  const branches=pageOf(root.children,'root');
  for(const n of branches){
   n.open=n.children&&!expanded.has(n.key);
   n.visible=n.open?pageOf(n.children,n.key):[];
   n.height=Math.max(n.visible.length,1)*56+14;
  }
  for(const n of branches.sort((a,b)=>b.height-a.height)){
   const side=heights[0]<=heights[1]?0:1;
   sides[side].push(n);heights[side]+=n.height
  }
  const place=(n,x,y,w)=>{
   n.x=x;n.y=y;n.w=w;nodes.push(n)
  };
  place(root,0,0,154);
  function edge(a,b,dir){
   const x0=a.x+dir*a.w/2,x1=b.x-dir*b.w/2,mid=(x0+x1)/2;
   lines.push('<path stroke="'+tones[b.tone]+'" d="M'+x0+' '+a.y+' C'+mid+' '+a.y+','+mid+' '+b.y+','+x1+' '+b.y+'"/>')
  }
  sides.forEach((side,i)=>{
   let top=-heights[i]/2;
   const dir=i?-1:1;
   for(const n of side){
    const w=n.kind==='project'||n.kind==='dir'?232:146;
    place(n,dir*(127+w/2),top+n.height/2,w);edge(root,n,dir);
    n.visible.forEach((kid,j)=>{
     const width=kid.kind==='file'?220:146;
     place(kid,dir*(127+w+44+width/2),top+35+j*56,width);edge(n,kid,dir)
    });
    top+=n.height
   }
  });
  bounds={left:Math.min(...nodes.map(n=>n.x-n.w/2)),right:Math.max(...nodes.map(n=>n.x+n.w/2)),height:Math.max(...heights,100)};
  world.innerHTML='<svg class="edges" width="1" height="1" aria-hidden="true">'+lines.join('')+'</svg>'+nodes.map((n,i)=>{
   const title=n.sub||n.label;
   return '<button class="node '+(n.kind||'central')+'" data-map="node" data-value="'+i+'" title="'+esc(title)+'" style="--tone:'+(tones[n.tone]||tones[0])+';width:'+n.w+'px;left:'+(n.x-n.w/2)+'px;top:'+n.y+'px">'+
    (n.icon?icon(n.icon):n.kind==='tag'?'<em>#</em>':'')+'<span>'+esc(n.label)+(n.kind==='project'?'<small>'+esc(n.sub)+'</small>':'')+'</span>'+
    (n.kind==='more'?'': '<b>'+(n.count??n.children?.length??'')+'</b>')+(n.kind&&n.children?(n.open?'−':'+'):'')+'</button>'
  }).join('');
  if(needsFit){fit(false);needsFit=false}else transform()
 }
 function transform(){
  world.style.transform='translate('+x+'px,'+y+'px) scale('+zoom+')';
  pane.querySelector('[data-map="one"]').textContent=Math.round(zoom*100)+'%'
 }
 function fit(entire=true){
  if(!bounds)return;
  const w=viewport.clientWidth,h=viewport.clientHeight;
  zoom=Math.max(entire ? .04 : .48,Math.min(1.1,(w-48)/(bounds.right-bounds.left),(h-72)/bounds.height));
  x=w/2-zoom*(bounds.left+bounds.right)/2;y=h/2;transform()
 }
 function scale(z,cx=viewport.clientWidth/2,cy=viewport.clientHeight/2){
  const next=Math.max(.04,Math.min(2.5,z));x=cx+(x-cx)*next/zoom;y=cy+(y-cy)*next/zoom;zoom=next;transform()
 }
 function activate(n){
  if(!n)return;
  if(n.kind==='file')return detail(n.id).catch(fail);
  if(n.kind==='tag')return go({kind:'tag',name:n.label});
  if(n.kind==='project')return go({kind:'project',projectId:n.projectId,tag:n.tag,parts:[]});
  if(n.kind==='dir')return go({...focus,parts:n.parts});
  if(n.kind==='more')pages.set(n.key,(pages.get(n.key)||0)+1);
  else if(n.children&&n.kind){if(expanded.has(n.key))expanded.delete(n.key);else expanded.add(n.key)}
  else return fit();
  needsFit=true;render()
 }
 pane.addEventListener('click',e=>{
  const b=e.target.closest('[data-map]');if(!b)return;
  const {map:op,value:v}=b.dataset;
  if(op==='node')return activate(nodes[+v]);
  if(op==='fit')return fit();
  if(op==='full'){pane.classList.toggle('full');return fit(false)}
  if(op==='minus'||op==='plus'||op==='one')return scale(op==='one'?1:zoom*(op==='minus' ? .83 : 1.2));
  if(op==='collapse'){
   const keys=nodes.filter(n=>n.kind&&n.children).map(n=>n.key);
   expanded=!expanded.size?new Set(keys):new Set();
   needsFit=true;render();return
  }
  if(op==='scope'){only=!only;resetLayout();return}
  if(op==='level')return go({...focus,parts:focus.parts.slice(0,+v)});
  if(op==='tag')return go({kind:'tag',name:v});
  if(op==='back'&&trail.length){
   ({focus,tab,term,only}=trail.pop());
  }else{
   if(op==='tags'||op==='projects')tab=op;
   focus=null;trail=[];term='';only=true
  }
  el('q').value=term;resetLayout()
 });
 viewport.addEventListener('wheel',e=>{
  e.preventDefault();const r=viewport.getBoundingClientRect();
  scale(zoom*Math.exp(-e.deltaY*.0016),e.clientX-r.left,e.clientY-r.top)
 },{passive:false});
 viewport.onpointerdown=e=>{
  if(e.button!==0||e.target.closest('button'))return;
  drag=[e.clientX-x,e.clientY-y];viewport.setPointerCapture(e.pointerId)
 };
 viewport.onpointermove=e=>{if(drag){x=e.clientX-drag[0];y=e.clientY-drag[1];transform()}};
 viewport.onlostpointercapture=()=>drag=null;
 document.addEventListener('keydown',e=>{if(e.key==='Escape'&&!el('modal').open&&pane.classList.contains('full')){pane.classList.remove('full');fit(false)}});
 window.addEventListener('resize',()=>{if(!pane.hidden)fit(false)});
 return {show,reset,search}
})();
