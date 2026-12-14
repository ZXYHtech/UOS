'use strict';
const projectHub=(()=>{
 let list=[],revision=-1,selected='',type='',query='',card=null,serial=0,filter='',base='',offset=0,find='',timer;
 const box=el('content');
 const b=(cmd,label,arg='',cls='')=>btn('hub-'+cmd,label,arg,cls);
 const symbol=t=>({'单片机固件':'芯','桌面与移动应用':'端','软件与工具':'码','网站与服务':'网','资料与研究':'研','设计与媒体':'图'}[t]||'项');
 const stamp=t=>'<i class="hubStamp" data-type="'+esc(t)+'">'+symbol(t)+'</i>';
 const pathText=p=>'<small class="hubPath" title="'+esc(p)+'">'+esc(p)+'</small>';
 function reset(){selected=type=query='';card=null;serial++}
 async function show(rev){
  const n=++serial;
  if(revision!==rev){
   if(!list.length)box.innerHTML=blank('projects','识别本地项目中…','正在关联工程、文档和应用');
   const next=await api('projects');
   if(n!==serial||view!=='projects')return;
   list=next;revision=rev;
   if(!list.some(x=>x.id===selected))selected=''
  }
  if(selected)await open(selected,false);else draw()
 }
 function draw(){
  const q=query.toLowerCase().trim();
  const found=list.filter(x=>[x.title,x.intro,x.type,x.chip,x.path,...x.tools].join(' ').toLowerCase().includes(q));
  const types=[...new Set(list.map(x=>x.type))];
  const rows=found.filter(x=>!type||x.type===type);
  box.innerHTML='<div class="hubTabs">'+['',...types].map(t=>b('type',esc(t||'全部项目')+' <em>'+num(t?found.filter(x=>x.type===t).length:found.length)+'</em>',t,t===type?'chosen':'')).join('')+'</div>'+
   '<div class="sectionLine"><strong>'+num(rows.length)+' 个项目</strong><small>按本机工程配置和资料自动识别 · 未归入项目的文件可在全局总览查看</small></div>'+
   '<div class="hubCards">'+rows.map(x=>b('open',
    '<div class="hubTitle">'+stamp(x.type)+'<div><strong>'+esc(x.title)+'</strong><small>'+esc(x.type)+(x.chip?' · '+esc(x.chip):'')+'</small></div></div>'+
    '<p>'+esc(x.intro)+'</p>'+pathText(x.path)+
    '<div class="hubFoot"><span>'+esc(x.stage)+'</span><span>'+num(x.total)+' 项'+(x.copies>1?' · '+x.copies+' 份工程':'')+'</span><time>'+date(x.updated).slice(0,10)+'</time></div>',x.id,'hubCard')).join('')+'</div>'+
    (rows.length?'':blank('projects',list.length?'没有匹配的项目':'尚未发现项目','可搜索型号或工程目录，或在全局总览中查看全部文件。',btn('view','全局总览','overview')))
 }
 function search(q){query=q;selected='';type='';serial++;draw()}
 async function open(id,scroll=true){
  const n=++serial;
  const x=await api('projects',{project:id});
  if(n!==serial||view!=='projects')return;
  selected=id;card=x;
  const ready=x.evidence.filter(e=>e.category).length,pr=x.progress;
  const completion=pr.total?('任务完成 '+pr.done+'/'+pr.total+' · '+Math.round(pr.done/pr.total*100)+'%'):(pr.pending.length?'待验证':'进度未记录');
  const shortcuts=x.launch.map(l=>b('launch',icon('play')+esc(l.role)+' · '+esc(l.name),l.id,'outline')).join('');
  const lines=x.features.map(s=>'<li>'+esc(s)+'</li>').join('');
  const fileTypes=['项目源码','工程配置','编译依赖','构建产物','项目资料','测试代码','验证资料','AI 协作','AI 源码线索','设计素材','其他文件'];
  const fileCells=[...new Set([...fileTypes,...Object.keys(x.counts)])].filter(k=>x.counts[k]||k==='AI 源码线索').map(k=>b('section',esc(k)+'<strong>'+num(x.counts[k])+'</strong>',k,'hubCell')).join('');
  const notes=x.versions.map((v,i)=>b('location',
   '<strong>'+esc(v.versions[0]||nameOf(v.path))+'</strong>　'+num(v.files)+' 项 · '+date(v.time).slice(0,10)+pathText(v.path)+
   (v.versions.length>1?'<small>文档另提及 '+esc(v.versions.slice(1).join('、'))+'</small>':'')+
   (v.warning?'<small class="hubWarn">'+esc(v.warning)+'</small>':''),i,'hubLocation')).join('');
  const relations=x.links.map((l,i)=>b('location',
   '<strong>'+esc(l.role)+'</strong>　'+esc(nameOf(l.path))+' · '+num(l.count)+' 项'+pathText(l.path)+
   '<small>关联依据 · '+esc(l.source.includes('README')?l.source:nameOf(l.source))+'</small>',i+x.versions.length,'hubLocation')).join('');
  box.innerHTML='<div class="hubBack">'+b('back','← 全部项目')+'<span class="sp"></span>'+b('section',icon('search')+' 查找项目文件','全部','outline')+'</div>'+
   '<section class="hubHero"><div class="hubHeroMain"><div class="hubTitle">'+stamp(x.type)+'<div><h2>'+esc(x.title)+'</h2><small>'+esc(x.type)+(x.chip?'　·　'+esc(x.chip):'')+'　·　'+num(x.total)+' 项　·　最近修改 '+date(x.updated)+'</small></div></div>'+
   '<p>'+esc(x.intro)+'</p><div class="hubActions">'+shortcuts+b('section','查看源码','项目源码','outline')+b('section','查看资料','项目资料','outline')+'</div></div>'+
   '<div class="hubScore"><div><strong>'+completion+'</strong>　证据 '+ready+'/'+x.evidence.length+'</div>'+
   '<div class="hubChecks">'+x.evidence.map(e=>e.category?b('section','✓ '+esc(e.label),e.category,'hit'):'<span>○ '+esc(e.label)+'</span>').join('')+'</div><small>'+esc(x.stage)+' · 实际验收状态未确认</small></div></section>'+
    (pr.pending.length?'<div class="pendingNotes"><b>待跟进 · 来自项目文档</b>'+pr.pending.map(t=>btn('detail',esc(t.label)+' <small>↗ '+esc(t.name)+'</small>',t.id,'')).join('')+'</div>':'')+
   '<div class="hubColumns"><div><section class="hubBlock"><h3>项目组成</h3><div class="hubCells">'+fileCells+'</div><small>AI 协作文件只说明存在相关记录。源码作者未核实。</small></section>'+
   '<section class="hubBlock"><h3>基本功能</h3>'+(lines?'<ul>'+lines+'</ul>':'<p>没有找到明确的功能清单，可在资料中查看说明。</p>')+'</section></div>'+
   '<div><section class="hubBlock"><h3>工程与版本</h3>'+notes+'</section>'+
   (relations?'<section class="hubBlock"><h3>关联工具与资料</h3>'+relations+'</section>':'')+
   '<section class="hubBlock"><h3>最近修改</h3>'+x.recent.map(r=>btn('detail','<span>'+esc(r.name)+'</span><small>'+date(r.time).slice(5)+'</small>',r.id,'hubChange')).join('')+'</section></div></div>';
  if(scroll)window.scrollTo(0,0)
 }
 async function files(){
  const n=++serial;
  const data=await api('projects',{project:selected,category:filter,base,offset,query:find});
  if(n!==serial||!el('hubRows'))return;
  el('hubRows').innerHTML=data.rows.map(r=>btn('detail','<b>'+esc(r.name)+'</b> · '+esc(r.category)+pathText(r.path),r.id,'hubLocation')).join('')||'<p>没有检测到相关文件。</p>';
  el('hubPager').innerHTML='<small>'+num(data.total)+' 项</small><span class="sp"></span>'+(offset?b('prev','上一页'):'')+(offset+60<data.total?b('next','下一页'):'')
 }
 async function act(cmd,arg){
  if(cmd==='type'){type=arg;draw()}
  if(cmd==='open')return open(arg);
  if(cmd==='back'){selected='';serial++;draw();window.scrollTo(0,0)}
  if(cmd==='section'||cmd==='location'){
   filter=cmd==='section'?arg:'全部';base=cmd==='location'?[...card.versions,...card.links][+arg].path:'';
   offset=0;find='';
   dialog(card.title+' · '+(base?nameOf(base):filter),'<div class="line"><input id="hubFind" placeholder="在此范围查找名称或路径"></div><div id="hubRows"></div><div id="hubPager"></div>');
   el('hubFind').oninput=e=>{find=e.target.value;offset=0;clearTimeout(timer);timer=setTimeout(()=>files().catch(fail),200)};
   return files()
  }
  if(cmd==='prev'||cmd==='next'){offset+=cmd==='prev'?-60:60;return files()}
  if(cmd==='launch'||cmd==='confirm'){
   const app=card.launch.find(l=>l.id===+arg);
   if(!app)throw Error('应用记录已变化');
   if(cmd==='launch')return dialog('启动本机应用','<h3>'+esc(app.name)+'</h3><p class="path">'+esc(app.path)+'</p><p>请确认此应用可信。应用自行管理网络和设备访问。文件图谱只打开应用，不执行烧录。</p><div class="end">'+btn('close','取消')+b('confirm','确认启动',app.id,'primary')+'</div>');
   await api('launch',{project:selected,id:app.id,expected:app.path,confirm:true});closeModal();toast('已请求系统启动应用')
  }
 }
 return {show,search,reset,act}
})();
