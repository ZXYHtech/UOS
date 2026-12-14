"""Offline project discovery from the current catalog. No source is imported or executed."""
from collections import defaultdict
import hashlib
import os
from pathlib import Path
import plistlib
import re
import subprocess
import sys
import threading

from atlas_actions import _source

IGNORE = re.compile(r"(?:^|/)(?:\.git|\.venv[^/]*|venv|node_modules|\.cache|\.toolchains|\.pyinstaller-home|__pycache__|pycache|site-packages|\.gradle|\.next|vendor|third_party|third-party|_internal|\.stfolder|\.pytest_cache|\.build|\.tox|\.stversions|\.cargo|\.idea|\.vscode|\.settings|build|tmp|temp|\.history|[^/]+\.framework)(?:/|$)", re.I)
ARCHIVED = re.compile(r"(^|/)(?:[^/]*备份[^/]*|backup[s]?|old|archive|legacy-frozen|stage-before-sync)(?:/|$)", re.I)
MODEL = re.compile(r"(?<![A-Za-z0-9])([A-Za-z]{2,8}[-]?\d{2,6}[A-Za-z]?)(?![A-Za-z0-9])")
MCU = re.compile(r"STM32[A-Z0-9]{3,15}|ESP32(?:-[A-Z0-9]+)?|CH32[A-Z0-9]+|ATMEGA\d+\w*",re.I)
FW = {".ioc",".uvproj",".uvprojx",".ino",".ewp"}
DESIGN = {".prjpcb",".kicad_pro",".pcbdoc",".schdoc",".kicad_pcb",".sldasm",".sldprt",".f3d"}
DEPS = {"requirements.txt","cargo.lock","cargo.toml","package.json","package-lock.json","go.mod",
        "cmakelists.txt","makefile","pyproject.toml","pom.xml","dependencies.json","platformio.ini",
        "yarn.lock","pnpm-lock.yaml",".cproject","build.gradle","build.gradle.kts","dockerfile"}
MARK = DEPS | {"app.json","app.py","manage.py","main.py","main.go","index.html",".project","tauri.conf.json","setup.py","package.swift"}
SOURCES={".c",".h",".ino",".swift",".py",".rs",".js",".ts",".html",".cpp",".hpp",".go",".cs",".java",".vue",".kt",".jsx",".tsx",".m",".dart",".sh"}
PACKAGES={".bin",".elf",".hex",".uf2",".dmg",".apk",".ipa",".msi",".exe",".appimage",".app",".aab",".deb",".whl"}
PAPERS={".md",".docx",".doc",".pdf",".pptx",".ppt",".xlsx",".csv",".rtf",".odt",".pages",".txt"}
CONTAINERS={"src","src-tauri","android","ios","ios-app","tests","test","docs","doc","core","include","lib","dist","release","debug","main","drivers","middlewares","examples","resources","public","assets","web","scripts","tools","bootloader","usb_device","output","bin","app","build","firmware","server","backend","frontend"}
def plain(s):
    return re.sub(r"[*#\x60<>]","",re.sub(r"\[([^\]]+)\]\([^)]*\)",r"\1",s)).strip()


def synopsis(text):
    features, versions, intro, warn = [], [], "", ""
    active=False
    for line in text.splitlines()[:95]:
        clean=plain(line)
        if not clean:
            continue
        if re.match(r"^#{1,5} ",line):
            active=bool(re.search("功能|特性|能力|features|capabilities",clean,re.I))
            continue
        if active and re.match(r"^[-*+] |^\d+[.)、] ",line):
            features.append(re.sub(r"^[-+] |^\d+[.)、] ","",clean)[:165])
        if not intro and len(clean)>=12 and not line.startswith((">","|","-","!","[","    ","\x60")) and "http" not in clean:
            intro=clean[:170]
        if re.search("不兼容|仅适用|incompatible",clean,re.I) and not warn:
            warn=clean[:180]
        if re.search("版本|副本|version|当前|固件",clean,re.I):
            versions+=re.findall(r"(?i)\b(?:sw|v)\d+\.\d+(?:\.\d+)?",clean)
    if intro:
        lines=[plain(line) for line in text.splitlines()]
        for n,line in enumerate(lines[:-1]):
            if line==intro and line[-1:] not in "。.!！" and lines[n+1] and not lines[n+1].startswith(("-","|")):
                intro=(intro+lines[n+1])[:180]
                if n+2<len(lines) and lines[n+2] and intro[-1:] not in "。.!！" and not lines[n+2].startswith(("-","|")):
                    intro=(intro+lines[n+2])[:180]
                break
    return dict(intro=intro,features=list(dict.fromkeys(features))[:8],
                versions=list(dict.fromkeys(versions))[:4],warning=warn)


