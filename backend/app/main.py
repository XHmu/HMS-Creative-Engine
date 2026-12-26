"""Foundation 0.2.0 API. All writes serialized in a single local server process."""
import asyncio
import json
import os
import sqlite3
import threading
import uuid
from contextlib import contextmanager, asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ConfigDict
from backend.app.core.config import PROJECT_ROOT

DATA = Path(os.environ.get("HMS_DATA_DIR", PROJECT_ROOT / "data")).resolve()
DB = DATA / "hms.db"
BACKUPS = DATA / "backups"
LOCK = threading.RLock()
SCHEMA = (PROJECT_ROOT / "backend/schema.sql").read_text(encoding="utf-8")
TYPES = {"character":"character_profiles","profession":"professions","skill":"skills","equipment":"equipment"}
TABLES = ["entities","entity_aliases","source_references","entity_sources","field_provenance","character_profiles","professions","skills","equipment","attribute_definitions","rule_sets","entity_versions","entity_relations"]
SOURCE_TYPES = {"canon","derived","fanmade","modified"}
STATUS = {"verified","inferred","proposed","disputed","deprecated"}
FIELDS = {
 "character": ["gender","race_id","birth_date","origin_location_id","faction_id","personality_json","appearance_json","background","biography","extra_data"],
 "profession": ["profession_category","parent_profession_id","base_attributes_json","growth_rules_json","special_traits_json","is_advanced"],
 "skill": ["skill_category","skill_rank","max_level","profession_id","acquisition_methods_json","prerequisites_json"],
 "equipment": ["equipment_type","quality","required_level","attribute_effects_json","special_effects_json","durability"]
}
def now(): return datetime.now(timezone.utc).isoformat()
def uid(prefix): return prefix + "_" + uuid.uuid4().hex
def fail(msg, status=400): raise HTTPException(status,msg)
def connect(path=DB):
    c=sqlite3.connect(path, timeout=15)
    c.row_factory=sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    return c
@contextmanager
def transaction():
    with LOCK:
        c=connect()
        try:
            with c:
                yield c
        finally: c.close()
def rows(c,sql,args=()): return [dict(r) for r in c.execute(sql,args)]
def one(c,sql,args=()):
    r=c.execute(sql,args).fetchone()
    return dict(r) if r else None
def entity(c,eid):
    r=one(c,"SELECT * FROM entities WHERE id=?",(eid,))
    if not r: fail("资料不存在",404)
    return r
def columns(c,t): return [r["name"] for r in c.execute(f"PRAGMA table_info({t})")]
def insert(c,t,data):
    if not data or not set(data)<=set(columns(c,t)): fail("数据字段不合法："+t)
    data=dict(data)
    defaults={"character_profiles":{"personality_json":"{}","appearance_json":"{}","extra_data":"{}"},"professions":{"base_attributes_json":"{}","growth_rules_json":"{}","special_traits_json":"{}","is_advanced":0},"skills":{"acquisition_methods_json":"[]","prerequisites_json":"{}"},"equipment":{"attribute_effects_json":"[]","special_effects_json":"[]"}}
    for k,v in defaults.get(t,{}).items(): data.setdefault(k,v)
    keys=list(data)
    c.execute(f"INSERT INTO {t} ({','.join(keys)}) VALUES ({','.join('?' for _ in keys)})", [data[k] for k in keys])
def snapshot(c,eid):
    r=entity(c,eid)
    r["detail"]=one(c,f"SELECT * FROM {TYPES[r['entity_type']]} WHERE entity_id=?",(eid,)) or {}
    r["detail"].pop("entity_id",None)
    r["aliases"]=[x["alias"] for x in rows(c,"SELECT alias FROM entity_aliases WHERE entity_id=? ORDER BY id",(eid,))]
    r["sources"]=rows(c,"SELECT source_id,evidence_type,confidence,notes FROM entity_sources WHERE entity_id=? ORDER BY id",(eid,))
    r["provenance"]=rows(c,"SELECT field_path,source_id,evidence_type,notes FROM field_provenance WHERE entity_id=? ORDER BY id",(eid,))
    r["relations"]=rows(c,"SELECT target_entity_id,relation_type,direction,metadata FROM entity_relations WHERE source_entity_id=? ORDER BY id",(eid,))
    return r
