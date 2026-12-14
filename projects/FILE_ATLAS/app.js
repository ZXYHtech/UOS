'use strict';
const $=s=>document.querySelector(s),el=id=>document.getElementById(id);
const glyphs={
 map:'M3 4h6v5H3zM15 2h6v5h-6zM15 16h6v5h-6zM9 6h3v12h3M12 5h3',
 plus:'M12 5v14M5 12h14', close:'M6 6l12 12M6 18 18 6',
 all:'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
 box:'M3 5h18v4H3zM5 9v11h14V9M10 13h4', new:'M5 4h14l3 11v5H2v-5zM3 14h5l2 3h4l2-3h5',
 processed:'M21 12a9 9 0 1 1-9-9M9 11l3 3 9-10',
 star:'M12 2l3.1 6.5 7.1 1-5.2 5 1.3 7-6.3-3.3-6.3 3.3 1.3-7-5.2-5 7.1-1z',
 ai:'M10 3l2 6 6 2-6 2-2 7-2-7-6-2 6-2zM19 2v6M16 5h6',
 duplicate:'M9 9h12v12H9zM15 6V3H3v12h3',
 timeline:'M4 5v5h5M4 9a9 9 0 1 1 1 8M12 8v5l3 2',
 folder:'M2 5h8l2 2h10v13H2z',trash:'M3 6h18M6 6l1 15h10l1-15M9 6V3h6v3M10 10v7M14 10v7',
 search:'M17 17l5 5M18 10a8 8 0 1 1-16 0 8 8 0 1 1 16 0',
 refresh:'M20 4v6h-6M4 20v-6h6M20 10A8 8 0 0 0 5 7M4 14a8 8 0 0 0 15 3',
 exit:'M10 4H4v16h6M9 12h12M17 8l4 4-4 4', settings:'M3 7h8M15 7h6M3 17h2M9 17h12M11 4h4v6h-4zM5 14h4v6H5z',
 image:'M3 3h18v18H3zM4 17l6-6 4 4 3-3 4 4M15 8h.1',
 document:'M5 2h9l5 5v15H5zM14 2v6h5M9 12h6M9 16h5',
 code:'M7 6l-6 6 6 6M17 6l6 6-6 6M14 4l-4 16',
 archive:'M5 2h14v20H5zM11 2h2v3h-2v3h2v3h-2M11 14h2v3h-2z',
 video:'M2 5h14v14H2zM16 10l6-3v10l-6-3',audio:'M9 18V5l12-2v13M9 18a3 3 0 1 1-3-3h3M21 16a3 3 0 1 1-3-3h3',
 pause:'M8 5v14M16 5v14', play:'M6 4l13 8-13 8z',missing:'M12 8v5M12 17h.01M12 2L1 21h22z'
};
function icon(k){return '<svg aria-hidden="true" viewBox="0 0 24 24"><path d="'+(glyphs[k]||glyphs.document)+'"/></svg>'}
document.querySelectorAll('[data-i]').forEach(x=>x.insertAdjacentHTML('afterbegin',icon(x.dataset.i)));
const token=location.hash.slice(1);
const kinds={folder:'文件夹',document:'文档',image:'图片',code:'代码',video:'视频',audio:'音频',archive:'压缩包',other:'其他'};
glyphs.projects='M3 6h7l2 2h9v12H3zM7 4h12v2M8 13h8M8 16h5';glyphs.overview=glyphs.all;glyphs.auto=glyphs.processed;
const views={overview:'全局总览',projects:'项目中心',auto:'自动整理',all:'全部文件',map:'分类图谱',new:'等待校验',star:'我的收藏',ai:'AI 线索',duplicate:'重复组',processed:'手动处理',timeline:'变化时间线',trash:'回收区'};
const acts={organize:'归类复制',backup:'备份',zip:'压缩',dedupe:'去重',trash:'移入回收区',mark:'标记已处理'};
const labels={...acts,new:'新发现',changed:'有变化',missing:'已移出',restored:'已恢复',processed:'已处理',modified:'已修改'};
const esc=v=>String(v??'').replace(/[&<>"']/g,x=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[x]));
const size=x=>x<1024?x+' B':x<1048576?(x/1024).toFixed(1)+' KB':x<1073741824?(x/1048576).toFixed(1)+' MB':(x/1073741824).toFixed(2)+' GB';
const date=t=>new Date(t*1000).toLocaleString('zh-CN',{year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false});
const clock=t=>new Date(t*1000).toLocaleTimeString('zh-CN',{hour12:false});
const nameOf=p=>p.split(/[\\/]/).filter(Boolean).pop()||p;
const btn=(cmd,label,arg='',cls='outline')=>'<button class="'+cls+'" data-cmd="'+cmd+'" data-arg="'+esc(arg)+'">'+label+'</button>';
const tags=x=>[...new Set([...(x.ai?['AI 线索']:[]),...(x.duplicate?['重复']:[]),...x.tags])].map(t=>btn('tag',esc(t),t,'tag '+(t==='AI 线索'?'purple':t==='重复'?'amber':''))).join('');
let roots=[],stars=[],view='projects',root=0,page=0,selected=new Set(),sliced=[],status={},version=-1,events=[],trash=[],timer,serial=0,dialogIds=[],query='';
el('kind').innerHTML='<option value="">所有类型</option>'+Object.entries(kinds).map(([k,v])=>'<option value="'+k+'">'+v+'</option>').join('');
async function api(op,data={}){
 const res=await fetch('/api',{method:'POST',headers:{'X-Atlas':token,'Content-Type':'application/json'},body:JSON.stringify({op,...data})});
 const out=await res.json(); if(!res.ok)throw Error(out.error||'会话已失效，请重新启动');return out.data
}
function toast(s){el('toast').textContent=s;el('toast').hidden=false;clearTimeout(timer);timer=setTimeout(()=>el('toast').hidden=true,4200)}
function fail(e){if(el('modal').open)el('error').textContent=e.message;else toast(e.message)}
function dialog(title,html){el('error').textContent='';$('#modal h2').textContent=title;el('body').innerHTML=html;if(!el('modal').open)el('modal').showModal()}
const closeModal=()=>el('modal').close();
let focused=false,refreshing=false, dataPage={}, bucket='', parent='', sha='', scope='', path='', navTrail=[];
const inventory=new Map();
const num=n=>Number(n||0).toLocaleString('zh-CN');
const tone={code:'#398577',document:'#5187d8',image:'#af81ce',audio:'#d19051',video:'#d26170',archive:'#d5aa44',other:'#b4c4c1'};
const categoryColors={'业务资料':'#c98332','工程与源码':'#197766','文档与报告':'#4976c2','图片与影音':'#9567b2','压缩与归档':'#a9813b','AI 线索':'#5d74c6','依赖与缓存':'#8a9f9c','其他文件':'#a3a7b4','等待校验':'#be5937'};
function overview(){
 const {overview:o}=dataPage;
 const nodes=o.children;
 const total=nodes.reduce((n,v)=>n+v.files,0),bytes=nodes.reduce((n,v)=>n+v.bytes,0);
 const split={};for(const n of nodes)for(const [k,v] of Object.entries(n.kinds))split[k]=(split[k]||0)+v;
 const sorted=d=>Object.entries(d).sort((a,b)=>b[1]-a[1]);
 const meter=(d,sum)=>'<div class="segments">'+sorted(d).map(([k,v])=>'<i style="background:'+tone[k]+';width:'+(v/Math.max(1,sum)*100)+'%" title="'+kinds[k]+' '+num(v)+'"></i>').join('')+'</div>';
 const legend=d=>sorted(d).map(([k,v])=>'<span><i style="background:'+tone[k]+'"></i>'+kinds[k]+' '+num(v)+'</span>').join('');
 const crumb=navTrail.map((p,i)=>btn('level',esc(p?nameOf(p):'全部位置'),i,'')+' / ').join('')+esc(o.path?nameOf(o.path):'全部位置');
 const folderCount=nodes.reduce((n,v)=>n+v.folders+Number(!!v.path&&!!o.path),0);
 return '<div class="overview"><div class="overviewHead"><div class="bread">'+crumb+'</div><span class="sp"></span>'+btn('focusMode',focused?'显示全部内容':'只看成果', '',focused?'primary':'outline')+btn('view',icon('processed')+' 离线自动整理','auto','outline')+'</div>'+
  '<div class="totals"><strong>'+num(total)+' 个文件</strong>　'+(focused?'隐藏依赖与缓存，每组重复内容仅显示一份　·　':num(folderCount)+' 个目录　·　')+size(bytes)+'</div>'+
  meter(split,total)+'<div class="legend">'+legend(split)+'</div></div>'+
  '<div class="sectionLine"><h3>目录分布 · '+nodes.length+' 项</h3><small>含全部下级文件，按文件数排列</small></div>'+
  '<div class="dirList">'+nodes.map(n=>{
   const topics=sorted(n.topics),signals=sorted(n.signals).slice(0,3).map(([k])=>k);
   const purpose=topics.length?(topics[0][1]>=n.files*.5?topics[0][0]+'为主':'多种资料'):'空目录';
   const main=[purpose,...signals].join(' · ');
   return '<button class="dirEntry" data-cmd="'+(n.path?'dir':'direct')+'" data-arg="'+esc(n.path||o.path)+'"><div class="dirText"><b>'+icon(n.path?'folder':'document')+esc(n.path?(navTrail.length||roots.length===1?nameOf(n.path):n.path):'当前目录直属文件')+'</b><small>'+esc(main||'空目录')+'</small></div>'+
    '<div class="barBlock">'+meter(n.kinds,n.files)+'<div class="legend">'+legend(n.kinds)+'</div></div>'+
    '<div><strong>'+num(n.files)+' 个文件</strong><small>'+(focused?'已筛选':num(n.folders)+' 个子目录')+'</small></div><div><strong>'+size(n.bytes)+'</strong><small>'+num(n.duplicate)+' 份涉及重复</small></div><span>›</span></button>'
  }).join('')+'</div>'+(nodes.length?'':blank('folder','此目录为空','可通过上方路径返回。'))
}
function autoPanel(){
 const c=dataPage.counts,p=dataPage.policy;
 const entries=Object.entries(c.buckets).sort((a,b)=>b[1]-a[1]);
 const captions={'业务资料':'采购、财务、合同与物料','工程与源码':'源码、电路、机械与固件','文档与报告':'文档、表格与演示','图片与影音':'图片、设计素材与媒体','压缩与归档':'压缩包和归档文件','依赖与缓存':'依赖目录、构建产物与临时文件','其他文件':'按原始格式保留','AI 线索':'文件名或元数据线索','等待校验':'下次扫描自动重试'};
 return '<div class="overview"><div class="overviewHead"><h2>已自动归类 '+num(c.auto)+' 个文件</h2><span class="state">'+(status.paused?'定时扫描已暂停':'仅在本机运行')+'</span></div>'+
  '<p>按内容、格式和目录归组。原件保留原位，重复内容合并展示。'+(c.timestamp?'最近归类 '+date(c.timestamp):'')+'</p>'+
  '<div class="autoGrid">'+entries.map(([k,v])=>'<button data-cmd="bucket" data-arg="'+esc(k)+'" style="--t:'+categoryColors[k]+'"><strong>'+esc(k)+'</strong><b>'+num(v)+'</b><small>'+esc(captions[k]||'')+'</small></button>').join('')+'</div>'+
  '<div class="sectionLine"><b>重复内容 · '+num(c.duplicate)+' 组</b>'+btn('view','查看重复组 ›','duplicate')+'</div><small>共 '+num(c.copies)+' 份，额外副本逻辑大小 '+size(c.redundant)+'。自动整理不会移动或删除文件。</small></div>'+
  '<div class="overview"><div class="overviewHead"><h3>自动导出</h3>'+btn('policy','设置本地规则')+'</div><p>'+esc(p.method?acts[p.method]+' · '+p.target+'　'+dataPage.run:'未启用。可指定监测范围外的本地目录，自动归类复制、备份或压缩。')+'</p></div>'
}
async function refresh(){
 const n=++serial,current=view;
 if(status.catalog===undefined){
  if(status.version!==undefined)el('content').innerHTML=blank('refresh','需要重新启动服务','当前为旧版服务。退出应用并启动新版即可使用离线自动整理。');
  return false
 }
 const period=+el('period').value;
 const since=period===1?new Date().setHours(0,0,0,0)/1000:period?Date.now()/1000-period*86400:0;
 const data=await api('page',{view,root,page,bucket,parent,sha,path,focused,kind:el('kind').value,since,order:el('order').value,q:query});
 if(n!==serial)return;
 const extra=current==='timeline'?await api('events',{offset:page*200}):current==='trash'?await api('trashlist'):null;
 if(n!==serial)return;
 dataPage=data;roots=data.roots;stars=data.stars;
 sliced=data.rows;page=data.page??page;
 for(const x of sliced)inventory.set(x.id,x);
 if(view==='timeline')events=extra;if(view==='trash')trash=extra;
 draw();return true
}
function setView(v,id=0,tag=''){
 clearTimeout(pending);
 if(v==='projects')projectHub.reset();
 if(v==='map')atlasMap.reset(tag);
 window.scrollTo(0,0);
 if(v==='overview'){path='';navTrail=[];focused=false}
 bucket=parent=sha=scope='';
 view=v;root=id;page=0;selected.clear();query='';el('q').value='';el('kind').value='';el('period').value='0';
 if(v==='bucket'){view='all';bucket=tag;scope=tag}
 if(v==='direct'){view='all';parent=tag;scope=nameOf(tag)+' · 直属文件'}
 if(v==='group'){view='all';sha=tag;scope='内容相同的文件'}
 refresh().catch(fail)
}
function badge(x){return '<i class="file '+x.kind+'">'+icon(x.kind)+'</i>'}
const blank=(key,title,copy,action='')=>'<div class="blank"><div class="illustration">'+icon(key)+'</div><h2>'+title+'</h2><p>'+copy+'</p>'+action+'</div>';
function draw(){
 const counts=k=>dataPage.counts[k]||0;
 el('nav').innerHTML=Object.entries(views).map(([k,v])=>btn('view',icon(k)+v+(['new','duplicate'].includes(k)?'<b>'+counts(k)+'</b>':''),k,view===k&&!root?'on':'')).join('');
 el('roots').innerHTML=roots.map(r=>btn('root',icon('folder')+'<span title="'+esc(r.path)+'">'+esc(nameOf(r.path))+'</span>',r.id,root===r.id?'on':'')).join('')||'<small>尚未添加</small>';
 const r=roots.find(x=>x.id===root);
 el('title').textContent=r?nameOf(r.path):scope||views[view];
 const special=['timeline','trash','overview','auto','projects'].includes(view);
 el('tools').hidden=special;el('counts').hidden=special;el('manage').hidden=!roots.length;
 el('counts').innerHTML=[['all','已收录'],['auto','自动归类'],['ai','AI 线索'],['duplicate','重复组']].map(([k,v])=>btn('view','<i>'+icon(k)+'</i><div>'+v+'<strong>'+counts(k).toLocaleString()+'</strong></div>',k,'card '+k)).join('');
 const c=el('content');el('pagination').innerHTML='';
 el('q').disabled=['timeline','trash'].includes(view);
 el('q').placeholder=view==='map'?'搜索标签或工程名…':'搜索文件名、标签或正文…';
 el('atlasMap').hidden=view!=='map';c.hidden=view==='map';c.classList.toggle('isHub',view==='projects');
 if(view==='projects'){
  el('q').placeholder='搜索项目、型号、功能或配套工具…';
  projectHub.show(dataPage.rev).catch(fail);return
 }
 if(view==='map'){
  el('tools').hidden=el('counts').hidden=true;
  atlasMap.show(dataPage.rev,dataPage.counts.files).catch(fail);
  return;
 }
 if(view==='overview'||view==='auto'){
  c.innerHTML=!roots.length?blank('folder','从一个目录开始','选择本地目录后自动整理。',btn('add','添加目录','','primary')):view==='overview'?overview():autoPanel();return
 }
 if(special){
 if(view==='timeline')el('pagination').innerHTML=(page?btn('newer','较新记录'):'')+'第 '+(page+1)+' 页'+(events.length===200?btn('older','更早记录'):'');
 let a=view==='timeline'?events:trash;
 c.innerHTML=a.length?'<div class="history">'+a.map((e,i)=>'<div><time>'+date(e.time)+'</time><span class="tag">'+esc(labels[e.action]||e.action||'已回收')+'</span><div class="cut" title="'+esc(e.path)+'">'+esc(nameOf(e.path))+'<small>'+esc(e.path)+'</small></div>'+(view==='trash'?btn('restore','恢复',i):e.file_id?btn('detail','查看',e.file_id):'')+'</div>').join('')+'</div>':blank(view,'暂无记录',view==='trash'?'已回收的文件可在这里还原。':'添加目录后，新发现和变更会显示在这里。');return
 }
 const pages=Math.ceil(dataPage.total/60);
 if(!roots.length)c.innerHTML=blank('folder','从一个目录开始','选择文件夹或本地磁盘，自动记录内容和变化。原文件保持原位。',btn('add',icon('plus')+'选择监测目录','','primary'));
 else if(view==='new'&&!sliced.length&&!query)c.innerHTML=blank('processed','当前没有等待校验的文件','新文件会在下次扫描时自动归类。',btn('view','查看自动整理','auto'));
 else if(!sliced.length)c.innerHTML=blank('search',status.busy?'正在建立索引…':'没有匹配的文件','可以切换分类、调整筛选，或等待下一次扫描。',btn('view','查看全部','all'));
 else {
 const cmp=dataPage.comparison;
 const panel=cmp?'<section class="dirCompare"><h3>所属目录对比</h3><p>'+esc(cmp.note)+'</p>'+cmp.dirs.map((d,i)=>'<button data-cmd="owner" data-arg="'+esc(d.path)+'"><b>'+esc(d.kind)+' · '+esc(nameOf(d.path))+'</b>　'+num(d.total)+' 个文件　'+(i?'与首目录相同 '+num(d.same)+' 项，独有或变化 '+num(d.different)+' 项':'对比基准')+'<small>'+esc(d.path)+'</small></button>').join('')+'<small>按索引中的相对路径和 SHA-256 比对，点击可查看目录。</small></section>':'';
 c.innerHTML=panel+'<table><thead><tr><th><input type="checkbox" id="checkAll" aria-label="全选当前页"></th><th>文件名称</th><th>标签</th><th>大小</th><th>首次发现</th><th>状态</th><th></th></tr></thead><tbody>'+sliced.map(x=>'<tr data-id="'+x.id+'"><td><input aria-label="选择 '+esc(x.name)+'" type="checkbox" data-check="'+x.id+'" '+(selected.has(x.id)?'checked':'')+'></td><td><button class="filename" data-cmd="'+(view==='duplicate'?'group':'detail')+'" data-arg="'+(view==='duplicate'?x.sha256:x.id)+'">'+badge(x)+'<div class="cut" title="'+esc(x.path)+'">'+(view==='duplicate'?'['+num(x.n)+' 份] ':'')+esc(x.name)+'<small>'+esc(x.path)+'</small></div></button></td><td><div class="tags">'+(x.bucket?btn('bucket',esc(x.bucket),x.bucket,'tag filed'):'')+tags(x)+'</div></td><td>'+(x.kind==='folder'?'—':size(x.size))+'</td><td>'+date(x.first_seen).slice(5)+'</td><td><span class="state '+x.status+'">'+(!x.sha256&&x.kind!=='folder'&&x.status==='new'?'待校验':x.status==='new'?(x.kind==='folder'?'已收录':'已归类'):x.status==='missing'?'已移出':'已处理')+'</span></td><td>'+btn('star',icon('star'),x.id,stars.includes(x.id)?'fav active':'fav')+'</td></tr>').join('')+'</tbody></table>';
 el('pagination').innerHTML='<span>共 '+num(dataPage.total)+' 项</span>'+(pages>1?btn('prev','‹')+(page+1)+' / '+pages+btn('next','›'):'')
 }
 selection()
}
function selection(){
 el('batch').disabled=!selected.size;el('batch').innerHTML=icon('box')+(selected.size?'处理已选 ('+selected.size+')':'处理文件');
 if(el('checkAll'))el('checkAll').checked=sliced.every(x=>selected.has(x.id))
}

let expected={};
const field='<div class="line"><input id="path" placeholder="输入本地绝对路径">'+btn('pick','浏览…')+'</div>';
async function detail(id){
 const x=await api('detail',{id});
 inventory.set(x.id,x);
 const copies=x.copies||[];
 dialog('文件详情','<div class="intro">'+badge(x)+'<strong>'+esc(x.name)+'</strong>'+btn('star',icon('star'),x.id,stars.includes(x.id)?'fav active':'fav')+'</div><p class="path">'+esc(x.path)+'</p><div>'+esc(x.bucket||'')+'　'+tags(x)+'</div><p>'+size(x.size)+'　·　发现于 '+date(x.first_seen)+'<br>最近修改 '+date(x.mtime)+'</p>'+
 (x.ai?'<p class="notice">'+esc(x.ai)+'。仅为线索，不能证明文件由 AI 生成。</p>':'')+
 (x.image?'<img alt="本地预览" src="'+x.image+'">':'')+
 (!x.sha256&&x.kind!=='folder'&&x.status!=='missing'?'<p>已收录文件名，正文和校验值等待扫描。</p>':'')+
 (x.text?'<pre>'+esc(x.text)+'</pre>':'<p>'+esc(x.summary)+'</p>')+
 (copies.length?'<h3>内容相同的文件</h3>'+copies.map(y=>'<p class="path">'+esc(y.path)+'</p>').join('')+btn('group','对比所属目录',x.sha256)+(x.group_size>51?'':btn('duplicates','保留当前文件，预览去重',x.id)):'')+
 '<div class="end">'+btn('copy','复制路径',x.id)+(x.status==='missing'?'':(x.kind==='folder'?'':btn('open','用默认应用打开',x.id))+btn('process','处理',x.id,'primary'))+'</div>');
}
function processBox(ids,method=''){
 dialogIds=ids;
 const items=ids.map(i=>inventory.get(i)).filter(Boolean);
 if(!items.length||items.length!==ids.length)throw Error('请重新选择文件');
 expected=Object.fromEntries(items.map(x=>[x.id,x.sha256]));
 const options=items.some(x=>x.kind==='folder')?['mark']:Object.keys(acts).filter(k=>k!=='dedupe'||(items.length>1&&items.every(x=>x.sha256&&x.sha256===items[0].sha256)));
 const action=options.includes(method)?method:options[0];
 const info={organize:'按类型和月份复制到新目录，保留原件。',backup:'复制到独立备份目录并验证内容，保留原件。',zip:'创建 ZIP 压缩包，保留原件。',trash:'所选文件将从原目录移入本机回收区，可在应用内恢复。',dedupe:'保留第一项，核对内容后将其余副本移入可恢复的回收区。',mark:'仅更新状态，文件内容和位置不变。文件夹仅支持标记。'};
 dialog('处理 '+items.length+' 项','<div class="options">'+options.map(k=>btn('method',acts[k],k,k===action?'primary':'outline')).join('')+'</div><p class="notice">'+info[action]+'</p><div class="paths">'+items.map((x,i)=>'<p>'+(action==='dedupe'?(i?'回收 · ':'保留 · '):'')+esc(x.path)+'</p>').join('')+'</div>'+(['organize','backup','zip'].includes(action)?'<h3>目标目录</h3>'+field:'')+'<div class="end">'+btn('close','取消')+btn('apply','确认'+acts[action],action,['trash','dedupe'].includes(action)?'danger':'primary')+'</div>')
}
async function execute(cmd,arg){
 const id=Number(arg);
 if(cmd.startsWith('hub-')){await projectHub.act(cmd.slice(4),arg);return}
 if(cmd==='owner'){view='overview';path=arg;focused=false;navTrail=[''];sha=scope=query='';el('q').value='';selected.clear();await refresh();return}
 if(cmd==='focusMode'){focused=!focused;await refresh()}
 if(cmd==='dir'||cmd==='level'){
  window.scrollTo(0,0);
  if(cmd==='dir'){navTrail.push(dataPage.overview.path);path=arg}
  else {path=navTrail[id];navTrail=navTrail.slice(0,id)}
  await refresh()
 }
 if(['direct','bucket','group'].includes(cmd)){closeModal();setView(cmd,0,arg)}
 if(cmd==='policy'){
  const p=dataPage.policy;
  dialog('自动导出到本地','<p>对现有和新增文件按内容去重后导出，每种模式和目标下相同内容只保存一次。自动校验，原件留在原处。目标盘至少预留 2 GB。</p><select id="policyMode"><option value="">仅在应用内归类</option><option value="organize">按类型和月份归类复制</option><option value="backup">备份唯一内容</option><option value="zip">分批 ZIP 压缩</option></select><p>选择监测范围外的本地目录</p>'+field+'<div class="end">'+btn('savePolicy','保存并应用','','primary')+'</div>');
  el('policyMode').value=p.method||'';el('path').value=p.target||''
 }
 if(cmd==='savePolicy'){await api('policy',{method:el('policyMode').value,target:el('path').value.trim()});closeModal();await refresh()}
 if(cmd==='tag'){closeModal();setView('map',0,arg)}
 if(cmd==='older'||cmd==='newer'){page+=cmd==='older'?1:-1;await refresh()}
 if(cmd==='view')setView(arg);
 if(cmd==='root')setView('all',id);
 if(cmd==='close')closeModal();
 if(cmd==='detail')await detail(id);
 if(cmd==='star'){await api('favorite',{id});await refresh();if(el('modal').open)await detail(id)}
 if(cmd==='open')await api('open',{id});
 if(cmd==='copy'){await navigator.clipboard.writeText((await api('detail',{id})).path);toast('路径已复制');closeModal()}
 if(cmd==='prev'||cmd==='next'){page+=cmd==='next'?1:-1;await refresh()}
 if(cmd==='scan'){await api('scan');toast('开始扫描')}
 if(cmd==='stop_scan'){await api('stop_scan');toast('正在保存，已完成的内容下次会跳过')}
 if(cmd==='pause')await api('pause');
 if(cmd==='exit'){if(status.busy)throw Error('请先停止扫描或等待当前操作完成');await api('exit');clearInterval(tick);document.body.innerHTML='<main><h1>文件图谱已退出，可关闭此页。</h1></main>';return}
 if(cmd==='add')dialog('添加监测目录','<p>仅在本机建立索引。首次扫描会读取文件内容和校验值。请选择本地文件夹，避免网络盘和云同步占位文件。</p>'+field+'<div class="end">'+btn('close','取消')+btn('confirmAdd','添加并扫描','','primary')+'</div>');
 if(cmd==='pick'){const p=await api('pick');if(p&&el('path'))el('path').value=p}
 if(cmd==='confirmAdd'){await api('add',{path:el('path').value.trim()});closeModal();setView('all')}
 if(cmd==='manage')dialog('管理监测目录','<p>停止监测不会删除文件。索引保留在本机，重新添加可继续使用。</p>'+roots.map(r=>'<div class="line"><p class="path">'+esc(r.path)+'</p>'+btn('remove','停止监测',r.id)+'</div>').join('')+'<div class="end">'+btn('add','添加目录','','primary')+'</div>');
 if(cmd==='remove'){await api('remove',{id});closeModal();setView('all')}
 if(cmd==='process')processBox(id?[id]:[...selected]);
 if(cmd==='duplicates'){
  const a=inventory.get(id),others=await api('items',{ids:a.copies.map(x=>x.id)});
  for(const item of others)inventory.set(item.id,item);
  if(others.length!==a.copies.length||others.some(x=>x.sha256!==a.sha256))throw Error('重复组已变化，请重新打开');
  if(others.some(x=>x.protected))throw Error('涉及项目依赖，请先对比所属目录');
  processBox([id,...others.map(x=>x.id)],'dedupe')
 }
 if(cmd==='method')processBox(dialogIds,arg);
 if(cmd==='apply'){await api('process',{ids:dialogIds,expected,method:arg,destination:el('path')?.value.trim()||'',confirm:true});selected.clear();closeModal();draw()}
 if(cmd==='restore'){await api('restore',{receipt:trash[id].receipt});toast('正在恢复')}
 await poll()
}
document.addEventListener('click',e=>{
 const b=e.target.closest('[data-cmd]');if(b){if(b.disabled)return;b.disabled=true;execute(b.dataset.cmd,b.dataset.arg).catch(fail).finally(()=>b.disabled=false);return}
 const tr=e.target.closest('tr[data-id]');if(tr&&!e.target.closest('input,button,td:first-child'))detail(+tr.dataset.id).catch(fail)
});
document.addEventListener('change',e=>{
 const x=e.target;
 if(x.id==='checkAll'||x.dataset.check){for(let i of (x.id==='checkAll'?sliced.map(z=>z.id):[+x.dataset.check]))x.checked?selected.add(i):selected.delete(i);draw()}
 else if(x.tagName==='SELECT'&&!el('modal').open){page=0;selected.clear();refresh().catch(fail)}
});
let pending;
el('q').oninput=e=>{clearTimeout(pending);if(view==='projects'){projectHub.search(e.target.value);return}if(view==='map'){atlasMap.search(e.target.value);return}if(['overview','auto'].includes(view)){view='all';root=0;scope=''}query=e.target.value.trim();page=0;selected.clear();pending=setTimeout(()=>refresh().catch(fail),240)};
document.onkeydown=e=>{if((e.ctrlKey||e.metaKey)&&e.key==='k'){e.preventDefault();el('q').focus()}};
function duration(sec){
 sec=Math.max(0,Math.round(sec));
 return (sec>=3600?Math.floor(sec/3600)+' 小时 ':'')+(sec>=60?Math.floor(sec%3600/60)+' 分 ':'')+sec%60+' 秒'
}
function showProgress(){
 const p=status.progress;
 const active=status.scanning;
 const box=el('progress');
 box.hidden=!p?.phase||(!active&&p.phase!=='已停止');
 if(box.hidden)return;
 const count=n=>n.toLocaleString();
 const pct=p.total?Math.floor(100*p.done/p.total):null;
 el('phase').textContent=status.stopping?'停止中，正在保存…':p.phase+(pct!==null?' · '+pct+'%':'');
 const speed=p.total?p.done/p.seconds:p.files/p.elapsed;
 let rate='已用 '+duration(p.elapsed);
 if(active&&Number.isFinite(speed)&&speed>0)rate+='　'+(speed<1?speed.toFixed(2):Math.round(speed))+' 文件/秒（平均）';
 el('rate').textContent=rate;
 el('stopScan').hidden=!active;
 el('stopScan').disabled=status.stopping;
 const meter=el('meter');
 if(p.total){meter.max=p.total;meter.value=p.done}else meter.removeAttribute('value');
 meter.hidden=!active;
 const fields=['已发现 '+count(p.files)+' 个文件',count(p.folders)+' 个目录'];
 if(p.total)fields.push('本轮内容检查 '+count(p.done)+' / '+count(p.total),'剩余 '+count(p.total-p.done));
 else fields.push('本轮已写入 '+count(p.saved)+' 项');
 if(p.reused)fields.push('复用图片 '+count(p.reused)+' 次');
 if(p.errors)fields.push('异常 '+count(p.errors)+' 项');
 if(!active)fields.push('点击“立即扫描”接着处理，自动监测已暂停');
 el('numbers').textContent=fields.join('　·　');
 const slow=active&&p.idle>=10;
 el('where').classList.toggle('slow',slow);
 el('where').textContent=(slow?'已 '+duration(p.idle)+' 没有新进展 · ':'')+
  (active?'当前位置　':'停止位置　')+p.path+(p.size>1048576?'　'+size(p.read)+' / '+size(p.size):'');
}
let polling=false;
async function poll(){
 if(polling)return;
 polling=true;
 try{
  status=await api('status');
  const p=status.progress;
  el('stat').textContent=status.busy||((status.paused?'自动扫描已暂停':'每 45 秒监测')+(status.last?'　·　上次扫描 '+clock(status.last):'')+
   (p?.phase==='扫描完成'?'　·　'+p.files.toLocaleString()+' 个文件，耗时 '+duration(p.elapsed):''));
  el('pause').innerHTML=icon(status.paused?'play':'pause')+(status.paused?'恢复监测':'暂停监测');
  el('message').textContent=[status.progress===undefined?'当前为旧版服务。请等本轮扫描完成后退出应用，再启动新版查看实时进度。':'',status.result,status.error].filter(Boolean).join('  ');
  el('scan').classList.toggle('spin',!!status.busy);
  el('scan').disabled=!!status.busy;
  showProgress();
  if(version!==status.version&&!refreshing){
   if(status.catalog!==undefined&&dataPage.rev===status.catalog&&['map','overview','projects'].includes(view)&&roots.length){version=status.version;return}
   const requested=status.version;
   refreshing=true;
   refresh().then(ok=>{if(ok)version=requested}).catch(fail).finally(()=>refreshing=false)
  }
 }finally{polling=false}
}
const tick=setInterval(()=>poll().catch(()=>el('stat').textContent='本机服务未连接'),1000);
poll().catch(fail)