def role(name, text=""):
    if re.search("updater|flasher|programmer|升级工具|烧录|固件升级",name,re.I):
        return "升级与烧录"
    if re.search("上位机|桌面工具|桌面上位机|desktop|host.tool|控制软件",name+" "+text[:500],re.I):
        return "上位机"
    if re.search("发布工具|发布脚本|release.tool",name,re.I):
        return "发布工具"
    return "配套工具"


def section(row, rel):
    i,path,name,kind,mtime,ai=row
    n=name.casefold()
    ext=os.path.splitext(n)[1]
    r=rel.casefold().replace(os.sep,"/")
    if n in {"agents.md","claude.md","gemini.md","copilot-instructions.md"} or re.search(r"ai工作|ai协作|ai交接|\.codex/|\.claude/",r):
        return "AI 协作"
    if ai and ext in SOURCES:
        return "AI 源码线索"
    if ext in PACKAGES or ext==".zip" and re.search("release|dist|发布",r):
        return "构建产物"
    if ext in FW|DESIGN or n in {".project","app.json"} or ext in {".sln",".xcodeproj"}:
        return "工程配置"
    if ext in {".md",".pdf",".docx",".txt"} and re.search("验证|验收|测试报告|test.report",n):
        return "验证资料"
    if n in DEPS or ext in {".ld",".a",".lib"} or re.search(r"(^|/)(drivers|middlewares|sdk|cmsis|hal_driver|libs|usb_device)(/|$)",r):
        return "编译依赖"
    if re.search(r"(^|/)(tests?|__tests__|spec)/|(^|/)test_|[._]test[.]",r):
        return "测试代码"
    if ext in PAPERS:
        return "项目资料"
    if ext in SOURCES:
        return "项目源码"
    if ext in {".step",".stp",".dwg",".dxf",".stl",".svg",".psd"} or kind in ("image","audio","video"):
        return "设计素材"
    return "其他文件"