def record(c,eid,note):
    s=snapshot(c,eid)
    insert(c,"entity_versions",{"entity_id":eid,"version_number":s["current_version"],"snapshot_json":json.dumps(s,ensure_ascii=False),"change_note":note,"created_at":now()})
def baseline(c,eid):
    r=entity(c,eid)
    if not one(c,"SELECT id FROM entity_versions WHERE entity_id=? AND version_number=?",(eid,r["current_version"])): record(c,eid,"升级前基准")
def bump(c,eid,note):
    c.execute("UPDATE entities SET current_version=current_version+1,updated_at=? WHERE id=?",(now(),eid))
    record(c,eid,note)
class SourceLink(BaseModel):
    model_config=ConfigDict(extra="forbid")
    source_id:str
    evidence_type:str="explicit"
    confidence:float|None=Field(None,ge=0,le=1)
    notes:str|None=None
class Provenance(BaseModel):
    model_config=ConfigDict(extra="forbid")
    field_path:str=Field(min_length=1,max_length=200)
    source_id:str
    evidence_type:str="explicit"
    notes:str|None=None
class Relation(BaseModel):
    model_config=ConfigDict(extra="forbid")
    target_entity_id:str
    relation_type:str=Field(min_length=1,max_length=60)
    direction:str="directed"
    metadata:str="{}"
class Entry(BaseModel):
    model_config=ConfigDict(extra="forbid")
    id:str|None=Field(None,min_length=2,max_length=64,pattern=r"^[a-zA-Z0-9_-]+$")
    entity_type:str
    name:str=Field(min_length=1,max_length=200)
    description:str|None=None
    source_type:str="fanmade"
    canon_status:str="proposed"
    detail:dict[str,Any]=Field(default_factory=dict)
    aliases:list[str]=Field(default_factory=list)
    sources:list[SourceLink]=Field(default_factory=list)
    provenance:list[Provenance]=Field(default_factory=list)
    relations:list[Relation]=Field(default_factory=list)
class Source(BaseModel):
    model_config=ConfigDict(extra="forbid")
    id:str|None=Field(None,pattern=r"^[a-zA-Z0-9_-]+$")
    source_type:str="canon"
    title:str=Field(min_length=1,max_length=300)
    chapter_number:int|None=Field(None,ge=0)
    chapter_title:str|None=None
    location:str|None=None
    quote:str|None=None
    notes:str|None=None
def json_field(value, name):
    if isinstance(value,str):
        try: value=json.loads(value)
        except ValueError: fail("JSON 格式错误："+name)
    if not isinstance(value,(list,dict)): fail("JSON 必须是对象或数组："+name)
    try: return json.dumps(value,ensure_ascii=False,allow_nan=False)
    except ValueError: fail("JSON 不允许 NaN 或 Infinity："+name)
