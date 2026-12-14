"""Local materialized views for automatic filing and fast, bounded browsing."""
from collections import Counter
from functools import lru_cache
import json
import os
import re
import shutil
import threading
import time
from pathlib import Path

import atlas_actions as actions

MARKER = re.compile(r"^(package\.json|pyproject\.toml|cargo\.toml|go\.mod|cmakelists\.txt|pom\.xml|platformio\.ini|\.project|.+\.(sln|xcodeproj|prjpcb|kicad_pro|uvprojx|ioc))$", re.I)
TYPES = dict(document="文档", image="图片", code="代码", archive="压缩包", audio="音频",
             video="视频", folder="目录", other="其他")
NOISE = {".git", ".venv", "venv", "node_modules", "vendor", "__pycache__", ".cache",
         ".pytest_cache", ".mypy_cache", ".next", "site-packages", "cmakefiles", ".gradle", "target"}
BUSINESS = {"采购", "仓储", "财务", "销售", "合同", "物料清单"}
ENGINEERING = {"电路设计", "嵌入式", "机械设计"}
ORDER = {"updated": "c.updated DESC,c.id DESC", "first_seen": "c.first_seen DESC,c.id DESC",
         "size": "c.size DESC,c.id DESC", "mtime": "c.mtime DESC,c.id DESC", "name": "c.name COLLATE NOCASE,c.id"}


def classify(name, kind, tags, ai, parts):
    if kind == "folder":
        return "目录"
    if name in (".DS_Store", "Thumbs.db") or name.lower().endswith((".tmp", ".pyc", ".o", ".obj", ".log")) or NOISE.intersection(parts):
        return "依赖与缓存"
    if ai:
        return "AI 线索"
    if kind == "archive":
        return "压缩与归档"
    if kind == "code" or ENGINEERING.intersection(tags):
        return "工程与源码"
    if kind in ("image", "audio", "video") or "设计素材" in tags:
        return "图片与影音"
    if BUSINESS.intersection(tags):
        return "业务资料"
    if kind == "document":
        return "文档与报告"
    return "其他文件"


def owner(path):
    p=Path(path)
    for a in reversed(p.parents):
        n=a.name.lower()
        if n.startswith(".venv") or n in ("venv","node_modules","site-packages","vendor","third_party","drivers","middlewares") or n.endswith((".app",".framework")):
            return str(a),"项目依赖"
    for a in p.parents:
        if re.search(r"备份|backup|^old$|^archive$",a.name,re.I):
            return str(a),"疑似备份"
    return str(p.parent),"普通目录"


def compare_dirs(db,sha):
    paths=[r[0] for r in db.execute("SELECT path FROM catalog WHERE sha=? AND sha!='' ORDER BY path LIMIT 61",(sha,))]
    if len(paths)>60:
        return dict(note="超过 60 份，按文件路径查看。批量去重仍会检查依赖目录。",dirs=[])
    groups={}
    for path in paths:
        base,kind=owner(path)
        groups[base]=kind
    result=[]
    reference=None
    for base,kind in groups.items():
        prefix=os.path.join(base,"")
        rows=db.execute("SELECT path,sha FROM catalog WHERE path>=? AND path<? AND kind!='folder'",
                        (prefix,prefix[:-1]+chr(ord(prefix[-1])+1)))
        files={p[len(prefix):]:h for p,h in rows}
        if reference is None:
            reference=files
        same=sum(bool(h) and reference.get(p)==h for p,h in files.items())
        result.append(dict(path=base,kind=kind,total=len(files),same=same,
                           different=len(files)-same,absent=len(reference)-same))
    if "项目依赖" in groups.values():
        note="涉及项目运行或编译依赖，建议保留。已禁用跨环境去重。"
    elif len(groups)<2:
        note="同一目录内的副本，无法据此判断整目录重复。"
    elif all(not d["different"] and not d["absent"] for d in result):
        note="已索引文件的相对路径与内容一致。仍需核对未索引项、链接与实际用途。"
    else:
        note="目录内容有差异，不能按整目录重复清理。"
    return dict(note=note,dirs=result)