def discover(db):
    roots = [r[0] for r in db.execute("SELECT path FROM roots WHERE active=1")]
    dirs=defaultdict(list)
    markers=set()
    docs={}
    for i,path,parent,name,kind,mtime,ai in db.execute(
            """SELECT id,path,parent,name,kind,mtime,ai FROM catalog
               WHERE (kind!='folder' OR name LIKE '%.app' OR name LIKE '%.xcodeproj' OR name='.git')
               AND (bucket!='依赖与缓存' OR name LIKE '%.app')"""):
        portable=path.replace(os.sep,"/")
        if name==".git" and not IGNORE.search(parent.replace(os.sep,"/")):
            markers.add(parent)
        if IGNORE.search(portable) or ARCHIVED.search(portable) or ".app/" in portable.lower():
            continue
        dirs[parent].append((i,path,name,kind,mtime,ai))
        if re.fullmatch(r"readme(?:[._-](?:zh|zh-cn|cn|en))?\.md|.*项目总览\.md", name,re.I):
            docs[path]=db.execute("SELECT substr(text,1,8000) FROM files WHERE id=?",(i,)).fetchone()[0]

    detected={}
    for folder,rows in dirs.items():
        names={r[2].casefold() for r in rows}
        ext={os.path.splitext(n)[1] for n in names}
        if ext & FW or "platformio.ini" in names:
            typ="单片机固件"
        elif ext & DESIGN:
            typ="硬件与结构设计"
        elif names & MARK or ext & {".sln",".xcodeproj",".csproj"} or folder in markers or (
                'readme.md' in names and ext & SOURCES):
            if names & {"tauri.conf.json","package.swift"} or ext & {".csproj",".xcodeproj"}:
                typ="桌面与移动应用"
            elif names & {"index.html","package.json","manage.py"}:
                typ="网站与服务"
            else:
                typ="软件与工具"
        elif ext & {".docx",".pptx",".md",".pdf"} and (len(rows)>=2 or folder in roots) and not ext & SOURCES:
            typ="资料与研究"
        elif len(rows)>=3 and ext & {".png",".jpg",".psd",".mp4",".svg",".step",".stl"}:
            typ="设计与媒体"
        elif ext & SOURCES and len(rows)>=2:
            typ="软件与工具"
        else:
            continue
        if folder in roots and not (names & MARK or ext & (FW|DESIGN) or folder in markers or 'readme.md' in names and ext & SOURCES):
            continue
        if "app.json" in names or "cmakelists.txt" in names:
            typ="桌面与移动应用" if typ not in ("单片机固件","硬件与结构设计") else typ
        detected[folder]=typ

    # Retain genuine child apps but fold ordinary subdirectories into their enclosing project.
    owners={}
    for p in sorted(detected,key=len):
        name=os.path.basename(p).casefold()
        ancestor=next((str(a) for a in Path(p).parents if str(a) in owners),None)
        if ancestor:
            names={r[2].lower() for r in dirs[p]}
            relative=Path(p).relative_to(ancestor)
            if ("app.py" not in names and (name in CONTAINERS or name in {"ui","linux","mobile","android-offline-app","mobile-offline","static","deploy","build-mac"}
                    or len(relative.parts)>1 and detected[p]!="单片机固件")
                    or owners[ancestor]=="单片机固件"
                    or not (names & MARK or detected[p]=="单片机固件" or
                            "readme.md" in names and detected[p] not in ("资料与研究","设计与媒体"))):
                continue
        elif name in (CONTAINERS | {"ui","static","linux","mobile","deploy","offline","fastapi"}) and p not in roots:
            continue
        owners[p]=detected[p]

    # Group hardware copies by model and only attach sibling tools when the local docs support it.
    models={}
    for p,t in owners.items():
        if t=="单片机固件":
            candidates=[os.path.basename(p)]+[r[2] for r in dirs[p] if os.path.splitext(r[2])[1].lower() in FW]
            code=next((m.group(1).upper() for n in candidates if (m:=MODEL.search(n))),None)
            if code and not MCU.match(code) and not code.startswith(("STM32","ESP32","CH32")):
                models[p]=code
    refs=defaultdict(dict)
    for path,text in docs.items():
        if "项目总览" not in path:
            continue
        for p,code in models.items():
            parent=os.path.dirname(p)
            if Path(parent) not in Path(path).parents or code.lower() not in (text+path).lower():
                continue
            for line in text.splitlines():
                for sub in re.findall(r"\x60([^/\x60\\]+)/\x60",line):
                    target=os.path.join(parent,sub)
                    if target in dirs and target!=p and sub not in (".",".."):
                        refs[code][target]=(role(sub,line),path)
    for p,code in models.items():
        parent=os.path.dirname(p)
        for other in dirs:
            if os.path.dirname(other)!=parent or other in models:
                continue
            name=os.path.basename(other)
            readme=next((docs.get(r[1],"") for r in dirs[other] if r[2].lower()=="readme.md"),"")
            if code.lower() in name.lower() and re.search("资料|文档|docs",name,re.I):
                refs[code][other]=("配套资料",name)
            elif role(name,readme)!="配套工具" and (code.lower() in name.lower() or re.search(
                    r"(?<![A-Za-z0-9])"+re.escape(code)+r"(?![A-Za-z0-9])",readme[:600],re.I)):
                refs[code].setdefault(other,(role(name,readme),name+"/README.md"))

    attached={p for links in refs.values() for p in links}
    grouped=defaultdict(list)
    for p in owners:
        if p in attached:
            continue
        if any(Path(a) in Path(p).parents for a in attached):
            continue
        key=models.get(p,p)
        if re.search(r"\d+\.\d+\.\d+",os.path.basename(os.path.dirname(p))):
            peers=[x for x in owners if os.path.basename(x)==os.path.basename(p)
                   and os.path.dirname(os.path.dirname(x))==os.path.dirname(os.path.dirname(p))
                   and not re.search(r"\d+\.\d+\.\d+",os.path.basename(os.path.dirname(x)))]
            if len(peers)==1:
                key=peers[0]
        grouped[key].append(p)
    owners={p:t for p,t in owners.items() if not any(Path(a) in Path(p).parents for a in attached)}
    by_owner=defaultdict(list)
    for p,rows in dirs.items():
        base=next((str(a) for a in (Path(p),*Path(p).parents) if str(a) in owners or str(a) in attached),None)
        if base:
            by_owner[base].extend(rows)
    result={}
    for key,paths in grouped.items():
        paths.sort(key=lambda p:max((r[4] for r in by_owner[p]),default=0),reverse=True)
        main=key if key in paths else paths[0]
        title=models.get(main,os.path.basename(main) or main)
        files=defaultdict(list)
        versions,links,launch,changes=[],[],[],[]
        chip=""
        tasks=[]
        pending=[]
        about={}
        size=0
        for base in paths+list(refs.get(key,{})):
            aux=refs.get(key,{}).get(base)
            local=by_owner[base]
            if not local:
                continue
            if aux:
                links.append(dict(path=base,role=aux[0],source=aux[1],count=len(local)))
            content=next((docs[r[1]] for r in dirs[base] if r[1] in docs and r[2].lower().startswith("readme")),"")
            info=synopsis(content)
            if not aux:
                if not about or len(info["features"])>len(about["features"]):
                    about=info
                match=MCU.search(content)
                if match:
                    chip=match.group()
                versions.append(dict(path=base,versions=info["versions"],warning=info["warning"],
                                     files=len(local),time=max(r[4] for r in local)))
            for row in local:
                i,path,name,kind,mtime,ai=row
                rel=os.path.relpath(path,base)
                group=section(row,rel)
                if aux and group not in ("项目资料","验证资料","AI 协作","AI 源码线索"):
                    group=aux[0]
                item=dict(id=i,name=name,time=mtime,path=path,category=group,base=base)
                files[group].append(item)
                if not aux and (group=="验证资料" or re.fullmatch(
                        r"(?i)(?:readme|todo|roadmap|plan|tasks?|status|.*进度.*|.*验收.*)\.md",name)):
                    text=db.execute("SELECT substr(text,1,30000) FROM files WHERE id=?",(i,)).fetchone()[0]
                    for line in text.splitlines():
                        check=re.match(r"^\s*[-*]\s+\[([ xX])\]\s+(.+)",line)
                        if check:
                            tasks.append(dict(done=check[1]!=" ",label=plain(check[2])[:150],id=i,name=name))
                        elif re.search(r"尚未.{0,12}(测试|验证|验收|刷写|部署)|待.{0,6}(验收|实测)|未完成.{0,8}(验证|测试)|未通过验收",line):
                            pending.append(dict(label=plain(line.lstrip("- "))[:180],id=i,name=name))
                if group in ("项目源码","测试代码","项目资料","验证资料","构建产物","工程配置"):
                    changes.append(item)
                size+=1
                if (aux or base==main) and not re.search("自动量产|auto.?flash|uninstall|setup|installer|自动烧录|卸载|build.script|/debug/",path.replace(os.sep,"/"),re.I):
                    if (sys.platform=="darwin" and name.lower().endswith(".app") and kind=="folder" or
                        sys.platform=="win32" and name.lower().endswith(".exe") and re.search(r"dist|release|bin",path,re.I) or
                        sys.platform.startswith("linux") and name.lower().endswith(".appimage")):
                        launch.append(dict(item,role=aux[0] if aux else "本机应用"))
        if not size:
            continue
        for k,items in files.items():
            items.sort(key=lambda r:(not r["name"].lower().startswith("readme"),-r["time"]))
        typ=owners[main]
        checks=[("源码","项目源码"),("工程或依赖","编译依赖","工程配置"),("说明资料","项目资料"),
                ("测试代码","测试代码"),("构建产物","构建产物"),("验证记录","验证资料")]
        if typ in ("资料与研究","设计与媒体"):
            checks=[("资料","项目资料"),("设计素材","设计素材"),("验证记录","验证资料")]
        evidence=[dict(label=label,category=next((k for k in groups if k in files),"")) for label,*groups in checks]
        stage=("已发现构建产物" if "构建产物" in files else "已发现源码" if "项目源码" in files else "资料收集")
        if pending:
            stage="文档记录待验证事项"
        if not about.get("intro"):
            about["intro"]=" · ".join(f"{k} {len(v)}" for k,v in sorted(files.items(),key=lambda x:-len(x[1]))[:4])
        changes.sort(key=lambda r:-r["time"])
        uid=hashlib.sha256(key.encode()).hexdigest()[:20]
        card=dict(id=uid,title=title,type=typ,chip=chip,stage=stage,path=main,
                  total=size,updated=max((r["time"] for r in changes),default=versions[0]["time"]),
                  progress=dict(total=len(tasks),done=sum(t["done"] for t in tasks),
                                pending=(pending+[t for t in tasks if not t["done"]])[:5]),
                  intro=about["intro"],features=about.get("features",[]),evidence=evidence,versions=versions,
                  links=links,launch=launch,recent=changes[:6],counts={k:len(v) for k,v in files.items()})
        result[uid]=(card,files)
    return result