def apply(c,eid,p):
    if p.entity_type not in TYPES or p.source_type not in SOURCE_TYPES or p.canon_status not in STATUS or not p.name.strip(): fail("资料类型、来源、状态或名称无效")
    fields=FIELDS[p.entity_type]
    if not set(p.detail)<=set(fields): fail("未知专属字段")
    d={}
    for k,v in p.detail.items():
        if v is None or v=="": continue
        if k.endswith("_json") or k=="extra_data": v=json_field(v,k)
        elif k in ("max_level","required_level","is_advanced"):
            if not isinstance(v,int) or v<0 or (k=="is_advanced" and v not in (0,1)): fail("数值无效："+k)
        elif k=="durability":
            if not isinstance(v,(float,int)) or not 0<=v<=1e100: fail("耐久无效")
        elif not isinstance(v,str): fail("文本字段无效："+k)
        if k in ("profession_id","parent_profession_id"):
            if entity(c,v)["entity_type"]!="profession" or v==eid: fail("职业关联无效")
        d[k]=v
    c.execute("UPDATE entities SET name=?,description=?,source_type=?,canon_status=? WHERE id=?",(p.name.strip(),p.description,p.source_type,p.canon_status,eid))
    t=TYPES[p.entity_type]
    c.execute(f"DELETE FROM {t} WHERE entity_id=?",(eid,))
    insert(c,t,{"entity_id":eid,**d})
    for t in ("entity_aliases","entity_sources","field_provenance"): c.execute(f"DELETE FROM {t} WHERE entity_id=?",(eid,))
    c.execute("DELETE FROM entity_relations WHERE source_entity_id=?",(eid,))
    for alias in dict.fromkeys(a.strip() for a in p.aliases if a.strip()): insert(c,"entity_aliases",{"entity_id":eid,"alias":alias})
    for s in p.sources: insert(c,"entity_sources",{"entity_id":eid,**s.model_dump()})
    for s in p.provenance: insert(c,"field_provenance",{"entity_id":eid,**s.model_dump()})
    for r in p.relations:
        if r.target_entity_id==eid or r.direction not in ("directed","bidirectional"): fail("关系无效")
        rd=r.model_dump();rd["metadata"]=json_field(rd["metadata"],"metadata")
        insert(c,"entity_relations",{"source_entity_id":eid,**rd})
def backup(label):
    with LOCK:
        target=BACKUPS / f"hms-{label}-{datetime.now().strftime('%Y%m%d-%H%M%S-%f')}.db"
        src=connect(); dst=sqlite3.connect(target)
        try: src.backup(dst)
        finally: src.close();dst.close()
        return target.name
def auto_backup():
    with LOCK:
        if not any(datetime.now().timestamp()-p.stat().st_mtime<86400 for p in BACKUPS.glob("hms-auto-*.db")): backup("auto")
async def auto_loop():
    while True:
        await asyncio.sleep(3600)
        try: await asyncio.to_thread(auto_backup)
        except Exception:
            import logging
            logging.exception("Automatic backup failed")
@asynccontextmanager
async def lifespan(app):
    DATA.mkdir(parents=True,exist_ok=True);BACKUPS.mkdir(exist_ok=True)
    existed=DB.exists()
    if existed:
        with transaction() as c:
            v=c.execute("PRAGMA user_version").fetchone()[0]
            if v>2: raise RuntimeError("数据库来自更高版本")
        if v<2: backup("pre-upgrade")
    with transaction() as c:
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript(SCHEMA)
        for r in rows(c,"SELECT id FROM entities"): baseline(c,r["id"])
        c.execute("PRAGMA user_version=2")
    auto_backup()
    task=asyncio.create_task(auto_loop())
    try: yield
    finally: task.cancel()
app=FastAPI(title="HMS Creative Engine",version="0.2.0",lifespan=lifespan)
@app.middleware("http")
async def local_only(request:Request,call_next):
    if request.headers.get("host","").split(":")[0] not in ("127.0.0.1","localhost","testserver"):
        return JSONResponse({"detail":"仅允许本机访问"},403)
    origin=request.headers.get("origin")
    if origin and origin not in ("http://127.0.0.1:8000","http://localhost:8000","http://testserver"):
        return JSONResponse({"detail":"拒绝跨站请求"},403)
    return await call_next(request)