class Catalog:
    def __init__(self, index):
        self.index = index
        self.lock = threading.Lock()
        self._cache = {}
        self.rev = 0
        self.ready = False
        with index._connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS catalog(
                    id INTEGER PRIMARY KEY, root_id INTEGER, path TEXT, parent TEXT,
                    name TEXT, kind TEXT, size INTEGER, mtime REAL, updated REAL, first_seen REAL,
                    sha TEXT, bucket TEXT, project TEXT, tags TEXT, manual INTEGER, ai INTEGER);
                CREATE INDEX IF NOT EXISTS cat_path ON catalog(path);
                CREATE INDEX IF NOT EXISTS cat_parent ON catalog(parent);
                CREATE INDEX IF NOT EXISTS cat_updated ON catalog(updated,id);
                CREATE INDEX IF NOT EXISTS cat_bucket ON catalog(bucket,updated,id);
                CREATE INDEX IF NOT EXISTS cat_hash ON catalog(sha) WHERE sha!='';
                CREATE INDEX IF NOT EXISTS cat_project ON catalog(project);
                CREATE TABLE IF NOT EXISTS cat_tags(tag TEXT,id INTEGER,PRIMARY KEY(tag,id)) WITHOUT ROWID;
                CREATE INDEX IF NOT EXISTS tag_file ON cat_tags(id);
                CREATE TABLE IF NOT EXISTS cat_groups(sha TEXT PRIMARY KEY, n INTEGER, bytes INTEGER, keeper INTEGER UNIQUE);
                CREATE TABLE IF NOT EXISTS cat_state(key TEXT PRIMARY KEY,value TEXT);
                CREATE TABLE IF NOT EXISTS cat_exports(destination TEXT,method TEXT,sha TEXT,output TEXT,
                    PRIMARY KEY(destination,method,sha));
            """)
            self.ready = bool(self.read(db, "roots"))
            self.rev = int(self.read(db, "rev", "0"))
            self._cache = {"revision":self.rev}

    @staticmethod
    def read(db, key, default=""):
        row = db.execute("SELECT value FROM cat_state WHERE key=?", (key,)).fetchone()
        return row[0] if row else default

    @staticmethod
    def write(db, key, value):
        db.execute("INSERT OR REPLACE INTO cat_state VALUES (?,?)", (key, str(value)))

    def sync(self):
        with self.lock, self.index._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            roots = {r[0]: r[1] for r in db.execute("SELECT id,path FROM roots WHERE active=1")}
            fingerprint = "2:"+json.dumps(roots, sort_keys=True)
            since = float(self.read(db, "cursor", "-1"))
            end = db.execute("SELECT coalesce(max(updated),0) FROM files").fetchone()[0]
            rebuild = self.read(db, "roots") != fingerprint
            if not rebuild and since == end:
                return
            if not rebuild:
                rebuild = any(MARKER.match(r[0]) for r in db.execute(
                    "SELECT name FROM files WHERE updated>?", (since,)))
            markers = {os.path.dirname(r[0]) for r in db.execute(
                "SELECT path,name FROM files WHERE status!='missing' AND root_id IN "
                "(SELECT id FROM roots WHERE active=1) AND (name LIKE '%.%' OR name='Makefile')") if MARKER.match(r[1])} if rebuild else set(json.loads(self.read(db,"markers","[]")))
            marker_key = json.dumps(sorted(markers))
            rebuild |= marker_key != self.read(db, "markers")
            if rebuild:
                db.execute("DELETE FROM cat_tags")
                db.execute("DELETE FROM catalog")
                since = -1
            else:
                for table in ("catalog", "cat_tags"):
                    db.execute("DELETE FROM "+table+" WHERE id IN (SELECT id FROM files WHERE updated>?)", (since,))

            @lru_cache(None)
            def context(parent, root):
                parts = tuple(x.casefold() for x in Path(parent).parts)
                p = parent
                while p and p != root and p not in markers and os.path.dirname(p) != p:
                    p = os.path.dirname(p)
                if p == root and root not in markers and parent != root:
                    p = os.path.join(root, os.path.relpath(parent, root).split(os.sep)[0])
                return parts, p

            rows = db.execute("""SELECT id,root_id,path,name,kind,size,mtime,updated,first_seen,sha256,
                                tags,status,ai FROM files WHERE updated>? AND status!='missing' AND
                                root_id IN (SELECT id FROM roots WHERE active=1)""", (since,))
            while True:
                batch = rows.fetchmany(1000)
                if not batch:
                    break
                files, labels = [], []
                for i, rid, path, name, kind, size, mtime, updated, first, sha, raw, status, ai in batch:
                    parent = os.path.dirname(path)
                    parts, project = context(parent, roots[rid])
                    tags = json.loads(raw)
                    bucket = classify(name, kind, tags, ai, parts) if sha or kind == "folder" else "等待校验"
                    files.append((i,rid,path,parent,name,kind,size,mtime,updated,first,sha,bucket,project,raw,
                                  int(status=="processed"),int(bool(ai))))
                    if kind != "folder":
                        labels.extend((t, i) for t in set(tags+[TYPES[kind]]+(["AI 线索"] if ai else [])))
                db.executemany("INSERT INTO catalog VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", files)
                db.executemany("INSERT INTO cat_tags VALUES (?,?)", labels)
            db.execute("DELETE FROM cat_groups")
            db.execute("""INSERT INTO cat_groups SELECT sha,count(*),max(size),coalesce(min(CASE WHEN bucket!='依赖与缓存' THEN id END),min(id))
                          FROM catalog WHERE sha!='' GROUP BY sha HAVING count(*)>1""")
            self.write(db, "cursor", end)
            self.write(db, "roots", fingerprint)
            self.write(db, "markers", marker_key)
            self.write(db, "time", time.time())
            self.write(db, "rev", self.rev+1)
            db.commit()
            self.rev += 1
            self._cache = {"revision":self.rev}
            self.ready = True

    def snapshot(self, db):
        db.execute("BEGIN")
        rev = int(self.read(db, "rev", "0"))
        cache = self._cache
        return rev, cache if rev == cache.get("revision") else {}

    def summary(self, db, cache):
        if "summary" not in cache:
            buckets = dict(db.execute("SELECT bucket,count(*) FROM catalog GROUP BY bucket"))
            folders = buckets.pop("目录", 0)
            files = sum(buckets.values())
            groups, copies, redundant = db.execute("""SELECT count(*),coalesce(sum(n),0),coalesce(sum((n-1)*bytes),0)
                                                      FROM cat_groups""").fetchone()
            ai, total, manual = db.execute("SELECT sum(ai),sum(size),sum(manual) FROM catalog").fetchone()
            cache["summary"] = dict(all=files+folders, files=files, folders=folders, ai=ai or 0,
                processed=manual or 0, duplicate=groups, copies=copies, redundant=redundant,
                new=buckets.get("等待校验",0), auto=files-buckets.get("等待校验",0),
                bytes=total or 0, buckets=buckets, timestamp=float(self.read(db,"time","0")))
        return cache["summary"]

    def overview(self, db, roots, path, cache, focused=False):
        key = ("overview",path,focused)
        if key in cache:
            return cache[key]
        if path and not any(path == r["path"] or r["path"] in map(str,Path(path).parents) for r in roots):
            raise ValueError("目录已移出监测范围")
        if not path and len(roots)==1:
            path = roots[0]["path"]
        nodes = {}
        def node(p):
            if p not in nodes:
                nodes[p] = dict(path=p,files=0,folders=0,bytes=0,duplicate=0,kinds=Counter(),topics=Counter(),signals=Counter(),mtime=0)
            return nodes[p]
        direct = node("")
        if not path:
            for root in roots:
                node(root["path"])
        prefix = os.path.join(path,"") if path else ""
        where = " WHERE c.path>=? AND c.path<?" if prefix else ""
        params = (prefix,prefix[:-1]+chr(ord(prefix[-1])+1)) if prefix else ()
        root_paths = {r["id"]: r["path"] for r in roots}
        signals = BUSINESS | ENGINEERING | {"测试验证","项目管理","报告","会议","数据库","设计素材","研究笔记","说明文档","人工智能"}
        @lru_cache(8192)
        def topical(raw):
            return signals.intersection(json.loads(raw))
        for rid,p,kind,size,mtime,bucket,dupe,raw,extra in db.execute(
                """SELECT root_id,path,kind,size,mtime,bucket,g.n IS NOT NULL,c.tags,c.id!=g.keeper
                   FROM catalog c LEFT JOIN cat_groups g ON c.sha=g.sha"""+where,params):
            if focused and (bucket=="依赖与缓存" or extra or kind=="folder"):
                continue
            if not path:
                n = node(root_paths[rid])
            else:
                name,sep,_ = p[len(prefix):].partition(os.sep)
                n = node(prefix+name) if sep or kind=="folder" else direct
            if kind=="folder":
                if p!=n["path"]:
                    n["folders"]+=1
                continue
            n["files"]+=1
            n["bytes"]+=size
            n["mtime"]=max(n["mtime"],mtime)
            n["duplicate"]+=dupe
            n["kinds"][kind]+=1
            n["topics"][bucket]+=1
            if bucket!="依赖与缓存":
                n["signals"].update(topical(raw))
        if not direct["files"]:
            nodes.pop("")
        data = dict(path=path, children=sorted(nodes.values(),key=lambda x:-x["files"]))
        if len(cache)<80:
            cache[key]=data
        return data

    def graph(self, db, d):
        _, cache = self.snapshot(db)
        tag, project = d.get("tag",""), d.get("project","")
        key = ("map",tag,project,bool(d.get("projects")))
        if key in cache:
            return cache[key]
        args, join, filters = [], "", []
        if tag=="重复":
            join=" JOIN cat_groups g ON g.sha=c.sha"
        elif tag:
            join=" JOIN cat_tags t ON t.id=c.id"
            filters.append("t.tag=?")
            args.append(tag)
        if project:
            filters.append("c.project=?")
            args.append(project)
        where = " WHERE c.kind!='folder'" + "".join(" AND "+f for f in filters)
        if project:
            prefix = os.path.join(project,*d.get("parts",[]),"")
            folders = Counter()
            entries = []
            for i,p,n,k in db.execute("SELECT c.id,c.path,c.name,c.kind FROM catalog c"+join+where+
                                      " AND c.path>=? AND c.path<? ORDER BY c.name",
                                      args+[prefix,prefix[:-1]+chr(ord(prefix[-1])+1)]):
                name,sep,_=p[len(prefix):].partition(os.sep)
                if sep:
                    folders[name]+=1
                else:
                    entries.append(dict(id=i,path=p,name=n,kind=k))
            return dict(entries=entries,folders=folders)
        if tag or d.get("projects"):
            key = ("projects",tag)
            if key in cache:
                return cache[key]
            result = dict(projects=[dict(path=p,count=n,name=os.path.basename(p) or p,projectId=p)
                for p,n in db.execute("SELECT c.project,count(*) FROM catalog c"+join+where+
                                      " GROUP BY c.project ORDER BY count(*) DESC,c.project",args)])
        else:
            tags = dict(db.execute("SELECT tag,count(*) FROM cat_tags GROUP BY tag"))
            if self.summary(db,cache)["copies"]:
                tags["重复"]=self.summary(db,cache)["copies"]
            result = dict(tags=tags)
        if len(cache)<80:
            cache[key]=result
        return result

    def page(self, d, stars):
        view = d.get("view","all")
        with self.index._connect() as db:
            rev, cache = self.snapshot(db)
            roots = [dict(r) for r in db.execute("SELECT id,path FROM roots WHERE active=1")]
            data = dict(roots=roots,stars=list(stars),counts=self.summary(db,cache),rev=rev,rows=[],total=0,
                        policy=json.loads(self.read(db,"policy","{}")),run=self.read(db,"run"))
            if view=="overview":
                data["overview"]=self.overview(db,roots,d.get("path",""),cache,bool(d.get("focused")))
                return data
            if view in ("map","timeline","trash","auto","projects"):
                return data
            join=" LEFT JOIN cat_groups g ON g.sha=c.sha"
            filters, args = [], []
            if d.get('parent'):
                filters.append("c.kind!='folder'")
                if d.get("focused"):
                    filters.append("c.bucket!='依赖与缓存' AND NOT EXISTS (SELECT 1 FROM cat_groups dg WHERE dg.sha=c.sha AND dg.keeper!=c.id)")
            if view=="duplicate":
                join=" JOIN cat_groups g ON g.keeper=c.id"
            if view=="new":
                filters.append("c.bucket='等待校验'")
            if view=="processed":
                filters.append("c.manual=1")
            if view=="ai":
                filters.append("c.ai=1")
            if view=="star":
                db.execute("CREATE TEMP TABLE stars(id INTEGER PRIMARY KEY)")
                db.executemany("INSERT INTO stars VALUES (?)", [(i,) for i in stars])
                filters.append("c.id IN (SELECT id FROM stars)")
            for k,expr in [("root","c.root_id=?"),("kind","c.kind=?"),("since","c.first_seen>=?"),
                           ("bucket","c.bucket=?"),("parent","c.parent=?"),("sha","c.sha=?")]:
                if d.get(k):
                    filters.append(expr)
                    args.append(d[k])
            query=d.get("q","").strip()
            if query:
                key=("search",query)
                if key not in cache:
                    matches=self.index.matches(query)
                    if len(cache)<80:
                        cache[key]=matches
                else:
                    matches=cache[key]
                db.execute("CREATE TEMP TABLE hits(id INTEGER PRIMARY KEY)")
                db.executemany("INSERT INTO hits VALUES (?)",[(i,) for i in matches])
                filters.append("c.id IN (SELECT id FROM hits)")
            where = (" WHERE "+" AND ".join(filters)) if filters else ""
            order=ORDER.get(d.get("order"), ORDER["updated"])
            if view=="duplicate" and not filters:
                total=data["counts"]["duplicate"]
                order="g.bytes*(g.n-1) DESC,g.keeper"
            elif view=="all" and not filters:
                total=data["counts"]["all"]
            else:
                total=db.execute("SELECT count(*) FROM catalog c"+(join if view=="duplicate" else "")+where,args).fetchone()[0]
            page=max(0,min(int(d.get("page",0)),(total-1)//60))
            ids=[r[0] for r in db.execute("SELECT c.id FROM catalog c"+(join if view=="duplicate" else "")+
                    where+" ORDER BY "+order+" LIMIT 60 OFFSET ?",args+[page*60])]
            if d.get("sha"):
                data["comparison"]=compare_dirs(db,d["sha"])
            data.update(rows=self.items(db,ids),total=total,page=page)
            return data

    @staticmethod
    def items(db,ids):
        result=[]
        for i in ids:
            row=db.execute("""SELECT c.*,g.n FROM catalog c LEFT JOIN cat_groups g ON c.sha=g.sha WHERE c.id=?""",(i,)).fetchone()
            if row:
                result.append(dict(row,protected=owner(row["path"])[1]=="项目依赖",sha256=row["sha"],tags=json.loads(row["tags"]),duplicate=bool(row["n"]),
                                   status="processed" if row["manual"] else "new"))
        return result

    def policy(self, method, target):
        if method not in ("","organize","backup","zip"):
            raise ValueError("不允许自动执行此操作")
        if method and any(Path(target)==Path(r["path"]) or Path(r["path"]) in Path(target).parents
                          for r in self.index.roots() if r["active"]):
            raise ValueError("请选择监测范围外的本地目标目录")
        with self.index._connect() as db:
            self.write(db,"policy",json.dumps(dict(method=method,target=target)))
            self.write(db,"run","已启用，等待扫描" if method else "")

    def export(self, cancel):
        # Only verified, unique content. Fail closed on storage limits and stale sources.
        with self.index._connect() as db:
            opts=json.loads(self.read(db,"policy","{}"))
            method=opts.get("method")
            if not method:
                return
            target=Path(opts["target"])
            if not target.is_dir() or target.resolve()!=target or any(
                    target==Path(r["path"]) or Path(r["path"]) in target.parents
                    for r in self.index.roots() if r["active"]):
                raise ValueError("自动导出目标不可用或在监测范围内")
            done=0
            while not cancel.is_set():
                rows=db.execute("""SELECT c.path,c.name,c.kind,c.size,c.mtime,c.sha AS sha256
                    FROM catalog c LEFT JOIN cat_groups g ON c.sha=g.sha
                    WHERE c.sha!='' AND (g.keeper IS NULL OR c.id=g.keeper)
                    AND NOT EXISTS (SELECT 1 FROM cat_exports e WHERE e.destination=? AND e.method=? AND e.sha=c.sha)
                    LIMIT 100""",(str(target),method)).fetchall()
                if not rows:
                    break
                if shutil.disk_usage(target).free < (2<<30)+sum(x["size"]+4096 for x in rows)*1.1:
                    raise ValueError("目标磁盘空间不足，已暂停自动导出，预留 2 GB")
                output=actions.execute(method,[dict(r) for r in rows],str(target))
                db.executemany("INSERT OR IGNORE INTO cat_exports VALUES (?,?,?,?)",
                    [(str(target),method,x["sha256"],output["paths"][0 if method=="zip" else i]) for i,x in enumerate(rows)])
                done+=len(rows)
                self.write(db,"run",f"本轮已校验 {done} 个文件")
                db.commit()
            if not done and not cancel.is_set():
                self.write(db,"run","没有待导出的新内容")