class Projects:
    def __init__(self,catalog):
        self.catalog=catalog
        self.rev=-1
        self.lock=threading.Lock()
        self.projects={}

    def read(self):
        with self.lock:
            if self.rev!=self.catalog.rev:
                with self.catalog.index._connect() as db:
                    rev,_=self.catalog.snapshot(db)
                    self.projects=discover(db)
                    self.rev=rev
            return self.projects

    def get(self,d):
        projects=self.read()
        if not d.get("project"):
            return sorted([dict(id=c["id"],title=c["title"],type=c["type"],chip=c["chip"],stage=c["stage"],
                         updated=c["updated"],total=c["total"],intro=c["intro"][:140],path=c["path"],
                         tools=[os.path.basename(x["path"]) for x in c["links"]],copies=len(c["versions"]))
                         for c,_ in projects.values()],key=lambda c:(c["type"]!="单片机固件",-c["updated"]))
        if d["project"] not in projects:
            raise ValueError("项目已变化，请刷新项目中心")
        card,files=projects[d["project"]]
        if not d.get("category"):
            return card
        rows=files.get(d["category"],[]) if d["category"]!="全部" else sorted(
            (x for group in files.values() for x in group),key=lambda x:-x["time"])
        if d.get("base"):
            rows=[r for r in rows if r["base"]==d["base"]]
        if d.get("query"):
            rows=[r for r in rows if d["query"].casefold() in r["path"].casefold()]
        offset=max(0,int(d.get("offset",0)))
        return dict(rows=rows[offset:offset+60],total=len(rows))

    def launch(self,lib,d):
        card=self.get(dict(project=d["project"]))
        item=next((r for r in card["launch"] if r["id"]==d["id"]),None)
        if not item or d.get("confirm") is not True or d.get("expected")!=item["path"]:
            raise ValueError("请先确认本地应用及其路径")
        p=lib.active(lib.index.get(item["id"]))
        if str(p)!=item["path"]:
            raise ValueError("应用已发生变化")
        exe=p
        if sys.platform=="darwin":
            info=p/"Contents"/"Info.plist"
            if info.resolve()!=info:
                raise ValueError("应用路径不可用")
            with info.open("rb") as f:
                name=plistlib.load(f)["CFBundleExecutable"]
            if not name or Path(name).name!=name or name in (".",".."):
                raise ValueError("无效的应用入口")
            exe=p/"Contents"/"MacOS"/name
        with lib.index._connect() as db:
            for target in ([info,exe] if sys.platform=="darwin" else [exe]):
                row=db.execute("SELECT id FROM catalog WHERE path=? AND sha!=''",(str(target),)).fetchone()
                if not row:
                    raise ValueError("应用未校验，请重新扫描")
                record=lib.index.get(row[0])
                if lib.active(record)!=target:
                    raise ValueError("应用已变化")
                _source(record)
        if sys.platform=="darwin":
            subprocess.Popen(["open",str(p)])
        else:
            subprocess.Popen([str(exe)],cwd=str(exe.parent))
        return True