@app.exception_handler(sqlite3.IntegrityError)
def integrity(request,exc): return JSONResponse({"detail":"数据冲突或关联对象不存在："+str(exc)},409)
@app.get("/api/health")
def health(): return {"status":"ok","version":"0.2.0"}
@app.get("/api/entities")
def listing(q:str="",entity_type:str="",include_archived:bool=False):
    with transaction() as c:
        return rows(c,"SELECT * FROM entities e WHERE (? OR e.status='active') AND (?='' OR e.entity_type=?) AND (?='' OR instr(e.name,?)>0 OR instr(coalesce(e.description,''),?)>0 OR EXISTS(SELECT 1 FROM entity_aliases a WHERE a.entity_id=e.id AND instr(a.alias,?)>0)) ORDER BY e.updated_at DESC",(include_archived,entity_type,entity_type,q,q,q,q))
@app.get("/api/entities/{eid}")
def get(eid:str):
    with transaction() as c: return snapshot(c,eid)
@app.get("/api/entities/{eid}/incoming")
def incoming(eid:str):
    with transaction() as c:
        entity(c,eid)
        return rows(c,"SELECT r.source_entity_id,r.relation_type,r.direction,e.name FROM entity_relations r JOIN entities e ON r.source_entity_id=e.id WHERE r.target_entity_id=? ORDER BY e.name",(eid,))
@app.post("/api/entities")
def create(p:Entry):
    eid=p.id or uid(p.entity_type)
    with transaction() as c:
        insert(c,"entities",{"id":eid,"entity_type":p.entity_type,"name":p.name,"created_at":now(),"updated_at":now(),"source_type":p.source_type,"canon_status":p.canon_status,"status":"active","current_version":1,"metadata":"{}"})
        apply(c,eid,p);record(c,eid,"创建")
        return snapshot(c,eid)
@app.put("/api/entities/{eid}")
def update(eid:str,p:Entry):
    with transaction() as c:
        if entity(c,eid)["entity_type"]!=p.entity_type: fail("不能修改资料类型")
        baseline(c,eid);apply(c,eid,p);bump(c,eid,"编辑")
        return snapshot(c,eid)
@app.delete("/api/entities/{eid}")
def archive(eid:str):
    with transaction() as c:
        baseline(c,eid);c.execute("UPDATE entities SET status='archived' WHERE id=?",(eid,));bump(c,eid,"归档")
        return {"ok":True}
@app.post("/api/entities/{eid}/unarchive")
def unarchive(eid:str):
    with transaction() as c:
        baseline(c,eid);c.execute("UPDATE entities SET status='active' WHERE id=?",(eid,));bump(c,eid,"取消归档")
        return snapshot(c,eid)
@app.get("/api/entities/{eid}/versions")
def versions(eid:str):
    with transaction() as c:
        entity(c,eid)
        return rows(c,"SELECT version_number,change_note,created_at,snapshot_json FROM entity_versions WHERE entity_id=? ORDER BY version_number DESC",(eid,))
@app.post("/api/entities/{eid}/rollback/{version}")
def rollback(eid:str,version:int):
    with transaction() as c:
        current=snapshot(c,eid)
        old=one(c,"SELECT snapshot_json FROM entity_versions WHERE entity_id=? AND version_number=?",(eid,version))
        if not old: fail("版本不存在",404)
        s=json.loads(old["snapshot_json"])
        keys=Entry.model_fields
        # Older 0.1 snapshots contain only basic fields; keep missing details/links.
        payload={k:s.get(k,current.get(k)) for k in keys if k!="id"}
        apply(c,eid,Entry.model_validate(payload))
        c.execute("UPDATE entities SET status=? WHERE id=?",(s.get("status",current["status"]),eid))
        bump(c,eid,f"回滚至 v{version}")
        return snapshot(c,eid)
@app.get("/api/sources")
def sources():
    with transaction() as c: return rows(c,"SELECT * FROM source_references ORDER BY chapter_number,title")
@app.post("/api/sources")
def create_source(p:Source):
    with transaction() as c:
        d=p.model_dump();d["id"]=d["id"] or uid("source");d["created_at"]=now()
        insert(c,"source_references",d);return d
@app.get("/api/export")
def export():
    with transaction() as c: return {"format":"hms-foundation","version":2,"tables":{t:rows(c,f"SELECT * FROM {t}") for t in TABLES}}
