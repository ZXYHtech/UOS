'use strict';
// Build a virtual hierarchy from indexed paths. No filesystem operations.
const atlasMap=(()=>{
 const pane=el('atlasMap');
 let lastInventory='',request=0,mode='auto',listing=false,total=0,folderData={entries:[],folders:{}};
 const groups=[
  ['工程研发','电路设计 嵌入式 机械设计 物料清单 测试验证 数据库 网页 网络 人工智能 脚本 配置'],
  ['业务运营','采购 销售 合同 仓储 财务'],
  ['项目资料','说明文档 会议 研究笔记 项目管理 报告 电子表格 演示文稿'],
  ['图像内容','设计素材 含文字 动物 人物 汽车 建筑 食物 截图'],
  ['文件类型',Object.values(kinds).join(' ')],
  ['格式后缀',''],['整理线索','重复']
 ];
 const tones=['#256e62','#ae6718','#4768b2','#9853a8','#207e99','#6753b1','#ba5563'];

 let projects=[],byTag=new Map(),trail=[],term='',tab='tags',focus=null,only=true;
 let nodes=[],expanded=new Set(),zoom=1,x=0,y=0,bounds,drag,needsFit=true;
 const button=(action,label,arg='',style='')=>'<button type="button" class="'+style+'" data-map="'+action+'" data-value="'+esc(arg)+'">'+label+'</button>';
 pane.innerHTML='<div class="mtools"><div id="mswitch"></div><div class="sp"></div>'+
  button('wall','标签全景')+button('list','完整清单')+button('back','← 返回')+button('collapse','收起分支')+button('fit','适应画布')+button('full','全屏')+
  '</div><div id="crumbs"></div><div id="wall" hidden></div><div id="outline" hidden></div><div id="viewport" tabindex="0" aria-label="分类思维导图"><div id="world"></div>'+
  '<div id="emptyMap" hidden></div><div class="zoom">'+button('minus','−')+button('one','100%')+button('plus','＋')+
  '</div><span id="hint">滚轮缩放 · 拖动平移 · 点击节点进入</span></div>';
 const viewport=el('viewport'),world=el('world');
 function reset(tag=''){
  mode='auto';listing=false;tab='tags';focus=tag?{kind:'tag',name:tag}:null;trail=[];only=true;term='';expanded.clear();needsFit=true;
  pane.classList.remove('full')
 }
 async function show(rev,files){
  const n=++request;
  total=files;
  const tag=focus?.kind==='tag'?focus.name:(only?focus?.tag:'');
  const project=focus?.projectId;
  const params={tag,project,parts:focus?.parts||[],projects:tab==='projects'||!!tag};
  const key=JSON.stringify([rev,params]);
  if(lastInventory!==key){
   const data=await api('graph',params);
   if(n!==request||view!=='map')return;
   if(data.tags)byTag=new Map(Object.entries(data.tags));
   if(data.projects)projects=data.projects;
   if(data.entries)folderData=data;
   lastInventory=key;
   needsFit=true
  }
  render()
 }
 function groupFor(tag){
  if(tag==='AI 线索')return 6;
  const i=groups.findIndex(g=>g[1].split(' ').includes(tag));
  return i>=0?i:/^[A-Z0-9]+$/.test(tag)?5:3
 }
 function projectNode(p,tag){
  return {label:p.name,sub:p.path,kind:'project',projectId:p.projectId,tag,count:p.count,icon:'folder',tone:0}
 }
 function filesTree(p){
  const prefix=focus.parts||[],types=new Map();
  const folders=Object.entries(folderData.folders).map(([label,count])=>({label,count,kind:'dir',parts:[...prefix,label],icon:'folder',tone:1}));
  for(const f of folderData.entries){
   if(!types.has(f.kind))types.set(f.kind,{label:kinds[f.kind],kind:'type',icon:f.kind,tone:4,children:[],key:'type:'+f.kind});
   types.get(f.kind).children.push({label:f.name,kind:'file',icon:f.kind,sub:f.path,id:f.id,tone:2})
  }
  return {label:prefix.at(-1)||p.name,count:folderData.entries.length+folders.reduce((n,f)=>n+f.count,0),children:[...folders,...types.values()]}
 }
 function tree(){
  if(focus?.kind==='project'){
   const p=projects.find(p=>p.projectId===focus.projectId);
   return p?filesTree(p):{label:'工程已移出',children:[]}
  }
  if(focus?.kind==='tag'){
   return {label:focus.name,count:projects.reduce((n,p)=>n+p.count,0),children:projects.map(p=>projectNode(p,focus.name)).filter(n=>n.count)}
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
 function resetLayout(){expanded.clear();needsFit=true;show(dataPage.rev,total).catch(fail)}
 function search(value){term=value.trim();focus=null;trail=[];resetLayout()}
 const outline=el('outline');
 let lines=[];
 function paintList(){
  const first=Math.max(0,Math.floor(outline.scrollTop/46)-4);
  const limit=Math.ceil(outline.clientHeight/46)+10;
  outline.firstElementChild.innerHTML=lines.slice(first,first+limit).map(({n,level},j)=>
   '<button data-map="line" data-value="'+(first+j)+'" style="top:'+((first+j)*46)+'px;padding-left:'+(18+level*26)+'px" title="'+esc(n.sub||n.label)+'">'+
   (n.children?icon('map'):n.icon?icon(n.icon):'#')+'<b>'+esc(n.label)+'</b><small>'+esc(n.sub||'')+'</small><span class="sp"></span>'+(n.kind==='file'?'':num(n.count??n.children?.length??0))+'</button>').join('')
 }
 outline.onscroll=paintList;
 function render(){
  el('q').placeholder=tab==='tags'?'搜索标签，如采购、嵌入式、PDF…':'搜索工程名或目录路径…';
  el('mswitch').innerHTML=button('tags','分类标签','',''+(tab==='tags'?'chosen':''))+button('projects','工程目录','',tab==='projects'?'chosen':'');
  const project=projects.find(p=>p.projectId===focus?.projectId);
  const tag=focus?.tag||focus?.name;
  el('crumbs').innerHTML=button('home',tab==='tags'?'全部标签':'全部工程')+
   (tag?' / '+button('tag',esc(tag),tag):'')+
   (project?' / '+button('level',esc(project.name),'0')+(focus.parts||[]).map((d,i)=>' / '+button('level',esc(d),i+1)).join(''):'')+
   (project&&tag?button('scope',only?'查看完整工程':'只看标签命中','','scope'):'')+
   '<span class="sp"></span><small>'+esc(project?project.path:focus?'选择工程进入目录':tab==='tags'?byTag.size+' 个标签 · '+total+' 个文件':projects.length+' 个工程与目录')+'</small>';
  pane.querySelector('[data-map="back"]').disabled=!trail.length&&!focus;
  const root=tree();
  const wall=el('wall'),isTags=!focus&&tab==='tags';
  wall.hidden=true;
  pane.querySelector('[data-map="wall"]').hidden=!isTags;
  const toggle=pane.querySelector('[data-map="collapse"]');
  toggle.hidden=!root.children.some(n=>n.children);toggle.textContent=expanded.size?"展开分支":"收起分支";
  const empty=el('emptyMap');
  empty.hidden=!!root.children.length;
  empty.innerHTML=empty.hidden?'':blank('map',total?'没有匹配项':'还没有文件',total?'试试其他标签，或返回全景。':'请先添加一个包含文件的监测目录。',total?button('home','返回全景','','outline'):btn('add','添加目录','','primary'));
  if(!root.children.length){outline.hidden=true;viewport.hidden=false;world.replaceChildren();return}
  lines=[];
  for(const n of root.children){
   lines.push({n,level:0});
   if(n.children&&!expanded.has(n.key))for(const kid of n.children)lines.push({n:kid,level:1})
  }
  if(isTags&&(mode==='wall'||(mode==='auto'&&lines.length>42))){
   outline.hidden=viewport.hidden=true;wall.hidden=false;listing=true;
   pane.querySelector('[data-map="list"]').textContent='思维导图';
   wall.innerHTML=root.children.map(c=>'<section style="--tone:'+tones[c.tone]+'"><h3>'+esc(c.label)+'　'+c.children.length+'</h3>'+c.children.map(k=>button('tag',esc(k.label)+' <b>'+num(k.count)+'</b>',k.label)).join('')+'</section>').join('');
   toggle.hidden=true;return
  }
  if(mode==='auto'||mode==='wall')listing=lines.length>42;
  outline.hidden=!listing;viewport.hidden=listing;
  pane.querySelector('[data-map="list"]').textContent=listing?'思维导图':'完整清单';
  if(listing){
   outline.innerHTML='<div style="height:'+lines.length*46+'px"></div>';outline.scrollTop=0;paintList();return
  }
  layout(root)
 }
 function layout(root){
  const sides=[[],[]],heights=[0,0],lines=[];
  if(root.children.reduce((n,c)=>n+1+(c.visible?.length||c.children?.length||0),0)>1500){
   listing=true;mode='list';render();toast('节点超过 1500，切换至连续清单，点击分支进入');return
  }
  nodes=[];
  const branches=root.children.slice();
  for(const n of branches){
   n.open=n.children&&!expanded.has(n.key);
   n.visible=n.open?n.children:[];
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
  zoom=Math.max(.001,Math.min(1.1,(w-48)/(bounds.right-bounds.left),(h-72)/bounds.height));
  x=w/2-zoom*(bounds.left+bounds.right)/2;y=h/2;transform()
 }
 function scale(z,cx=viewport.clientWidth/2,cy=viewport.clientHeight/2){
  const next=Math.max(.001,Math.min(2.5,z));x=cx+(x-cx)*next/zoom;y=cy+(y-cy)*next/zoom;zoom=next;transform()
 }
 function activate(n){
  if(!n)return;
  if(n.kind==='file')return detail(n.id).catch(fail);
  if(n.kind==='tag')return go({kind:'tag',name:n.label});
  if(n.kind==='project')return go({kind:'project',projectId:n.projectId,tag:n.tag,parts:[]});
  if(n.kind==='dir')return go({...focus,parts:n.parts});
  if(n.children&&n.kind){if(expanded.has(n.key))expanded.delete(n.key);else expanded.add(n.key)}
  else return fit();
  needsFit=true;render()
 }
 pane.addEventListener('click',e=>{
  const b=e.target.closest('[data-map]');if(!b)return;
  const {map:op,value:v}=b.dataset;
  if(op==='wall'){mode='wall';render();return}
  if(op==='list'){listing=!listing;mode=listing?'list':'graph';needsFit=true;render();return}
  if(op==='line')return activate(lines[+v].n);
  if(op==='node')return activate(nodes[+v]);
  if(op==='fit'){if(!el('wall').hidden){el('wall').scrollTop=0;return}if(listing){outline.scrollTop=0;return}return fit()}
  if(op==='full'){pane.classList.toggle('full');if(!el('wall').hidden)return;if(listing&&outline.firstElementChild){paintList();return}return fit(false)}
  if(op==='minus'||op==='plus'||op==='one')return scale(op==='one'?1:zoom*(op==='minus' ? .83 : 1.2));
  if(op==='collapse'){
   const keys=lines.map(x=>x.n).filter(n=>n.kind&&n.children).map(n=>n.key);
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
 window.addEventListener('resize',()=>{if(!pane.hidden){if(listing&&outline.firstElementChild)paintList();else fit(false)}});
 return {show,reset,search}
})();