def validate_tables(c,tables):
    if not isinstance(tables,dict) or set(tables)!=set(TABLES): fail("不支持的导入表结构")
    for t in TABLES:
        if not isinstance(tables[t],list): fail("表必须是数组")
        allowed=set(columns(c,t))
        for r in tables[t]:
            if not isinstance(r,dict) or not set(r)<=allowed or any(isinstance(v,(dict,list)) for v in r.values()): fail("无效表字段："+t)
def check(c):
    if c.execute("PRAGMA integrity_check").fetchone()[0]!="ok" or c.execute("PRAGMA foreign_key_check").fetchone(): fail("数据库完整性检查失败")
    for r in rows(c,"SELECT * FROM entities"):
        if r["entity_type"] not in TYPES or r["source_type"] not in SOURCE_TYPES or r["canon_status"] not in STATUS or r["status"] not in ("active","archived") or not isinstance(r["name"],str) or not r["name"].strip(): fail("无效实体数据")
    for kind,t in TYPES.items():
        for r in rows(c,f"SELECT * FROM {t}"):
            if entity(c,r["entity_id"])["entity_type"] != kind: fail("专属资料类型不匹配")
            for k,v in r.items():
                if v is not None and (k.endswith("_json") or k=="extra_data"): json_field(v,k)
    for r in rows(c,"SELECT * FROM entity_versions"):
        try: 
            v=json.loads(r["snapshot_json"])
            if not isinstance(v,dict): raise ValueError()
        except (TypeError,ValueError): fail("无效版本快照")
@app.post("/api/import")
def import_data(payload:dict,confirm:bool=False):
    if not confirm: fail("需要确认整库替换")
    if payload.get("format")!="hms-foundation" or payload.get("version")!=2: fail("仅支持本系统 0.2 导出文件")
    with transaction() as c:
        tables=payload.get("tables")
        validate_tables(c,tables)
        saved=backup("pre-import")
        for t in reversed(TABLES): c.execute(f"DELETE FROM {t}")
        for t in TABLES:
            for r in tables[t]: insert(c,t,r)
        check(c)
        return {"ok":True,"safety_backup":saved}
@app.get("/api/backups")
def list_backups():
    with LOCK: return [{"name":p.name,"size":p.stat().st_size,"modified":datetime.fromtimestamp(p.stat().st_mtime).isoformat()} for p in sorted(BACKUPS.glob("*.db"),key=lambda p:p.stat().st_mtime,reverse=True)]
@app.post("/api/backups")
def create_backup(): return {"name":backup("manual")}
@app.post("/api/backups/restore/{name}")
def restore(name:str):
    if Path(name).name!=name or not name.endswith(".db"): fail("非法备份名称")
    path=BACKUPS/name
    if not path.is_file(): fail("备份不存在",404)
    with LOCK:
        src=connect(path)
        try:
            check(src)
            if src.execute("PRAGMA user_version").fetchone()[0]>2: fail("备份来自更高版本")
            with transaction() as live:
                for t in TABLES:
                    if set(columns(src,t))!=set(columns(live,t)): fail("不兼容的备份")
            saved=backup("pre-restore")
            dst=connect()
            try: src.backup(dst)
            finally: dst.close()
        finally: src.close()
        with transaction() as c:
            for r in rows(c,"SELECT id FROM entities"): baseline(c,r["id"])
            c.execute("PRAGMA user_version=2")
        return {"ok":True,"safety_backup":saved}
@app.get("/api/integrity")
def integrity_check():
    with transaction() as c: check(c);return {"ok":True}
DIST=PROJECT_ROOT/"frontend/dist"
@app.get("/")
def index():
    if not (DIST/"index.html").exists(): fail("前端尚未构建",503)
    return FileResponse(DIST/"index.html")
if (DIST/"assets").is_dir(): app.mount("/assets",StaticFiles(directory=DIST/"assets"),name="assets")
