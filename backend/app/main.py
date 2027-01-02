"""HMS API. All writes serialized in a single local server process."""
import asyncio
import csv
import io
import hashlib
import json
import os
import sqlite3
import threading
import uuid
from contextlib import contextmanager, asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse
from typing import Any
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError, BaseModel, Field, ConfigDict
from backend.app.core.config import PROJECT_ROOT, VERSION, SOURCE_REVISION, SOURCE_DIRTY, SOURCE_ID, resolve_data_dir, require_prepared_database
from backend.app.services import canon_import, character_calculation, character_growth, character_snapshots, character_state, growth_import, mechanics, profession_routes, secondary_professions, ability_import, storage, promotion_mapping, promotion_decisions, environment as env_service, temp_business
from contextlib import closing
from typing import Literal
SNAPSHOT_FORMAT=1
def runtime_environment():
    explicit=os.environ.get("HMS_ENVIRONMENT", "").strip().lower()
    if explicit in {"formal", "temp"}: return explicit
    return "formal" if DATA_MODE == "shared" else "temp"
# A whole-database restore/import or server restart invalidates open editors.
REVISION_EPOCH=uuid.uuid4().hex

DATA, DATA_MODE = resolve_data_dir()
DB = DATA / "hms.db"
BACKUPS = DATA / "backups"
LOCK = threading.RLock()
SCHEMA = (PROJECT_ROOT / "backend/schema.sql").read_text(encoding="utf-8")
TYPES = {"character":"character_profiles","profession":"professions","skill":"skills","equipment":"equipment"}
ENTITY_TYPES=set(TYPES)|{"item","race","organization","faction","civilization","location","creature","technology","blueprint","quest","mechanism","concept"}
TABLES = ["entities","entity_aliases","source_references","entity_sources","field_provenance","character_profiles","professions","skills","equipment","attribute_definitions","rule_sets","entity_versions","entity_relations"] + list(storage.V4_TABLES) + list(storage.V5_TABLES) + list(storage.V6_TABLES) + list(storage.V7_TABLES) + list(storage.V8_TABLES)
SOURCE_TYPES = {"canon","derived","fanmade","modified"}
STATUS = {"verified","inferred","proposed","disputed","deprecated"}
FIELDS = {
 "character": ["gender","race_id","birth_date","origin_location_id","faction_id","personality_json","appearance_json","background","biography","extra_data"],
 "profession": ["profession_category","parent_profession_id","base_attributes_json","growth_rules_json","special_traits_json","is_advanced"],
 "skill": ["skill_category","skill_rank","max_level","profession_id","acquisition_methods_json","prerequisites_json"],
 "equipment": ["equipment_type","quality","required_level","attribute_effects_json","special_effects_json","durability"]
}
def now(): return datetime.now(timezone.utc).isoformat(timespec="microseconds")
def uid(prefix): return prefix + "_" + uuid.uuid4().hex
def fail(msg, status=400): raise HTTPException(status,msg)
def connect(path=DB): return storage.connect(path)
@contextmanager
def transaction():
    with LOCK:
        c=connect()
        try:
            with c:
                yield c
        finally: c.close()
def rows(c,sql,args=()): return [dict(r) for r in c.execute(sql,args)]
def like_pattern(q): return "%"+q.replace("\\","\\\\").replace("%","\\%").replace("_","\\_")+"%"
# Maps staging assets to a business category so the catalog can offer
# 人物/职业/技能/装备… filters and counts without re-parsing JSON in the
# application layer.  Resolution order per asset (uses the same priority for
# list, filter, facets and stats):
#   1. the latest candidate revision's explicit classification — the
#      finer-grained payload.entity_kind before payload.entity_type, so edited
#      candidates keep their corrected values;
#   2. the original payload's entity_kind / entity_type via the same
#      finer-field-first rule, consulted only when the latest candidate
#      revision provides no classification of its own (the original never
#      unconditionally overrides the candidate revision);
#   3. the staging kind's own family (ability candidates stay ability-family,
#      item candidates stay item-family, …).
# Explicit semantic fields win; compound or unrecognized values pass through
# verbatim instead of being guessed into a wrong bucket.
def _staging_json_field_expr(field, json_col):
    return "NULLIF(TRIM(COALESCE(json_extract("+json_col+",'$.payload."+field+"'),'')),'')"
_C_EK = _staging_json_field_expr("entity_kind", "r.candidate_json")
_C_ET = _staging_json_field_expr("entity_type", "r.candidate_json")
_O_EK = _staging_json_field_expr("entity_kind", "a.original_payload_json")
_O_ET = _staging_json_field_expr("entity_type", "a.original_payload_json")
_KIND_FAMILY_EXPR = (
    "CASE WHEN a.kind='entity_candidate' THEN 'entity_candidate' "
    "WHEN a.kind='profession_candidate' THEN 'profession' "
    "WHEN a.kind IN ('ability_candidate','ability_instance_candidate') THEN 'ability' "
    "WHEN a.kind IN ('item_candidate','item_instance_candidate') THEN 'item' "
    "WHEN a.kind='character_snapshot' THEN 'character' "
    "WHEN a.kind IN ('growth_event','acquisition_candidate') THEN 'growth' "
    "WHEN a.kind IN ('fact_observation','raw_record','source_evidence','mechanism_observation') THEN 'observation' "
    "WHEN a.kind IN ('review_issue','conflict') THEN 'review' "
    "WHEN a.kind LIKE 'legacy_%' THEN 'legacy' "
    "ELSE a.kind END"
)
_ENTITY_KIND_MAP = {
    "character": "character", "profession": "profession", "skill": "skill",
    "specialty": "specialty", "talent": "talent",
    "profession_knowledge": "profession_knowledge", "ability": "ability",
    "blueprint": "blueprint", "equipment": "equipment", "item": "item",
    "consumable": "consumable", "material": "material", "robot": "robot",
}
# Knowledge is the generic entity_type spelling of 职业知识.
_ENTITY_TYPE_MAP = dict(_ENTITY_KIND_MAP)
_ENTITY_TYPE_MAP.update({
    "knowledge": "profession_knowledge", "race": "race", "organization": "organization",
    "faction": "faction", "location": "location", "creature": "creature",
    "technology": "technology", "civilization": "civilization", "quest": "quest",
    "mechanism": "mechanism", "concept": "concept", "technique": "technique",
    "status": "status", "other": "other",
})
_KIND_MAP_SQL = " ".join(f"WHEN '{k}' THEN '{v}'" for k, v in _ENTITY_KIND_MAP.items())
_TYPE_MAP_SQL = " ".join(f"WHEN '{k}' THEN '{v}'" for k, v in _ENTITY_TYPE_MAP.items())
def _category_map_expr(value_expr, map_sql, kind_field):
    lowered = "LOWER("+value_expr+")"
    passthrough = value_expr if kind_field else lowered
    return "CASE "+lowered+" "+map_sql+" ELSE "+passthrough+" END"
BUSINESS_CATEGORY_EXPR = (
    "CASE "
    f"WHEN {_C_EK} IS NOT NULL THEN {_category_map_expr(_C_EK, _KIND_MAP_SQL, True)} "
    f"WHEN {_C_ET} IS NOT NULL THEN {_category_map_expr(_C_ET, _TYPE_MAP_SQL, False)} "
    f"WHEN {_O_EK} IS NOT NULL THEN {_category_map_expr(_O_EK, _KIND_MAP_SQL, True)} "
    f"WHEN {_O_ET} IS NOT NULL THEN {_category_map_expr(_O_ET, _TYPE_MAP_SQL, False)} "
    f"ELSE {_KIND_FAMILY_EXPR} END"
)
# Shared display-name priority (canonical -> ordinary -> raw), matching the
# frontend `displayName` resolver in stagingReviewModel.ts.
_CANONICAL_NAME_KEYS = ("canonical_name","canonical_name_candidate","normalized_name_candidate")
_ORDINARY_NAME_KEYS = (
    "name","profession_name","skill_name","ability_name","equipment_name","item_name",
    "definition_name","character_name","mechanism_name","chapter_title","title",
    "subject","holder","owner","target",
)
_RAW_NAME_KEYS = ("raw_name",)
def _pick_name(scope):
    if not isinstance(scope, dict): return ""
    for group in (_CANONICAL_NAME_KEYS, _ORDINARY_NAME_KEYS, _RAW_NAME_KEYS):
        for k in group:
            v = scope.get(k)
            if isinstance(v, str) and v.strip(): return v.strip()
            if isinstance(v, (int, float)) and not isinstance(v, bool): return str(v)
    return ""
def _name_from_payload(payload):
    if not isinstance(payload, dict): return ""
    inner = payload.get("payload")
    if isinstance(inner, dict):
        name = _pick_name(inner)
        if name: return name
    return _pick_name({k: v for k, v in payload.items() if k != "payload"})
def _fallback_name(payload):
    if not isinstance(payload, dict): return ""
    for scope in (payload.get("payload"), payload):
        if isinstance(scope, dict):
            for k in ("subject","record_id","local_id"):
                v = scope.get(k)
                if isinstance(v, str) and v.strip(): return v
    return ""
def _asset_display_name(payload, original=None):
    for source in (payload, original):
        name = _name_from_payload(source)
        if name: return name
    for source in (payload, original):
        fallback = _fallback_name(source)
        if fallback: return fallback
    return ""
def one(c,sql,args=()):
    r=c.execute(sql,args).fetchone()
    return dict(r) if r else None
# Derived business category for entities: candidate metadata wins, plain entities
# fall back to entity_type (so formal-environment rows behave identically).
_ENTITY_BUSINESS_CATEGORY_EXPR = (
    "COALESCE(NULLIF(json_extract(e.metadata,'$.business_category'),''),e.entity_type)"
)
def _decorate_candidate_entity(r):
    try: meta=json.loads(r.get("metadata") or "{}")
    except (TypeError,ValueError): meta={}
    if meta.get("candidate"):
        r["business_category"]=meta.get("business_category")
        r["ability_kind"]=meta.get("ability_kind")
        r["item_kind"]=meta.get("item_kind")
        r["candidate_asset_id"]=meta.get("asset_id")
        r["candidate_status"]=meta.get("candidate_status")
    return r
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
    r["detail"]=(one(c,f"SELECT * FROM {TYPES[r['entity_type']]} WHERE entity_id=?",(eid,)) if TYPES.get(r['entity_type']) else None) or {}
    r["detail"].pop("entity_id",None)
    r["aliases"]=[x["alias"] for x in rows(c,"SELECT alias FROM entity_aliases WHERE entity_id=? ORDER BY id",(eid,))]
    r["sources"]=rows(c,"SELECT source_id,evidence_type,confidence,notes FROM entity_sources WHERE entity_id=? ORDER BY id",(eid,))
    r["provenance"]=rows(c,"SELECT field_path,source_id,evidence_type,notes FROM field_provenance WHERE entity_id=? ORDER BY id",(eid,))
    r["relations"]=rows(c,"SELECT target_entity_id,relation_type,direction,metadata FROM entity_relations WHERE source_entity_id=? ORDER BY id",(eid,))
    r["revision_token"]=REVISION_EPOCH
    return _decorate_candidate_entity(r)
def record(c,eid,note):
    s=snapshot(c,eid)
    s.pop("revision_token",None)
    s["_snapshot_format"]=SNAPSHOT_FORMAT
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
    evidence_type:Literal["explicit","inferred","supplement"]="explicit"
    confidence:float|None=Field(None,ge=0,le=1)
    notes:str|None=None
class Provenance(BaseModel):
    model_config=ConfigDict(extra="forbid")
    field_path:str=Field(min_length=1,max_length=200)
    source_id:str
    evidence_type:Literal["explicit","inferred","supplement"]="explicit"
    notes:str|None=None
class Relation(BaseModel):
    model_config=ConfigDict(extra="forbid")
    target_entity_id:str
    relation_type:str=Field(min_length=1,max_length=60)
    direction:Literal["directed","bidirectional"]="directed"
    metadata:str="{}"
class Entry(BaseModel):
    model_config=ConfigDict(extra="forbid")
    id:str|None=Field(None,min_length=2,max_length=64,pattern=r"^[a-zA-Z0-9_-]+$")
    expected_version:int|None=Field(None,ge=1)
    expected_revision:str|None=None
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
    continuity_id:str|None=None
    identity_status:Literal["confirmed","candidate","legacy_unresolved"]|None=None
class Source(BaseModel):
    model_config=ConfigDict(extra="forbid")
    id:str|None=Field(None,pattern=r"^[a-zA-Z0-9_-]+$")
    source_type:Literal["canon","derived","fanmade","modified"]="canon"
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
    if p.entity_type not in ENTITY_TYPES or p.source_type not in SOURCE_TYPES or p.canon_status not in STATUS or not p.name.strip(): fail("资料类型、来源、状态或名称无效")
    fields=FIELDS.get(p.entity_type,[])
    if not set(p.detail)<=set(fields): fail("未知专属字段")
    d={}
    for k,v in p.detail.items():
        if v is None:
            d[k]=None; continue
        if v=="": continue
        if k.endswith("_json") or k=="extra_data": v=json_field(v,k)
        elif k in ("max_level","required_level","is_advanced"):
            if type(v) is not int or v<0 or (k=="is_advanced" and v not in (0,1)): fail("数值无效："+k)
        elif k=="durability":
            if type(v) not in (float,int) or not 0<=v<=1e100: fail("耐久无效")
        elif not isinstance(v,str): fail("文本字段无效："+k)
        if k in ("profession_id","parent_profession_id"):
            if entity(c,v)["entity_type"]!="profession" or v==eid: fail("职业关联无效")
        d[k]=v
    c.execute("UPDATE entities SET name=?,description=?,source_type=?,canon_status=? WHERE id=?",(p.name.strip(),p.description,p.source_type,p.canon_status,eid))
    t=TYPES.get(p.entity_type)
    # Update the one-to-one profile row in place. Deleting a profession row
    # cascades into profession_stages/growth/transitions, so profile edits and
    # history rollback must never use DELETE+INSERT for this table.
    if t:
        existing = c.execute(f"SELECT 1 FROM {t} WHERE entity_id=?", (eid,)).fetchone()
        if existing:
            if d:
                assignments = ",".join(f"{key}=?" for key in d)
                c.execute(f"UPDATE {t} SET {assignments} WHERE entity_id=?", [*d.values(), eid])
        else:
            insert(c,t,{"entity_id":eid,**d})
    if p.entity_type=="profession": check_profession_chain(c,eid)
    for t in ("entity_aliases","entity_sources","field_provenance"): c.execute(f"DELETE FROM {t} WHERE entity_id=?",(eid,))
    c.execute("DELETE FROM entity_relations WHERE source_entity_id=?",(eid,))
    for alias in dict.fromkeys(a.strip() for a in p.aliases if a.strip()): insert(c,"entity_aliases",{"entity_id":eid,"alias":alias})
    for s in p.sources: insert(c,"entity_sources",{"entity_id":eid,**s.model_dump()})
    for s in p.provenance:
        if not s.field_path.strip(): fail("字段路径不能为空")
        insert(c,"field_provenance",{"entity_id":eid,**s.model_dump()})
    for r in p.relations:
        if not r.relation_type.strip() or r.target_entity_id==eid or r.direction not in ("directed","bidirectional"): fail("关系无效")
        rd=r.model_dump();rd["metadata"]=json_field(rd["metadata"],"metadata")
        insert(c,"entity_relations",{"source_entity_id":eid,**rd})
def backup(label):
    with LOCK: return storage.make_backup(DB,BACKUPS,label).name
def auto_backup():
    with LOCK:
        if not any(datetime.now().timestamp()-p.stat().st_mtime<86400 for p in BACKUPS.glob("hms-auto-*.db")):
            backup("auto")
async def auto_loop():
    while True:
        await asyncio.sleep(3600)
        try: await asyncio.to_thread(auto_backup)
        except Exception:
            import logging
            logging.exception("Automatic backup failed")
@asynccontextmanager
async def lifespan(app):
    require_prepared_database(DATA, DATA_MODE)
    DATA.mkdir(parents=True,exist_ok=True);BACKUPS.mkdir(exist_ok=True)
    with storage.data_lock(DATA):
        require_prepared_database(DATA, DATA_MODE)
        with LOCK:
            storage.initialize(DB,BACKUPS,SCHEMA,TABLES,repair=repair_legacy,validate=check)
            with closing(connect()) as c:
                c.execute("PRAGMA journal_mode=WAL")
        auto_backup()
        task=asyncio.create_task(auto_loop())
        try: yield
        finally:
            task.cancel()
            try: await task
            except asyncio.CancelledError: pass
app=FastAPI(title="HMS Creative Engine",version=VERSION,lifespan=lifespan)
@app.exception_handler(storage.StorageError)
def storage_error(request,exc):
    if request.url.path.startswith("/api/v2/"):
        return JSONResponse({"code":400,"message":str(exc),"details":{}},400)
    return JSONResponse({"detail":str(exc)},400)
@app.exception_handler(HTTPException)
def http_error(request,exc):
    if request.url.path.startswith("/api/v2/"):
        detail=exc.detail
        message=detail if isinstance(detail,str) else "Schema 9 request rejected"
        return JSONResponse({"code":exc.status_code,"message":message,"details":{}},exc.status_code)
    return JSONResponse({"detail":exc.detail},exc.status_code,headers=exc.headers)
@app.exception_handler(RequestValidationError)
def request_validation_error(request,exc):
    if request.url.path.startswith("/api/v2/"):
        return JSONResponse({"code":422,"message":"Schema 9 request validation failed","details":{"errors":exc.errors()}},422)
    return JSONResponse({"detail":jsonable_encoder(exc.errors())},422)
CROSS_ORIGIN_ALLOWED = {("GET", "/api/health"), ("OPTIONS", "/api/health")}
@app.middleware("http")
async def local_only(request:Request,call_next):
    if request.headers.get("host","").split(":")[0] not in ("127.0.0.1","localhost","testserver"):
        return JSONResponse({"detail":"仅允许本机访问"},403)
    origin=request.headers.get("origin")
    port = getattr(request.app.state, "listen_port", 8000)
    cross_origin = False
    if origin:
        parsed_origin = urlparse(origin)
        if parsed_origin.scheme != "http" or parsed_origin.hostname not in ("127.0.0.1", "localhost"):
            return JSONResponse({"detail":"拒绝跨站请求"},403)
        cross_origin = parsed_origin.port != port
        if cross_origin and (request.method, request.url.path) not in CROSS_ORIGIN_ALLOWED:
            return JSONResponse({"detail":"拒绝跨环境业务请求"},403)
    if cross_origin and request.method == "OPTIONS":
        return Response(status_code=204, headers={
            "Access-Control-Allow-Origin": origin,
            "Access-Control-Allow-Methods": "GET, OPTIONS",
            "Vary": "Origin",
        })
    response = await call_next(request)
    if cross_origin:
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Vary"] = "Origin"
    return response
@app.exception_handler(sqlite3.IntegrityError)
def integrity(request,exc):
    if request.url.path.startswith("/api/v2/"):
        return JSONResponse({"code":409,"message":"数据冲突或关联对象不存在","details":{"error":str(exc)}},409)
    return JSONResponse({"detail":"数据冲突或关联对象不存在："+str(exc)},409)
@app.exception_handler(sqlite3.DatabaseError)
def db_error(request,exc):
    if request.url.path.startswith("/api/v2/"):
        return JSONResponse({"code":400,"message":"数据库操作失败","details":{"error":str(exc)}},400)
    return JSONResponse({"detail":"数据库操作失败："+str(exc)},400)
@app.get("/api/health")
def health():
    with transaction() as c:
        counts = {name: c.execute(f"SELECT count(*) FROM {name}").fetchone()[0] for name in ("entities", "source_references", "character_snapshots", "growth_events", "skills", "equipment")}
        counts.update({
            "profession_source_linked": c.execute("SELECT count(DISTINCT e.id) FROM entities e JOIN entity_sources s ON s.entity_id=e.id WHERE e.entity_type='profession'").fetchone()[0],
            "profession_source_pending": c.execute("SELECT count(*) FROM entities e LEFT JOIN entity_sources s ON s.entity_id=e.id WHERE e.entity_type='profession' AND s.entity_id IS NULL").fetchone()[0],
            "skill_source_linked": c.execute("SELECT count(DISTINCT e.id) FROM entities e JOIN entity_sources s ON s.entity_id=e.id WHERE e.entity_type='skill'").fetchone()[0],
            "equipment_source_linked": c.execute("SELECT count(DISTINCT e.id) FROM entities e JOIN entity_sources s ON s.entity_id=e.id WHERE e.entity_type='equipment'").fetchone()[0],
            "growth_events_with_source": c.execute("SELECT count(*) FROM growth_events WHERE source_id IS NOT NULL").fetchone()[0],
            "character_profession_instances": c.execute("SELECT count(*) FROM character_professions").fetchone()[0],
            "character_skill_instances": c.execute("SELECT count(*) FROM character_skill_instances").fetchone()[0],
            "character_equipment_instances": c.execute("SELECT count(*) FROM character_equipment_instances").fetchone()[0],
        })
        actual_schema = storage.version(c)
    return {"status":"ok","version":VERSION,"version_source":"VERSION","source_revision":SOURCE_REVISION,"source_dirty":SOURCE_DIRTY,"source_id":SOURCE_ID,"schema_version":actual_schema,"schema_supported":storage.SCHEMA_VERSION,"data_dir":str(DATA),"data_mode":DATA_MODE,"mode":runtime_environment(),"environment":runtime_environment(),"port":getattr(app.state,"listen_port",None),"counts":counts}

@app.get("/api/environment/entries")
def environment_entries_api():
    """Read-only: current environment and the fixed whitelist of launch entries."""
    current = runtime_environment()
    return {"current": current, "entries": [env_service.environment_entries()[k] for k in env_service.ENTRY_KEYS]}

class EnvironmentLaunch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    entry: Literal["formal","temp"]

@app.post("/api/environment/launch")
def environment_launch_api(request: EnvironmentLaunch):
    """Launch or locate a whitelisted environment entry. Only formal/temp allowed;
    the request never controls the script, path or arguments."""
    try:
        return env_service.launch_environment(request.entry, runtime_environment())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    except env_service.EnvironmentConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from None

@app.get("/api/pilot/preview")
def pilot_preview():
    """Read-only PILOT import preview stored beside the temporary data directory."""
    preview = Path(DATA).parent / "import_preview.json"
    if not preview.is_file():
        return {"available": False, "message": "暂无临时导入预览"}
    try:
        payload = json.loads(preview.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"available": False, "message": "临时导入预览文件无效"}
    return {"available": True, "preview": payload}
@app.get("/api/staging/preview")
def staging_preview(kind: str = "", disposition: str = "", q: str = "", batch: str = "", reason: str = "", page: int = 1, page_size: int = 50, sort: str = "conflict_first", issue_severity: str = "", issue_status: str = "", issue_batch: str = "", issue_page: int = 1, issue_page_size: int = 20):
    with transaction() as c:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='staging_assets'").fetchone():
            return {"available": False, "message": "当前数据库没有 Schema 002 staging 预览"}
        page=max(1, page); page_size=min(100, max(1, page_size)); offset=(page-1)*page_size
        base_where=[]; base_args=[]
        if kind: base_where.append("a.kind=?"); base_args.append(kind)
        if batch: base_where.append("a.unit=?"); base_args.append(batch)
        if q: base_where.append("(a.local_id LIKE ? OR a.asset_id LIKE ?)"); base_args.extend([f"%{q}%",f"%{q}%"])
        if reason: base_where.append("r.reason LIKE ?"); base_args.append(f"%{reason}%")
        where=list(base_where); args=list(base_args)
        if disposition: where.append("r.disposition=?"); args.append(disposition)
        clause=" WHERE "+" AND ".join(where) if where else ""
        latest="FROM staging_assets a LEFT JOIN staging_asset_revisions r ON r.asset_id=a.asset_id AND r.revision=(SELECT max(revision) FROM staging_asset_revisions WHERE asset_id=a.asset_id)"
        total=c.execute(f"SELECT count(*) {latest}{clause}", args).fetchone()[0]
        summary_clause=" WHERE "+" AND ".join(base_where) if base_where else ""
        status_counts={row["disposition"] or "unknown": row["count"] for row in c.execute(f"SELECT coalesce(r.disposition,'unknown') AS disposition,count(*) AS count {latest}{summary_clause} GROUP BY coalesce(r.disposition,'unknown')", base_args)}
        kind_counts={row["kind"] or "unknown": row["count"] for row in c.execute(f"SELECT coalesce(a.kind,'unknown') AS kind,count(*) AS count {latest}{summary_clause} GROUP BY coalesce(a.kind,'unknown') ORDER BY count DESC, kind", base_args)}
        conflict_filter=(summary_clause + " AND ") if summary_clause else " WHERE "
        conflict_rows=rows(c, f"SELECT coalesce(r.reason,'未提供原因') AS reason,count(*) AS count {latest}{conflict_filter}(a.kind='conflict' OR r.disposition IN ('conflict','needs_review')) GROUP BY coalesce(r.reason,'未提供原因') ORDER BY count DESC, reason LIMIT 20", base_args)
        conflict_count=sum(row["count"] for row in conflict_rows)
        order="CASE WHEN a.kind='conflict' OR r.disposition IN ('conflict','needs_review') THEN 0 ELSE 1 END, a.kind, a.local_id" if sort == "conflict_first" else "a.kind, a.local_id"
        query_args=args+[page_size, offset]
        assets=rows(c, f"SELECT a.asset_id,a.kind,a.local_id,a.unit,a.original_payload_json,r.revision,r.disposition,r.reason {latest}{clause} ORDER BY {order} LIMIT ? OFFSET ?", query_args)
        for asset in assets:
            raw=asset.pop("original_payload_json", None)
            try: asset["details"]=json.loads(raw) if raw else None
            except (TypeError, json.JSONDecodeError): asset["details"]=None
        batch_counts={row["batch"] or "unknown": row["count"] for row in c.execute(f"SELECT coalesce(a.unit,'unknown') AS batch,count(*) AS count {latest}{summary_clause} GROUP BY coalesce(a.unit,'unknown') ORDER BY count DESC, batch", base_args)}
        revision_count=c.execute(f"SELECT count(*) FROM staging_asset_revisions r JOIN staging_assets a ON a.asset_id=r.asset_id{summary_clause.replace('a.', 'a.')}", base_args).fetchone()[0]
        issue_count=0; issue_status_counts={}; issue_pages=0; issues=[]
        if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='staging_issues'").fetchone():
            issue_page=max(1,issue_page); issue_page_size=min(100000,max(1,issue_page_size)); issue_where=list(base_where); issue_args=list(base_args)
            if issue_batch: issue_where.append("a.unit=?"); issue_args.append(issue_batch)
            if issue_severity: issue_where.append("i.severity=?"); issue_args.append(issue_severity)
            issue_join="LEFT JOIN staging_issue_revisions ir ON ir.issue_id=i.id AND ir.revision=(SELECT max(revision) FROM staging_issue_revisions WHERE issue_id=i.id)" if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='staging_issue_revisions'").fetchone() else ""
            if issue_status: issue_where.append("coalesce(ir.status,'unknown')=?"); issue_args.append(issue_status)
            issue_clause=" WHERE "+" AND ".join(issue_where) if issue_where else ""
            issue_from=f"FROM staging_issues i JOIN staging_assets a ON a.asset_id=i.asset_id LEFT JOIN staging_asset_revisions r ON r.asset_id=a.asset_id AND r.revision=(SELECT max(revision) FROM staging_asset_revisions WHERE asset_id=a.asset_id) {issue_join}"
            issue_count=c.execute(f"SELECT count(*) {issue_from}{issue_clause}", issue_args).fetchone()[0]
            issue_status_counts={row["status"] or "unknown":row["count"] for row in c.execute(f"SELECT coalesce(ir.status,'unknown') AS status,count(*) AS count {issue_from}{' WHERE '+ ' AND '.join(base_where) if base_where else ''} GROUP BY coalesce(ir.status,'unknown')", base_args)}
            issue_pages=(issue_count+issue_page_size-1)//issue_page_size
            issues=rows(c, f"SELECT i.id,i.asset_id,i.issue_code,i.severity,i.created_at,i.details_json,coalesce(ir.status,'unknown') AS status {issue_from}{issue_clause} ORDER BY CASE i.severity WHEN 'blocking' THEN 0 WHEN 'warning' THEN 1 ELSE 2 END,i.created_at DESC LIMIT ? OFFSET ?", issue_args+[issue_page_size,(issue_page-1)*issue_page_size])
            for issue in issues:
                try: issue["details"]=json.loads(issue.pop("details_json"))
                except (TypeError, json.JSONDecodeError): issue["details"]=None
        return {"available":True,"schema_version":storage.version(c),"total":total,"page":page,"page_size":page_size,"pages":(total+page_size-1)//page_size,"sort":sort,"status_counts":status_counts,"kind_counts":kind_counts,"batch_counts":batch_counts,"conflict_count":conflict_count,"conflict_reasons":conflict_rows,"issues":issues,"issue_page":issue_page,"issue_page_size":issue_page_size,"issue_pages":issue_pages,"issue_status_counts":issue_status_counts,"audit_summary":{"read_only":True,"asset_count":total,"revision_count":revision_count,"issue_count":issue_count,"issue_exported_count":issue_count,"conflict_count":conflict_count},"items":assets}
@app.get("/api/staging/export")
def staging_export(kind: str = "", disposition: str = "", q: str = "", batch: str = "", reason: str = "", issue_severity: str = "", issue_status: str = "", issue_batch: str = "", format: str = "json"):
    with transaction() as c:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='staging_assets'").fetchone():
            return {"available": False, "message": "当前数据库没有 Schema 002 staging 预览"}
        where=[]; args=[]
        if kind: where.append("a.kind=?"); args.append(kind)
        if batch: where.append("a.unit=?"); args.append(batch)
        if q: where.append("(a.local_id LIKE ? OR a.asset_id LIKE ?)"); args.extend([f"%{q}%",f"%{q}%"])
        if reason: where.append("r.reason LIKE ?"); args.append(f"%{reason}%")
        if disposition: where.append("r.disposition=?"); args.append(disposition)
        clause=" WHERE "+" AND ".join(where) if where else ""
        latest="FROM staging_assets a LEFT JOIN staging_asset_revisions r ON r.asset_id=a.asset_id AND r.revision=(SELECT max(revision) FROM staging_asset_revisions WHERE asset_id=a.asset_id)"
        items=rows(c, f"SELECT a.asset_id,a.kind,a.local_id,a.unit,a.original_payload_json,r.revision,r.disposition,r.reason {latest}{clause} ORDER BY a.kind,a.local_id LIMIT 50000", args)
        for item in items:
            raw=item.pop("original_payload_json", None)
            try: item["details"]=json.loads(raw) if raw else None
            except (TypeError, json.JSONDecodeError): item["details"]=None
    issue_preview=staging_preview(kind=kind, disposition=disposition, q=q, batch=batch, reason=reason, issue_severity=issue_severity, issue_status=issue_status, issue_batch=issue_batch, issue_page=1, issue_page_size=100000)
    issue_items=list(issue_preview.get("issues",[]))
    payload={"available":True,"read_only":True,"filters":{"kind":kind,"disposition":disposition,"q":q,"batch":batch,"reason":reason,"issue_severity":issue_severity,"issue_status":issue_status,"issue_batch":issue_batch},"count":len(items),"issue_count":len(issue_items),"issue_exported_count":len(issue_items),"items":items,"issues":issue_items}
    if format.lower() != "csv": return payload
    output=io.StringIO(); writer=csv.writer(output); writer.writerow(["row_type","asset_id","kind","local_id","unit","revision","disposition","reason","issue_code","severity","status","details"])
    for item in items: writer.writerow(["asset",item.get("asset_id"),item.get("kind"),item.get("local_id"),item.get("unit"),item.get("revision"),item.get("disposition"),item.get("reason"),"","","",json.dumps(item.get("details"),ensure_ascii=False)])
    for issue in issue_items: writer.writerow(["issue",issue.get("asset_id"),"","","","","","",issue.get("issue_code"),issue.get("severity"),issue.get("status"),json.dumps(issue.get("details"),ensure_ascii=False)])
    return Response(content='\ufeff'+output.getvalue(), media_type="text/csv; charset=utf-8", headers={"Content-Disposition":"attachment; filename=schema002-staging-review.csv"})
@app.get("/api/staging/audit-report")
def staging_audit_report(kind: str = "", disposition: str = "", q: str = "", batch: str = "", reason: str = "", issue_severity: str = "", issue_status: str = "", issue_batch: str = ""):
    preview=staging_preview(kind=kind, disposition=disposition, q=q, batch=batch, reason=reason, issue_severity=issue_severity, issue_status=issue_status, issue_batch=issue_batch, page=1, page_size=100, issue_page=1, issue_page_size=100000)
    if not preview.get("available"): return preview
    return {"report_type":"schema002-staging-audit","read_only":True,"generated_at":now(),"filters":{"kind":kind,"disposition":disposition,"q":q,"batch":batch,"reason":reason,"issue_severity":issue_severity,"issue_status":issue_status,"issue_batch":issue_batch},"audit_summary":preview.get("audit_summary"),"status_counts":preview.get("status_counts",{}),"kind_counts":preview.get("kind_counts",{}),"batch_counts":preview.get("batch_counts",{}),"conflict_reasons":preview.get("conflict_reasons",[]),"issue_status_counts":preview.get("issue_status_counts",{}),"issues":preview.get("issues",[])}
@app.get("/api/entities")
def listing(q:str="",entity_type:str="",include_archived:bool=False,business_category:str=""):
    with transaction() as c:
        items=rows(c,"SELECT * FROM entities e WHERE (? OR e.status='active') AND (?='' OR e.entity_type=?) AND (?='' OR "+_ENTITY_BUSINESS_CATEGORY_EXPR+"=?) AND (?='' OR instr(e.name,?)>0 OR instr(coalesce(e.description,''),?)>0 OR EXISTS(SELECT 1 FROM entity_aliases a WHERE a.entity_id=e.id AND instr(a.alias,?)>0)) ORDER BY e.updated_at DESC",(include_archived,entity_type,entity_type,business_category,business_category,q,q,q,q))
        return [_decorate_candidate_entity(x) for x in items]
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
        if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='entity_context'").fetchone():
            c.execute("INSERT INTO entity_context(entity_id,continuity_id,identity_status,created_at) VALUES(?,?,?,?)", (eid,p.continuity_id or "cont_legacy_unresolved",p.identity_status or "legacy_unresolved",now()))
        return snapshot(c,eid)
@app.put("/api/entities/{eid}")
def update(eid:str,p:Entry):
    with transaction() as c:
        current=snapshot(c,eid)
        require_version(current,p.expected_version,p.expected_revision)
        if current["entity_type"]!=p.entity_type: fail("不能修改资料类型")
        # Missing properties are not requests to erase. Explicit null/empty is.
        patch=p.model_dump(exclude_unset=True,exclude={"id","expected_version","expected_revision"})
        merged={k:current[k] for k in ENTRY_FIELDS}
        merged.update(patch)
        if "detail" in patch: merged["detail"]={**current["detail"],**patch["detail"]}
        baseline(c,eid);apply(c,eid,Entry.model_validate(merged));bump(c,eid,"编辑")
        return snapshot(c,eid)
@app.delete("/api/entities/{eid}")
def archive(eid:str,expected_version:int|None=None,expected_revision:str|None=None):
    with transaction() as c:
        require_version(entity(c,eid),expected_version,expected_revision)
        baseline(c,eid);c.execute("UPDATE entities SET status='archived' WHERE id=?",(eid,));bump(c,eid,"归档")
        return {"ok":True}
@app.post("/api/entities/{eid}/unarchive")
def unarchive(eid:str,expected_version:int|None=None,expected_revision:str|None=None):
    with transaction() as c:
        require_version(entity(c,eid),expected_version,expected_revision)
        baseline(c,eid);c.execute("UPDATE entities SET status='active' WHERE id=?",(eid,));bump(c,eid,"取消归档")
        return snapshot(c,eid)
@app.get("/api/entities/{eid}/versions")
def versions(eid:str):
    with transaction() as c:
        entity(c,eid)
        return rows(c,"SELECT version_number,change_note,created_at,snapshot_json FROM entity_versions WHERE entity_id=? ORDER BY version_number DESC",(eid,))
@app.get("/api/entities/{eid}/rollback/{version}/preview")
def preview_rollback(eid:str,version:int):
    with transaction() as c:
        current=snapshot(c,eid)
        target,complete=rollback_target(c,current,version)
        changes={k:{"before":current.get(k),"after":target[k]} for k in (*ENTRY_FIELDS,"status") if current.get(k)!=target[k]}
        return {"expected_version":current["current_version"],"expected_revision":REVISION_EPOCH,"snapshot_complete":complete,"changes":changes}
@app.post("/api/entities/{eid}/rollback/{version}")
def rollback(eid:str,version:int,expected_version:int|None=None,expected_revision:str|None=None):
    with transaction() as c:
        current=snapshot(c,eid)
        require_version(current,expected_version,expected_revision)
        target,_=rollback_target(c,current,version)
        baseline(c,eid)
        apply(c,eid,Entry.model_validate({k:target[k] for k in ENTRY_FIELDS}))
        c.execute("UPDATE entities SET status=? WHERE id=?",(target["status"],eid))
        bump(c,eid,f"回滚至 v{version}")
        return snapshot(c,eid)
def require_profession(c, profession_id):
    if not c.execute("SELECT 1 FROM professions WHERE entity_id = ?", (profession_id,)).fetchone():
        fail("职业不存在", 404)


def attribute_payload(c, attribute_id):
    row = one(c, "SELECT * FROM attribute_definitions WHERE id = ?", (attribute_id,))
    if row is None:
        fail("属性定义不存在", 404)
    metadata = one(c, "SELECT * FROM attribute_definition_metadata WHERE attribute_id = ?", (attribute_id,)) or {}
    row.update({
        "description": metadata.get("description"),
        "original_labels": json.loads(metadata.get("original_labels_json", "[]")),
        "default_policy": metadata.get("default_policy", "no_default"),
        "visibility_group": metadata.get("visibility_group", "advanced" if row.get("is_advanced") else "basic"),
        "is_resource": bool(metadata.get("is_resource", 0)),
        "has_current_max": bool(metadata.get("has_current_max", 0)),
        "status": metadata.get("status", "active"),
    })
    if row["default_policy"] == "no_default":
        # Legacy SQL declared DEFAULT '0'; it must not become an implicit value.
        row["default_value"] = None
    row["is_advanced"] = bool(row["is_advanced"])
    row["sources"] = rows(c, "SELECT source_id,evidence_level,evidence_type,confidence,notes "
                              "FROM attribute_definition_sources WHERE attribute_id=? ORDER BY id",
                          (attribute_id,))
    return row


def save_attribute_sources(c, attribute_id, sources):
    c.execute("DELETE FROM attribute_definition_sources WHERE attribute_id=?", (attribute_id,))
    c.executemany(
        "INSERT INTO attribute_definition_sources "
        "(attribute_id,source_id,evidence_level,evidence_type,confidence,notes) VALUES (?,?,?,?,?,?)",
        ((attribute_id, item.source_id, item.evidence_level, item.evidence_type,
          item.confidence, item.notes) for item in sources),
    )


@app.get("/api/mechanics/attributes")
def list_mechanics_attributes(include_archived: bool = True):
    with transaction() as c:
        ids = [r["id"] for r in rows(c, "SELECT id FROM attribute_definitions ORDER BY display_order, key")]
        result = [attribute_payload(c, attribute_id) for attribute_id in ids]
        return result if include_archived else [r for r in result if r["status"] == "active"]


@app.post("/api/mechanics/attributes", status_code=201)
def create_mechanics_attribute(attribute: mechanics.Attribute):
    attribute_id = uid("attr")
    with transaction() as c:
        c.execute(
            "INSERT INTO attribute_definitions "
            "(id,key,name,category,data_type,unit,default_value,min_value,max_value,display_group,display_order,is_advanced) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (attribute_id, attribute.key, attribute.name, attribute.category, attribute.data_type,
             attribute.unit, attribute.default_value, attribute.min_value, attribute.max_value,
             attribute.display_group, attribute.display_order, int(attribute.is_advanced)),
        )
        c.execute(
            "INSERT INTO attribute_definition_metadata "
            "(attribute_id,description,original_labels_json,default_policy,visibility_group,is_resource,has_current_max,status) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (attribute_id, attribute.description, json.dumps(attribute.original_labels, ensure_ascii=False),
             attribute.default_policy, attribute.visibility_group, int(attribute.is_resource),
             int(attribute.has_current_max), attribute.status),
        )
        save_attribute_sources(c, attribute_id, attribute.sources)
        return attribute_payload(c, attribute_id)


@app.put("/api/mechanics/attributes/{attribute_id}")
def update_mechanics_attribute(attribute_id: str, attribute: mechanics.Attribute):
    with transaction() as c:
        current = attribute_payload(c, attribute_id)
        if current["key"] != attribute.key:
            used = c.execute(
                "SELECT 1 FROM profession_stage_growth WHERE attribute_id=? LIMIT 1", (attribute_id,)
            ).fetchone()
            if used:
                fail("属性已被职业成长引用，内部标识不可修改", 409)
        c.execute(
            "UPDATE attribute_definitions SET key=?,name=?,category=?,data_type=?,unit=?,default_value=?,"
            "min_value=?,max_value=?,display_group=?,display_order=?,is_advanced=? WHERE id=?",
            (attribute.key, attribute.name, attribute.category, attribute.data_type, attribute.unit,
             attribute.default_value, attribute.min_value, attribute.max_value, attribute.display_group,
             attribute.display_order, int(attribute.is_advanced), attribute_id),
        )
        c.execute(
            "INSERT INTO attribute_definition_metadata "
            "(attribute_id,description,original_labels_json,default_policy,visibility_group,is_resource,has_current_max,status) "
            "VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(attribute_id) DO UPDATE SET "
            "description=excluded.description,original_labels_json=excluded.original_labels_json,"
            "default_policy=excluded.default_policy,visibility_group=excluded.visibility_group,"
            "is_resource=excluded.is_resource,has_current_max=excluded.has_current_max,status=excluded.status",
            (attribute_id, attribute.description, json.dumps(attribute.original_labels, ensure_ascii=False),
             attribute.default_policy, attribute.visibility_group, int(attribute.is_resource),
             int(attribute.has_current_max), attribute.status),
        )
        save_attribute_sources(c, attribute_id, attribute.sources)
        return attribute_payload(c, attribute_id)


@app.post("/api/mechanics/attributes/{attribute_id}/archive")
def archive_mechanics_attribute(attribute_id: str):
    with transaction() as c:
        attribute_payload(c, attribute_id)
        c.execute(
            "INSERT INTO attribute_definition_metadata(attribute_id,status) VALUES (?,'archived') "
            "ON CONFLICT(attribute_id) DO UPDATE SET status='archived'", (attribute_id,),
        )
        return attribute_payload(c, attribute_id)


@app.get("/api/professions/{profession_id}/mechanics")
def get_profession_mechanics(profession_id: str):
    with transaction() as c:
        require_profession(c, profession_id)
        return mechanics.read(c, profession_id)


@app.put("/api/professions/{profession_id}/mechanics")
def put_profession_mechanics(profession_id: str, plan: mechanics.Plan):
    with transaction() as c:
        require_profession(c, profession_id)
        current = mechanics.read(c, profession_id)
        if plan.revision != current.revision:
            fail(f"职业成长配置已更新：当前 V{current.revision}，你的页面为 V{plan.revision}。请重新加载后再保存。", 409)
        mechanics.replace(c, profession_id, plan.model_copy(update={"route_graph": current.route_graph, "secondary_profile": current.secondary_profile}))
        return mechanics.read(c, profession_id)


@app.get("/api/professions/{profession_id}/route")
def get_profession_route(profession_id: str):
    with transaction() as c:
        require_profession(c, profession_id)
        plan = mechanics.read(c, profession_id)
        graph = plan.route_graph
        if graph is None:
            profession = entity(c, profession_id)
            graph = profession_routes.RouteGraph(
                system=profession["name"],
                nodes=[profession_routes.RouteNode(
                    id=stage.stage_key, name=stage.name, max_level=stage.max_level,
                    source_type="unknown", x=60+index%5*220, y=80+index//5*125,
                ) for index, stage in enumerate(plan.stages)],
                links=[profession_routes.RouteLink(
                    id=f"link_{index}", source=edge.from_stage, target=edge.to_stage,
                    kind="progression", condition=f"前置职阶达到 Lv.{edge.required_level}",
                ) for index, edge in enumerate(plan.transitions)],
            )
        return profession_routes.RouteDocument(revision=plan.revision, graph=graph)


def check_profession_route_sources(c, graph):
    for node in graph.nodes:
        if node.source_id and not one(c, "SELECT id FROM source_references WHERE id=?", (node.source_id,)):
            fail("路线职阶引用了不存在的来源")


@app.post("/api/professions/{profession_id}/route/preview")
def preview_profession_route(profession_id: str, route: profession_routes.RouteDocument):
    with transaction() as c:
        require_profession(c, profession_id)
        check_profession_route_sources(c, route.graph)
        return route


@app.put("/api/professions/{profession_id}/route")
def save_profession_route(profession_id: str, route: profession_routes.RouteDocument):
    with transaction() as c:
        c.execute("BEGIN IMMEDIATE")
        require_profession(c, profession_id)
        if entity(c, profession_id)["source_type"] == "canon":
            fail("原著职业路线保留为基准，请复制到创作职业后编辑", 409)
        plan = mechanics.read(c, profession_id)
        if plan.secondary_profile is not None:
            fail("副职业使用轻量编辑器", 409)
        if route.revision != plan.revision:
            fail("路线版本已更新，请刷新后重新编辑", 409)
        previous = {node.id: node for node in plan.route_graph.nodes} if plan.route_graph else {}
        timestamp = now()
        check_profession_route_sources(c, route.graph)
        for node in route.graph.nodes:
            original = previous.get(node.id)
            node.created_at = original.created_at if original else timestamp
            unchanged = original and node.model_dump(exclude={"created_at", "updated_at"}) == original.model_dump(
                exclude={"created_at", "updated_at"})
            node.updated_at = original.updated_at if unchanged else timestamp
        mechanics.replace(c, profession_id, plan.model_copy(update={"route_graph": route.graph, "secondary_profile": plan.secondary_profile}), change_note="保存职业路线")
        return profession_routes.RouteDocument(revision=plan.revision+1, graph=route.graph)


@app.post("/api/abilities/batch")
def save_abilities_batch(batch: ability_import.Batch):
    valid, results = ability_import.parse(batch)
    with transaction() as c:
        c.execute("BEGIN IMMEDIATE")
        seen = set()
        changes = []
        for index, record in valid:
            reason = None
            status = "new"
            if record.id in seen:
                reason = "批次内 ID 重复"
            seen.add(record.id)
            existing = one(c, "SELECT * FROM entities WHERE id=?", (record.id,))
            entity_type = "equipment" if record.kind == "equipment" else "skill"
            if existing:
                if existing["entity_type"] != entity_type or existing["status"] != "active":
                    reason = reason or "ID 已被其他实体占用"
                elif existing["name"] != record.name:
                    reason = reason or "同一 ID 名称不同"
                else:
                    status = "duplicate"
            if record.acquisition:
                character = one(c, "SELECT entity_type,status FROM entities WHERE id=?", (record.acquisition.character_id,))
                if not character or character["entity_type"] != "character" or character["status"] != "active":
                    reason = reason or "获取人物不存在或已归档"
                if record.acquisition.source_id and not one(c, "SELECT id FROM source_references WHERE id=?", (record.acquisition.source_id,)):
                    reason = reason or "获取来源不存在"
            if reason:
                results.append({"index":index,"id":record.id,"name":record.name,"status":"conflict","message":reason})
            else:
                results.append({"index":index,"id":record.id,"name":record.name,"status":status,
                                "kind":record.kind,"acquisition":record.acquisition.model_dump() if record.acquisition else None})
                if status != "duplicate": changes.append(record)
        results.sort(key=lambda row: row["index"])
        counts={key:sum(row["status"]==key for row in results) for key in ("new","update","duplicate","conflict","invalid")}
        committed=batch.commit and not (counts["conflict"] or counts["invalid"])
        if committed:
            for record in changes:
                entity_type="equipment" if record.kind=="equipment" else "skill"
                if not one(c,"SELECT id FROM entities WHERE id=?",(record.id,)):
                    timestamp=now()
                    insert(c,"entities",{"id":record.id,"name":record.name,"entity_type":entity_type,
                        "source_type":record.source_type,"canon_status":record.canon_status,
                        "created_at":timestamp,"updated_at":timestamp})
                    apply(c,record.id,Entry(id=record.id,name=record.name,entity_type=entity_type,
                        source_type=record.source_type,canon_status=record.canon_status,detail=record.detail))
                    globals()["record"](c,record.id,"批量能力定义导入")
                if record.acquisition:
                    command=character_growth.Command(kind=("equipment_acquired" if record.kind=="equipment" else "skill_acquired"),
                        chapter=record.acquisition.chapter,expected_growth_revision=character_growth.revision(c,record.acquisition.character_id),
                        expected_epoch=REVISION_EPOCH,source_id=record.acquisition.source_id,
                        evidence="获取方式："+record.acquisition.method+" · 生命周期："+record.acquisition.lifecycle+(" · 截止章节："+str(record.acquisition.expires_chapter) if record.acquisition.expires_chapter is not None else "")+(" · "+record.acquisition.evidence if record.acquisition.evidence else ""),definition_id=record.id,
                        level=record.acquisition.level,effect_ref=record.acquisition.effect_ref,
                        skill_kind="perk" if record.kind=="perk" else "skill")
                    character_growth.apply(c,record.acquisition.character_id,command,now())
        return {"counts":counts,"records":results,"committed":committed}
@app.get("/api/professions/{profession_id}/secondary")
def get_secondary_profession(profession_id: str):
    with transaction() as c:
        require_profession(c, profession_id)
        current = entity(c, profession_id)
        plan = mechanics.read(c, profession_id)
        return {"id": profession_id, "name": current["name"], "revision": plan.revision,
                "profile": plan.secondary_profile, "editable": (
                    current["source_type"] == "fanmade" and current["status"] == "active"
                    and plan.route_graph is None)}


def plan_secondary_batch(c, valid, results):
    counts = {}
    for _, record in valid:
        counts[record.id] = counts.get(record.id, 0) + 1
    changes = []
    for index, record in valid:
        current = one(c, "SELECT * FROM entities WHERE id=?", (record.id,))
        reason = None
        status = "new"
        if counts[record.id] > 1:
            reason = "批次内 ID 重复"
        elif current is not None:
            if current["entity_type"] != "profession" or current["source_type"] != "fanmade" or current["status"] != "active":
                reason = "ID 已被其他资料、原著或归档职业占用"
            else:
                saved = mechanics.read(c, record.id)
                if saved.route_graph is not None:
                    reason = "该职业已有主职业路线"
                elif current["name"] != record.name:
                    reason = "同一 ID 名称不同，请在职业档案中修改名称"
                elif saved.secondary_profile == record.profile:
                    status = "duplicate"
                elif saved.revision != record.revision:
                    reason = "版本已更新，请刷新后重新预览"
                else:
                    status = "update"
        elif record.revision != 0:
            reason = "新副职业的版本必须为 0"
        profile = record.profile
        if reason is None and profile.source_id and not one(c, "SELECT id FROM source_references WHERE id=?", (profile.source_id,)):
            reason = "来源不存在"
        if reason is None and profile.main_profession_id:
            parent = one(c, "SELECT entity_type,status FROM entities WHERE id=?", (profile.main_profession_id,))
            if (profile.main_profession_id == record.id or not parent
                    or parent["entity_type"] != "profession" or parent["status"] != "active"
                    or profile.main_profession_id in counts
                    or mechanics.read(c, profile.main_profession_id).secondary_profile is not None):
                reason = "关联主职业不存在、已归档或不是可关联的主职业"
        if reason is None and status == "update" and saved.secondary_profile is None and one(c, """
            SELECT 1 AS found FROM profession_mechanics_state s
            JOIN profession_mechanics_versions v ON v.profession_id=s.profession_id AND v.revision=s.revision
            WHERE json_extract(v.plan_json, '$.secondary_profile.main_profession_id') = ?""", (record.id,)):
            reason = "该职业已被副职业关联为主职业"
        if reason is None:
            changes.append((status, record))
        result = {"index": index, "id": record.id, "name": record.name,
                  "status": "conflict" if reason else status, "profile": profile.model_dump()}
        if reason:
            result["message"] = reason
        results.append(result)
    return changes


@app.post("/api/secondary-professions/batch")
def save_secondary_batch(batch: secondary_professions.Batch):
    valid, results = secondary_professions.parse(batch)
    with transaction() as c:
        c.execute("BEGIN IMMEDIATE" if batch.commit else "BEGIN")
        changes = plan_secondary_batch(c, valid, results)
        results.sort(key=lambda row: row["index"])
        counts = {key: sum(row["status"] == key for row in results)
                  for key in ("new", "update", "duplicate", "conflict", "invalid")}
        saved = batch.commit and not (counts["conflict"] or counts["invalid"])
        if saved:
            for status, candidate in changes:
                if status == "duplicate":
                    continue
                if status == "new":
                    timestamp = now()
                    insert(c, "entities", {"id": candidate.id, "name": candidate.name, "entity_type": "profession",
                                          "created_at": timestamp, "updated_at": timestamp})
                    apply(c, candidate.id, Entry(entity_type="profession", name=candidate.name))
                    record(c, candidate.id, "创建副职业")
                plan = mechanics.read(c, candidate.id)
                mechanics.replace(c, candidate.id, plan.model_copy(update={"secondary_profile": candidate.profile}),
                                  change_note="保存副职业配置")
        return {"counts": counts, "records": results, "committed": saved}


@app.get("/api/professions/{profession_id}/mechanics/history")
def get_profession_mechanics_history(profession_id: str):
    with transaction() as c:
        require_profession(c, profession_id)
        return mechanics.history(c, profession_id)


class MechanicsRestore(BaseModel):
    revision: int = Field(ge=1)
    expected_revision: int = Field(ge=0)


@app.post("/api/professions/{profession_id}/mechanics/restore")
def restore_profession_mechanics(profession_id: str, request: MechanicsRestore):
    with transaction() as c:
        require_profession(c, profession_id)
        current = mechanics.read(c, profession_id)
        if current.revision != request.expected_revision:
            fail(f"职业成长配置已更新：当前 V{current.revision}，请重新加载后再恢复。", 409)
        restored = mechanics.historical_plan(c, profession_id, request.revision)
        restored.revision = request.expected_revision
        restored.route_graph = current.route_graph
        restored.secondary_profile = current.secondary_profile
        mechanics.replace(c, profession_id, restored, change_note=f"恢复至成长配置 V{request.revision}")
        return mechanics.read(c, profession_id)


@app.post("/api/professions/{profession_id}/mechanics/preview")
def preview_profession_mechanics(profession_id: str, request: mechanics.Preview):
    with transaction() as c:
        require_profession(c, profession_id)
        plan = request.plan or mechanics.read(c, profession_id)
        if request.plan is not None:
            mechanics.validate(plan)
        return mechanics.preview(plan, request.path)


@app.get("/api/sources")
def sources():
    with transaction() as c:
        return [canon_import.source_view(row) for row in
                rows(c, "SELECT * FROM source_references ORDER BY chapter_number,title")]
@app.post("/api/sources")
def create_source(p:Source):
    with transaction() as c:
        if not p.title.strip(): fail("来源名称不能为空")
        d=p.model_dump();d["id"]=d["id"] or uid("source");d["created_at"]=now()
        insert(c,"source_references",d);return d
@app.get("/api/professions/{profession_id}/mechanics/history/{revision}")
def get_historical_mechanics_plan(profession_id: str, revision: int):
    with transaction() as c:
        require_profession(c, profession_id)
        plan = mechanics.historical_plan(c, profession_id, revision)
        return plan.model_copy(update={"revision": revision})


def require_character(c, eid):
    if entity(c, eid)["entity_type"] != "character":
        fail("资料不是人物", 404)

_BLOCKED_CANDIDATE_STATUSES = ("rejected", "duplicate", "unsupported")
def candidate_entity_blocked(c, eid):
    try:
        r = one(c, "SELECT metadata FROM entities WHERE id=?", (eid,))
    except Exception:
        return False
    if not r:
        return False
    try:
        meta = json.loads(r["metadata"] or "{}")
    except (TypeError, ValueError):
        meta = {}
    return isinstance(meta, dict) and meta.get("candidate_status") in _BLOCKED_CANDIDATE_STATUSES


def snapshot_values(c, snapshot_id):
    return rows(c, "SELECT * FROM snapshot_attribute_values WHERE snapshot_id = ? ORDER BY attribute_id",
                (snapshot_id,))


@app.get("/api/characters/{eid}/snapshots")
def list_character_snapshots(eid: str):
    with transaction() as c:
        require_character(c, eid)
        if candidate_entity_blocked(c, eid):
            return []
        return rows(c, "SELECT * FROM character_snapshots WHERE character_id = ? ORDER BY chapter DESC, created_at DESC",
                    (eid,))

@app.get("/api/characters/{eid}/timeline")
def character_timeline(eid: str):
    """Return immutable snapshots and growth events in chapter order for the character panel."""
    with transaction() as c:
        require_character(c, eid)
        if candidate_entity_blocked(c, eid):
            return {"character_id": eid, "snapshots": [], "growth_events": []}
        snapshots = rows(c, "SELECT id, chapter, name, source_id, evidence, created_at FROM character_snapshots WHERE character_id=? ORDER BY chapter, created_at, id", (eid,))
        events = rows(c, "SELECT id, revision, kind, chapter, source_id, evidence, before_json, after_json, created_at FROM growth_events WHERE character_id=? ORDER BY chapter, revision, id", (eid,))
        return {"character_id": eid, "snapshots": snapshots, "growth_events": events}

@app.get("/api/characters/{eid}/simulation-capabilities")
def simulation_capabilities(eid: str):
    with transaction() as c:
        require_character(c, eid)
        instances = {"professions": c.execute("SELECT count(*) FROM character_professions WHERE character_id=?", (eid,)).fetchone()[0], "skills": c.execute("SELECT count(*) FROM character_skill_instances WHERE character_id=?", (eid,)).fetchone()[0], "equipment": c.execute("SELECT count(*) FROM character_equipment_instances WHERE character_id=?", (eid,)).fetchone()[0]}
        return {"character_id": eid, "safe": ["chapter_snapshot_reading", "declared_effect_preview", "rule_version_growth", "calculation_trace"], "blocked": ["battle_result_simulation", "automatic_rule_completion", "ownership_inference"], "reasons": ["人物拥有实例未由交付包提供" if not any(instances.values()) else "部分人物拥有实例缺少完整规则", "快照是原著记录，不是模拟结果", "未知字段保持未知，不转换为0"], "instances": instances}


@app.get("/api/characters/{eid}/snapshots/{snapshot_id}")
def get_character_snapshot(eid: str, snapshot_id: str):
    with transaction() as c:
        require_character(c, eid)
        saved = one(c, "SELECT * FROM character_snapshots WHERE character_id = ? AND id = ?", (eid, snapshot_id))
        if saved is None:
            fail("快照不存在", 404)
        context = one(c, "SELECT * FROM character_snapshot_context WHERE snapshot_id = ?", (snapshot_id,))
        growth = json.loads(context["state_json"]) if context else None
        if isinstance(growth, dict) and "canon" in growth:
            try:
                growth["canon"] = canon_import.candidate_view(canon_import.Candidate.model_validate(growth["canon"]))
            except ValidationError:
                pass  # Preserve historical context outside the current candidate format.
        return {**saved, "attributes": snapshot_values(c, snapshot_id), "growth_context": growth}


def persist_character_snapshot(c, eid, request, captured_context=None):
    if len({value.attribute_id for value in request.attributes}) != len(request.attributes):
        fail("快照属性重复")
    snapshot_id = uid("snapshot")
    fields = request.model_dump(exclude={"attributes", "expected_version", "expected_revision"})
    insert(c, "character_snapshots", dict(fields, id=snapshot_id, character_id=eid, created_at=now()))
    for value in request.attributes:
        insert(c, "snapshot_attribute_values", dict(value.model_dump(), snapshot_id=snapshot_id))
    state = character_growth.list_state(c, eid)
    # Capture current instances for new snapshots and preserve historical context when copying.
    context = ({name: state[name] for name in ("professions", "skills", "equipment")}
               if captured_context is None else json.loads(captured_context["state_json"]))
    insert(c, "character_snapshot_context", {
        "snapshot_id": snapshot_id, "growth_revision": state["revision"] if captured_context is None else captured_context["growth_revision"],
        "state_json": json.dumps(context, ensure_ascii=False, allow_nan=False),
    })
    return {**fields, "id": snapshot_id, "character_id": eid,
            "attributes": snapshot_values(c, snapshot_id), "growth_context": context}


@app.post("/api/canon/import")
def import_canon(batch: canon_import.Batch, commit: bool = False):
    if commit and runtime_environment() != "temp":
        fail("正式环境禁止执行原著资料导入", 403)
    with transaction() as c:
        c.execute("BEGIN IMMEDIATE" if commit else "BEGIN")
        report, candidates = canon_import.plan(c, batch)
        report["committed"] = False
        if not commit or report["counts"]["conflict"] or report["counts"]["invalid"]:
            return report
        for item in candidates:
            persist_canon_candidate(c, item)
        check(c)
        report["committed"] = True
        return report


def persist_canon_candidate(c, item):
    source = canon_import.source_fields(item.source)
    if not one(c, "SELECT id FROM source_references WHERE id=?", (source["id"],)):
        insert(c, "source_references", {**source, "created_at": now()})
    identities = [(item.character_id, item.original_name, "character")]
    identities.extend((job.id, job.original_name, "profession") for job in item.professions)
    for eid, name, kind in identities:
        if one(c, "SELECT id FROM entities WHERE id=?", (eid,)):
            continue
        entry = Entry(entity_type=kind, name=name, source_type=source["source_type"],
                      sources=[SourceLink(source_id=item.source.id,
                                          evidence_type="explicit" if item.source.confirmed_fact else "supplement")])
        insert(c, "entities", {"id": eid, "name": name, "entity_type": kind,
                               "source_type": source["source_type"], "created_at": now(), "updated_at": now()})
        apply(c, eid, entry)
        record(c, eid, "原著候选资料导入")

    values = []
    for observation in item.snapshot.attributes:
        key = observation.attribute_id
        attribute = one(c, "SELECT id FROM attribute_definitions WHERE key=?", (key,))
        if attribute is None:
            aid = uid("attribute")
            insert(c, "attribute_definitions", {"id": aid, "key": key,
                   "name": observation.original_name, "category": observation.kind, "default_value": None})
            insert(c, "attribute_definition_metadata", {"attribute_id": aid,
                   "original_labels_json": json.dumps([observation.original_name], ensure_ascii=False),
                   "is_resource": int(observation.kind == "resource"),
                   "has_current_max": int(observation.kind == "resource")})
            attribute = {"id": aid}
        values.append(character_snapshots.AttributeValue.model_validate({
            **observation.model_dump(exclude={"original_name", "kind", "formula_status"}),
            "attribute_id": attribute["id"], "source_id": item.source.id,
        }))
    snapshot = character_snapshots.Snapshot.model_validate({
        **item.snapshot.model_dump(exclude={"attributes"}),
        "source_id": item.source.id, "evidence": item.source.grade, "attributes": values,
    })
    context = {"professions": [], "skills": [], "equipment": [], "canon": item.model_dump(mode="json")}
    persist_character_snapshot(c, item.character_id, snapshot,
                               {"growth_revision": 0, "state_json": json.dumps(context, ensure_ascii=False)})


@app.post("/api/characters/{eid}/snapshots", status_code=201)
def create_character_snapshot(eid: str, request: character_snapshots.CreateSnapshot):
    with transaction() as c:
        require_character(c, eid)
        require_version(entity(c, eid), request.expected_version, request.expected_revision)
        return persist_character_snapshot(c, eid, request)


@app.post("/api/characters/{eid}/snapshots/{snapshot_id}/copy", status_code=201)
def copy_character_snapshot(eid: str, snapshot_id: str, request: character_snapshots.CopySnapshot):
    with transaction() as c:
        require_character(c, eid)
        require_version(entity(c, eid), request.expected_version, request.expected_revision)
        saved = one(c, "SELECT * FROM character_snapshots WHERE character_id=? AND id=?", (eid, snapshot_id))
        if saved is None:
            fail("快照不存在", 404)
        context = one(c, "SELECT * FROM character_snapshot_context WHERE snapshot_id=?", (snapshot_id,))
        values = snapshot_values(c, snapshot_id)
        fields = {key: saved[key] for key in character_snapshots.Snapshot.model_fields if key in saved}
        fields.update(name=request.name, chapter=request.chapter,
                      attributes=[{k: v for k, v in value.items() if k != "snapshot_id"} for value in values])
        copy = character_snapshots.Snapshot.model_validate(fields)
        if context is None:
            context = {"state_json": "null", "growth_revision": 0}
        return persist_character_snapshot(c, eid, copy, context)


@app.post("/api/growth-events/batch")
def save_growth_batch(batch: growth_import.Batch):
    valid, results = growth_import.parse(batch)
    with transaction() as c:
        c.execute("BEGIN IMMEDIATE")
        revisions = {}; changes=[]
        for index, record in valid:
            reason=None
            if not one(c,"SELECT id FROM entities WHERE id=? AND entity_type='character' AND status='active'",(record.character_id,)): reason="人物不存在或已归档"
            if record.source_id and not one(c,"SELECT id FROM source_references WHERE id=?",(record.source_id,)): reason=reason or "来源不存在"
            current=revisions.get(record.character_id, character_growth.revision(c,record.character_id) if reason is None else 0)
            if reason is None: revisions[record.character_id]=current+1;changes.append((record,current))
            results.append({"index":index,"status":"conflict" if reason else "new","character_id":record.character_id,"kind":record.kind,**({"message":reason} if reason else {})})
        results.sort(key=lambda row:row["index"]);counts={key:sum(row["status"]==key for row in results) for key in ("new","update","duplicate","conflict","invalid")};committed=batch.commit and not (counts["conflict"] or counts["invalid"])
        if committed:
            for record,current in changes: character_growth.apply(c,record.character_id,character_growth.Command(**{key:value for key,value in record.model_dump().items() if key != "character_id"},expected_growth_revision=current,expected_epoch=REVISION_EPOCH),now())
        return {"counts":counts,"records":results,"committed":committed}


@app.get("/api/characters/{eid}/state")
def get_character_state(eid: str, chapter: int):
    with transaction() as c:
        require_character(c, eid)
        return character_state.state_at(c, eid, chapter)


@app.get("/api/characters/{eid}/growth")
def get_character_growth(eid: str):
    with transaction() as c:
        require_character(c, eid)
        return dict(character_growth.list_state(c, eid), epoch=REVISION_EPOCH)


@app.post("/api/characters/{eid}/growth", status_code=201)
def append_character_growth(eid: str, command: character_growth.Command):
    with transaction() as c:
        c.execute("BEGIN IMMEDIATE")
        require_character(c, eid)
        if entity(c, eid)["status"] != "active":
            fail("已归档人物不能记录成长", 409)
        if command.expected_epoch != REVISION_EPOCH or command.expected_growth_revision != character_growth.revision(c, eid):
            fail("人物成长已变更，请刷新", 409)
        character_growth.apply(c, eid, command, now())
        return dict(character_growth.list_state(c, eid), epoch=REVISION_EPOCH)


@app.post("/api/characters/{eid}/calculate")
def calculate_character(eid: str, request: character_calculation.Calculation):
    with transaction() as c:
        require_character(c, eid)
        return character_calculation.calculate(c, eid, request)


@app.get("/api/export")
def export():
    with transaction() as c: return {"format":"hms-foundation","version":7,"tables":{t:rows(c,f"SELECT * FROM {t}") for t in TABLES}}
ENTRY_FIELDS = ("entity_type","name","description","source_type","canon_status","detail","aliases","sources","provenance","relations")
def require_version(current,expected,revision):
    if expected is None or revision is None: fail("缺少当前资料版本，请刷新后重试",409)
    if revision!=REVISION_EPOCH: fail("数据库已恢复、导入或重启，请刷新后重试",409)
    if expected!=current["current_version"]: fail("资料已经被其他操作修改，请刷新后重试",409)
def check_profession_chain(c,eid):
    seen=set()
    while eid is not None:
        if eid in seen: fail("职业进阶关系存在循环："+eid,409)
        seen.add(eid)
        r=one(c,"SELECT parent_profession_id FROM professions WHERE entity_id=?",(eid,))
        if r is None: fail("职业引用缺少目标档案："+eid,409)
        eid=r["parent_profession_id"]
def read_snapshot(raw,eid,kind,number):
    try: s=json.loads(raw,parse_constant=lambda x: (_ for _ in ()).throw(ValueError(x)))
    except (ValueError,TypeError): fail("无效版本快照："+eid)
    if not isinstance(s,dict) or not s: fail("无效版本快照："+eid)
    if "id" in s and s["id"]!=eid: fail("快照人物/资料 ID 不匹配："+eid)
    if "entity_type" in s and s["entity_type"]!=kind: fail("快照资料类型不匹配："+eid)
    if "current_version" in s and s["current_version"]!=number: fail("快照版本号不匹配："+eid)
    if "status" in s and s["status"] not in ("active","archived"): fail("快照状态无效："+eid)
    if "source_type" in s and (not isinstance(s["source_type"],str) or s["source_type"] not in SOURCE_TYPES): fail("快照来源无效："+eid)
    if "canon_status" in s and (not isinstance(s["canon_status"],str) or s["canon_status"] not in STATUS): fail("快照核实状态无效："+eid)
    if "name" in s and (not isinstance(s["name"],str) or not s["name"].strip()): fail("快照名称无效："+eid)
    if "description" in s and s["description"] is not None and not isinstance(s["description"],str): fail("快照简介无效："+eid)
    if "detail" in s and (not isinstance(s["detail"],dict) or not set(s["detail"])<=set(FIELDS[kind])): fail("快照专属字段无效："+eid)
    for key in ("aliases","sources","provenance","relations"):
        if key in s and not isinstance(s[key],list): fail("快照列表字段无效："+eid)
    for key,value in s.get("detail",{}).items():
        if value is None: continue
        if key.endswith("_json") or key=="extra_data": json_field(value,key)
        elif key in ("max_level","required_level","is_advanced"):
            if type(value) is not int or value<0 or key=="is_advanced" and value not in (0,1): fail("快照数值无效："+eid+"/"+key)
        elif key=="durability":
            if type(value) not in (int,float) or not 0<=value<=1e100: fail("快照耐久无效："+eid)
        elif not isinstance(value,str): fail("快照字段类型无效："+eid+"/"+key)
    marker=s.get("_snapshot_format")
    if "_snapshot_format" in s and (type(marker) is not int or marker!=SNAPSHOT_FORMAT): fail("未知快照格式："+eid)
    if marker==SNAPSHOT_FORMAT:
        if not set((*ENTRY_FIELDS,"id","status","current_version"))<=set(s) or set(s["detail"])!=set(FIELDS[kind]): fail("完整快照缺少字段："+eid)
    # Validate the shape of all present values, even for a partial legacy snapshot.
    from pydantic import ValidationError
    try:
        Entry.model_validate({**{"entity_type":kind,"name":"legacy"},**{k:s[k] for k in ENTRY_FIELDS if k in s}})
    except ValidationError: fail("快照内容不合法："+eid)
    return s,marker==SNAPSHOT_FORMAT
def rollback_target(c,current,version):
    old=one(c,"SELECT snapshot_json FROM entity_versions WHERE entity_id=? AND version_number=?",(current["id"],version))
    if not old: fail("版本不存在",404)
    s,complete=read_snapshot(old["snapshot_json"],current["id"],current["entity_type"],version)
    target={k:s.get(k,current[k]) for k in (*ENTRY_FIELDS,"status")}
    # Explicit empty list clears links; absent keys preserve them. Partial detail
    # merges individual fields. Complete snapshots have every detail field.
    if not complete and "detail" in s: target["detail"]={**current["detail"],**s["detail"]}
    return target,complete
def repair_legacy(c):
    # Backfill v6 metadata for legacy attribute definitions without inferring
    # that the historical SQL DEFAULT '0' was an intentional character value.
    c.execute(
        """INSERT OR IGNORE INTO attribute_definition_metadata(attribute_id,default_policy,status)
           SELECT id,'no_default','active' FROM attribute_definitions"""
    )
    for r in rows(c,"SELECT * FROM entities"):
        if r["entity_type"] not in TYPES: fail("未知资料类型："+str(r["id"]))
        if not isinstance(r["current_version"],int) or r["current_version"]<1: fail("当前版本号无效："+str(r["id"]))
        eid=r["id"];t=TYPES[r["entity_type"]]
        if not one(c,f"SELECT entity_id FROM {t} WHERE entity_id=?",(eid,)):
            insert(c,t,{"entity_id":eid})
        newest=c.execute("SELECT max(version_number) FROM entity_versions WHERE entity_id=?",(eid,)).fetchone()[0]
        if newest is not None and newest>r["current_version"]: fail("历史版本超过当前版本："+eid)
        baseline(c,eid)
def check(c):
    storage.structural_check(c)
    mechanics.validate_database(c)
    character_snapshots.validate_database(c)
    character_growth.validate_database(c)
    entries={r["id"]:r for r in rows(c,"SELECT * FROM entities")}
    for r in rows(c,"SELECT * FROM source_references"):
        if not isinstance(r["id"],str) or not r["id"].strip() or r["source_type"] not in SOURCE_TYPES or not isinstance(r["title"],str) or not r["title"].strip(): fail("来源档案无效")
        if r["chapter_number"] is not None and (type(r["chapter_number"]) is not int or r["chapter_number"]<0): fail("来源章节无效")
        storage.timestamp(r["created_at"])
    for eid,r in entries.items():
        if not isinstance(eid,str) or not eid.strip() or r["entity_type"] not in TYPES or r["source_type"] not in SOURCE_TYPES or r["canon_status"] not in STATUS or r["status"] not in ("active","archived") or not isinstance(r["name"],str) or not r["name"].strip(): fail("无效实体数据："+str(eid))
        if type(r["current_version"]) is not int or r["current_version"]<1: fail("当前版本号无效："+eid)
        storage.timestamp(r["created_at"]);storage.timestamp(r["updated_at"])
        json_field(r["metadata"],"metadata")
        if not one(c,f"SELECT entity_id FROM {TYPES[r['entity_type']]} WHERE entity_id=?",(eid,)): fail("缺少专属档案："+eid)
        max_v=c.execute("SELECT max(version_number) FROM entity_versions WHERE entity_id=?",(eid,)).fetchone()[0]
        if max_v!=r["current_version"]: fail("历史版本与当前版本不一致："+eid)
    for kind,t in TYPES.items():
        for r in rows(c,f"SELECT * FROM {t}"):
            eid=r["entity_id"]
            if eid not in entries or entries[eid]["entity_type"]!=kind: fail("专属资料类型不匹配："+eid)
            for k,v in r.items():
                if v is None: continue
                if k.endswith("_json") or k=="extra_data": json_field(v,k)
                elif k in ("max_level","required_level","is_advanced"):
                    if type(v) is not int or v<0 or k=="is_advanced" and v not in (0,1): fail("数值无效："+eid+"/"+k)
                elif k=="durability":
                    if type(v) not in (int,float) or not 0<=v<=1e100: fail("耐久无效："+eid)
                elif not isinstance(v,str): fail("字段类型无效："+eid+"/"+k)
                if k in ("profession_id","parent_profession_id") and (v==eid or v not in entries or entries[v]["entity_type"]!="profession"): fail("无效职业引用："+eid+"/"+k)
            if kind=="profession": check_profession_chain(c,eid)
    for r in rows(c,"SELECT * FROM entity_versions"):
        if type(r["version_number"]) is not int or r["version_number"]<1: fail("历史版本号无效")
        read_snapshot(r["snapshot_json"],r["entity_id"],entries[r["entity_id"]]["entity_type"],r["version_number"])
        storage.timestamp(r["created_at"])
    for r in rows(c,"SELECT * FROM entity_aliases"):
        if not isinstance(r["alias"],str) or not r["alias"].strip(): fail("别名无效")
    for t in ("entity_sources","field_provenance"):
        for r in rows(c,f"SELECT * FROM {t}"):
            if r["evidence_type"] not in ("explicit","inferred","supplement"): fail("证据类型无效")
            if t=="entity_sources" and r["confidence"] is not None and (type(r["confidence"]) not in (int,float) or not 0<=r["confidence"]<=1): fail("可信度无效")
            if t=="field_provenance" and (not isinstance(r["field_path"],str) or not r["field_path"].strip()): fail("字段出处路径无效")
    rules={r["id"]:r for r in rows(c,"SELECT * FROM rule_sets")}
    for rid,r in rules.items():
        if not rid or not r["name"] or r["is_default"] not in (0,1,None): fail("规则集档案无效")
        seen=set();next_id=rid
        while next_id is not None:
            if next_id in seen or next_id not in rules: fail("规则集继承无效："+rid)
            seen.add(next_id);next_id=rules[next_id]["base_rule_set_id"]
    for r in rows(c,"SELECT * FROM attribute_definitions"):
        if not r["id"] or not r["key"] or not r["name"] or r["is_advanced"] not in (0,1,None): fail("属性定义档案无效")
        if r["category"] not in ("base","derived","resource","special","basic"): fail("属性分类无效")
        if r["data_type"] not in ("integer","decimal","number","boolean","enum","text"): fail("属性数据类型无效")
        lo,hi=r["min_value"],r["max_value"]
        if any(v is not None and (type(v) not in (int,float) or not -1e100<=v<=1e100) for v in (lo,hi)) or (lo is not None and hi is not None and lo>hi): fail("属性范围无效")
    for r in rows(c,"SELECT * FROM attribute_definition_metadata"):
        if r["default_policy"] not in ("no_default","explicit_zero","configured_default"): fail("属性默认值策略无效")
        if r["visibility_group"] not in ("basic","advanced","hidden","debug"): fail("属性显示分组无效")
        if r["is_resource"] not in (0,1) or r["has_current_max"] not in (0,1): fail("属性资源标记无效")
        if r["has_current_max"] and not r["is_resource"]: fail("非资源属性不能配置当前值/上限")
        if r["status"] not in ("active","archived"): fail("属性状态无效")
        definition=one(c,"SELECT data_type,default_value FROM attribute_definitions WHERE id=?",(r["attribute_id"],))
        if r["default_policy"]=="explicit_zero" and (definition["data_type"] not in ("integer","decimal","number") or definition["default_value"] not in ("0","0.0",0,0.0)):
            fail("明确为零的属性默认值无效")
        if r["default_policy"]=="configured_default" and definition["default_value"] is None:
            fail("配置默认值策略缺少默认值")
        labels=json.loads(json_field(r["original_labels_json"],"属性原著别名"))
        if not isinstance(labels,list) or any(not isinstance(x,str) or not x.strip() for x in labels): fail("属性原著别名无效")
    for r in rows(c,"SELECT * FROM attribute_definition_sources"):
        if r["evidence_level"] not in ("A","B","C","D","E"): fail("属性证据等级无效")
        if r["evidence_type"] not in ("explicit","inferred","supplement"): fail("属性证据类型无效")
        if r["confidence"] is not None and not 0 <= r["confidence"] <= 1: fail("属性证据可信度无效")
    for r in rows(c,"SELECT * FROM entity_relations"):
        if r["source_entity_id"]==r["target_entity_id"] or r["direction"] not in ("directed","bidirectional") or not isinstance(r["relation_type"],str) or not r["relation_type"].strip(): fail("关系无效")
        json_field(r["metadata"],"relation metadata")
@app.post("/api/import")
def import_data(payload:dict,confirm:bool=False):
    global REVISION_EPOCH
    if not confirm: fail("需要确认整库替换")
    exchange_version = payload.get("version")
    with transaction() as current_db:
        current_schema_version = storage.version(current_db)
    if current_schema_version == storage.SCHEMA9_VERSION and exchange_version in (2, 3, 4, 5, 6, 7):
        fail("Schema 9 databases reject legacy imports that would downgrade to Schema 8", 409)
    if payload.get("format") != "hms-foundation" or exchange_version not in (2, 3, 4, 5, 6, 7):
        fail("不支持的导出文件格式")
    tables = payload.get("tables")
    if not isinstance(tables, dict):
        fail("缺少导入表")
    if exchange_version <= 6:
        if set(tables) & set(storage.V8_TABLES):
            fail("旧版交换格式不能包含人物成长表")
        tables = {**tables, **dict.fromkeys(storage.V8_TABLES, [])}
    if exchange_version <= 5:
        if set(tables) & set(storage.V7_TABLES):
            fail("旧版交换格式不能包含人物快照表")
        tables = {**tables, **dict.fromkeys(storage.V7_TABLES, [])}
    expected_v2 = set(TABLES) - set(storage.V4_TABLES) - set(storage.V5_TABLES) - set(storage.V6_TABLES)
    expected_v3 = set(TABLES) - set(storage.V5_TABLES) - set(storage.V6_TABLES)
    expected_v4 = set(TABLES) - set(storage.V6_TABLES)
    if exchange_version == 2:
        if set(tables) != expected_v2:
            fail("旧版导入表集合不匹配")
        tables = {**tables, **dict.fromkeys(storage.V4_TABLES + storage.V5_TABLES + storage.V6_TABLES, [])}
    elif exchange_version == 3:
        if set(tables) != expected_v3:
            fail("旧版导入表集合不匹配")
        tables = {**tables, **dict.fromkeys(storage.V5_TABLES + storage.V6_TABLES, [])}
    elif exchange_version == 4:
        if set(tables) != expected_v4:
            fail("旧版导入表集合不匹配")
        tables = {**tables, **dict.fromkeys(storage.V6_TABLES, [])}
    elif set(tables) != set(TABLES):
        fail("导入表集合不匹配")
    with LOCK:
        saved=storage.stage_replace(DB,BACKUPS,SCHEMA,TABLES,payload=tables,repair=repair_legacy,validate=check,label="pre-import")
        REVISION_EPOCH=uuid.uuid4().hex
        return {"ok":True,"safety_backup":saved.name}
@app.get("/api/backups")
def list_backups():
    with LOCK: return [{"name":p.name,"size":p.stat().st_size,"modified":datetime.fromtimestamp(p.stat().st_mtime,timezone.utc).isoformat()} for p in sorted(BACKUPS.glob("*.db"),key=lambda p:p.stat().st_mtime,reverse=True)]
@app.post("/api/backups")
def create_backup(): return {"name":backup("manual")}
@app.post("/api/backups/restore/{name}")
def restore(name:str):
    global REVISION_EPOCH
    if Path(name).name!=name or not name.endswith(".db"): fail("非法备份名称")
    path=BACKUPS/name
    if not path.is_file() or path.is_symlink(): fail("备份不存在",404)
    with LOCK:
        saved=storage.stage_replace(DB,BACKUPS,SCHEMA,TABLES,source=path,repair=repair_legacy,validate=check,label="pre-restore")
        REVISION_EPOCH=uuid.uuid4().hex
        return {"ok":True,"safety_backup":saved.name}
@app.get("/api/integrity")
def integrity_check():
    with transaction() as c: check(c);return {"ok":True}
DIST=PROJECT_ROOT/"frontend/dist"
@app.get("/")
def index():
    if not (DIST/"index.html").exists(): fail("前端尚未构建",503)
    return FileResponse(DIST/"index.html")
if (DIST/"assets").is_dir(): app.mount("/assets",StaticFiles(directory=DIST/"assets"),name="assets")


# Reconstructed Schema 9 compatibility API
class ContinuityCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    kind: Literal["canon", "fanwork", "original", "legacy_unresolved"]
    parent_id: str | None = None
class ObservationSourceLink(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_id: str = Field(min_length=1, pattern=r"^[a-zA-Z0-9_-]+$")
    field_path: str = Field(default="$", min_length=1)
    evidence_role: Literal["supports", "contradicts", "context"]
class ObservationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1)
    subject_entity_id: str = Field(min_length=1)
    predicate_key: str = Field(min_length=1)
    value_kind: Literal["number", "text", "boolean", "entity", "json", "unknown"]
    value_status: Literal["known", "explicit_zero", "unknown", "not_provided", "not_applicable", "derived", "temporary_unavailable"]
    value: Any = None
    object_entity_id: str | None = None
    unit: str | None = None
    context: dict[str, Any] = {}
    document_id: str | None = None
    chapter: int | None = None
    sequence_in_chapter: int | None = None
    story_time_text: str | None = None
    assertion_kind: Literal["canon_explicit", "inference", "fanon_approved", "simulation_assumption", "legacy_unknown"]
    review_status: Literal["unreviewed", "verified", "disputed", "rejected", "superseded"]
    supersedes_id: str | None = None
    sources: list[ObservationSourceLink] = []
class StagingAssetPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(ge=0)
    candidate: dict[str, Any]
    disposition: Literal["unreviewed", "needs_review", "accepted", "duplicate", "rejected", "unsupported"]
    reason: str | None = None

def require_schema9(c):
    if storage.version(c) != storage.SCHEMA9_VERSION:
        fail("当前数据库尚未准备好 Schema 9 目录", 503)

def schema_v2():
    with transaction() as c:
        actual = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
        identity = hashlib.sha256(f"{DB.resolve()}:{DB.stat().st_size}:{DB.stat().st_mtime_ns}".encode()).hexdigest()[:32]
        return {"architecture":"HMS-SCHEMA-002", "schema_version":storage.version(c), "mode":runtime_environment(), "catalog_tables":storage.SCHEMA9_COMMON_TABLE_COUNT, "staging_enabled":set(storage.SCHEMA9_STAGING_TABLES)<=actual, "db_identity":identity}

def create_continuity(payload: ContinuityCreate):
    if runtime_environment() != "temp": fail("Schema 9 request rejected",403)
    with transaction() as c:
        require_schema9(c)
        if payload.parent_id == payload.id:
            fail("Continuity parent cycle",409)
        if payload.parent_id:
            seen=set(); current=payload.parent_id
            while current:
                if current in seen or current == payload.id:
                    fail("Continuity parent cycle",409)
                seen.add(current)
                parent=one(c,"SELECT parent_id FROM continuities WHERE id=?",(current,))
                if not parent:
                    fail("Continuity parent missing",409)
                current=parent["parent_id"]
        c.execute("INSERT INTO continuities(id,name,kind,parent_id) VALUES(?,?,?,?)", (payload.id,payload.name.strip(),payload.kind,payload.parent_id))
        return dict(c.execute("SELECT id,name,kind,parent_id FROM continuities WHERE id=?",(payload.id,)).fetchone())

def _obs_value(payload):
    if payload.value_status in {"unknown","not_provided","not_applicable","temporary_unavailable"}: return None
    if payload.value_kind == "entity": return None
    try:
        return json.dumps(payload.value, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError):
        fail("Observation value is not valid JSON",400)

def create_observation(payload: ObservationCreate):
    if runtime_environment() != "temp": fail("正式环境禁止创建观察记录",403)
    with transaction() as c:
        require_schema9(c)
        existing = c.execute("SELECT * FROM observations WHERE id=?", (payload.id,)).fetchone()
        if existing:
            existing_sources = {tuple(row) for row in c.execute("SELECT source_id,field_path,evidence_role FROM observation_sources WHERE observation_id=?", (payload.id,))}
            incoming_sources = {(source.source_id, source.field_path, source.evidence_role) for source in payload.sources}
            existing_value = json.loads(existing["value_json"]) if existing["value_json"] else None
            existing_context = json.loads(existing["context_json"]) if existing["context_json"] else {}
            fields = {"subject_entity_id": payload.subject_entity_id, "predicate_key": payload.predicate_key, "value_kind": payload.value_kind, "value_status": payload.value_status, "object_entity_id": payload.object_entity_id, "unit": payload.unit, "document_id": payload.document_id, "chapter": payload.chapter, "sequence_in_chapter": payload.sequence_in_chapter, "story_time_text": payload.story_time_text, "assertion_kind": payload.assertion_kind, "review_status": payload.review_status, "supersedes_id": payload.supersedes_id}
            same = all(existing[key] == value for key, value in fields.items())
            same = same and existing_value == (None if payload.value_status in {"unknown", "not_provided", "not_applicable", "temporary_unavailable"} else payload.value)
            same = same and existing_context == payload.context and existing_sources == incoming_sources
            if not same:
                fail("Observation ID already exists with different content or evidence", 409)
            return {"id": payload.id, "idempotent": True}
        if not c.execute("SELECT 1 FROM entities WHERE id=?",(payload.subject_entity_id,)).fetchone():
            fail("Observation subject missing",409)
        if payload.value_kind == "entity" and (not payload.object_entity_id or not c.execute("SELECT 1 FROM entities WHERE id=?",(payload.object_entity_id,)).fetchone()):
            fail("Observation object missing",409)
        if payload.value_status not in {"unknown","not_provided","not_applicable","temporary_unavailable"}:
            valid = {
                "number": lambda value: isinstance(value, (int, float)) and not isinstance(value, bool),
                "text": lambda value: isinstance(value, str),
                "boolean": lambda value: isinstance(value, bool),
                "entity": lambda value: payload.object_entity_id is not None,
                "json": lambda value: True,
                "unknown": lambda value: value is None,
            }.get(payload.value_kind, lambda value: True)
            if not valid(payload.value):
                fail("Observation value type mismatch",400)
        for source in payload.sources:
            if not source.source_id.strip() or not source.field_path.strip():
                fail("Observation source link fields cannot be blank",400)
            if not c.execute("SELECT 1 FROM source_references WHERE id=?",(source.source_id,)).fetchone():
                fail("Observation source missing",409)
        source_keys={(source.source_id,source.field_path,source.evidence_role) for source in payload.sources}
        if len(source_keys) != len(payload.sources):
            fail("Observation sources duplicated",409)
        if payload.review_status == "verified" and not any(source.evidence_role == "supports" for source in payload.sources):
            fail("Verified observation requires supporting evidence",400)
        try:
            context_json=json.dumps(payload.context,ensure_ascii=False,allow_nan=False)
        except (TypeError, ValueError):
            fail("Observation context is not valid JSON",400)
        c.execute("INSERT INTO observations(id,subject_entity_id,predicate_key,value_kind,value_status,value_json,object_entity_id,unit,context_json,document_id,chapter,sequence_in_chapter,story_time_text,assertion_kind,review_status,supersedes_id,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (payload.id,payload.subject_entity_id,payload.predicate_key,payload.value_kind,payload.value_status,_obs_value(payload),payload.object_entity_id,payload.unit,context_json,payload.document_id,payload.chapter,payload.sequence_in_chapter,payload.story_time_text,payload.assertion_kind,payload.review_status,payload.supersedes_id,now()))
        for source in payload.sources: c.execute("INSERT INTO observation_sources(observation_id,source_id,field_path,evidence_role) VALUES(?,?,?,?)",(payload.id,source.source_id,source.field_path,source.evidence_role))
        return {"id":payload.id,"idempotent":False}

def list_observations_v2(entity_id, predicate_key="", review_status="", limit=50, offset=0):
    limit=int(limit); offset=int(offset)
    with transaction() as c:
        require_schema9(c); where=["o.subject_entity_id=?"]; args=[entity_id]
        if predicate_key: where.append("o.predicate_key=?"); args.append(predicate_key)
        if review_status: where.append("o.review_status=?"); args.append(review_status)
        clause=" WHERE "+" AND ".join(where); total=c.execute("SELECT count(*) FROM observations o"+clause,args).fetchone()[0]
        items=rows(c,"SELECT o.* FROM observations o"+clause+" ORDER BY o.document_id,o.chapter,o.sequence_in_chapter,o.id LIMIT ? OFFSET ?",args+[min(200,max(1,limit)),max(0,offset)])
        for item in items:
            item["value"] = json.loads(item["value_json"]) if item.get("value_json") else None
            item["context"] = json.loads(item["context_json"])
        return {"items":items,"total":total,"limit":min(200,max(1,limit)),"offset":max(0,offset)}

def list_all_observations_v2(review_status="", limit=50, offset=0):
    limit=int(limit); offset=int(offset); lim=min(200,max(1,limit)); off=max(0,offset)
    with transaction() as c:
        require_schema9(c); where=[]; args=[]
        if review_status: where.append("o.review_status=?"); args.append(review_status)
        clause=" WHERE "+" AND ".join(where) if where else ""
        total=c.execute("SELECT count(*) FROM observations o"+clause,args).fetchone()[0]
        items=rows(c,"SELECT o.* FROM observations o"+clause+" ORDER BY o.document_id,o.chapter,o.sequence_in_chapter,o.id LIMIT ? OFFSET ?",args+[lim,off])
        for item in items:
            item["value"] = json.loads(item["value_json"]) if item.get("value_json") else None
            item["context"] = json.loads(item["context_json"]) if item.get("context_json") else {}
        return {"items":items,"total":total,"limit":lim,"offset":off}

def observation_sources_v2(observation_id):
    with transaction() as c:
        require_schema9(c)
        if not c.execute("SELECT 1 FROM observations WHERE id=?", (observation_id,)).fetchone():
            fail("Schema 9 resource missing",404)
        return rows(c,"SELECT os.source_id,s.title AS work_title,coalesce(s.chapter_number,ctx.chapter) AS chapter,coalesce(ctx.locator_short,s.location) AS locator_short,coalesce(ctx.verification_status,'unverified') AS verification_status,os.evidence_role,os.field_path FROM observation_sources os JOIN source_references s ON s.id=os.source_id LEFT JOIN source_reference_context ctx ON ctx.source_id=os.source_id WHERE os.observation_id=? ORDER BY os.source_id,os.field_path",(observation_id,))

def get_entity_v2(entity_id):
    with transaction() as c:
        require_schema9(c); e=one(c,"SELECT * FROM entities WHERE id=?",(entity_id,))
        if not e: fail("Schema 9 resource missing",404)
        return {**e, **(one(c,"SELECT continuity_id,identity_status FROM entity_context WHERE entity_id=?",(entity_id,)) or {})}

def get_source_v2(source_id):
    with transaction() as c:
        require_schema9(c); source=one(c,"SELECT * FROM source_references WHERE id=?",(source_id,))
        if not source: fail("Schema 9 resource missing",404)
        context=one(c,"SELECT c.*,d.title AS document_title,d.edition FROM source_reference_context c LEFT JOIN source_documents d ON d.id=c.document_id WHERE c.source_id=?",(source_id,))
        chapters=rows(c,"SELECT number,title,start_offset,end_offset,index_version FROM document_chapters WHERE document_id=? ORDER BY number",(context["document_id"],)) if context and context.get("document_id") else []
        return {"source":source,"context":context,"chapters":chapters}

def list_staging_assets_v2(kind="", disposition="", q="", batch="", unit="", chapter="", business_category="", page=1, page_size=50, limit=0, offset=0):
    page=int(page); page_size=int(page_size); limit=int(limit); offset=int(offset); chapter=str(chapter).strip()
    with transaction() as c:
        require_schema9(c); where=[]; args=[]
        if kind: where.append("a.kind=?"); args.append(kind)
        if batch: where.append("a.unit=?"); args.append(batch)
        if unit: where.append("a.unit=?"); args.append(unit)
        if chapter: where.append("EXISTS (SELECT 1 FROM json_each(a.chapters_json) WHERE CAST(json_each.value AS TEXT)=?)"); args.append(chapter)
        if business_category: where.append(BUSINESS_CATEGORY_EXPR+"=?"); args.append(business_category)
        if q:
            pat=like_pattern(q)
            where.append("(a.asset_id LIKE ? ESCAPE '\\' OR a.local_id LIKE ? ESCAPE '\\' OR a.original_payload_json LIKE ? ESCAPE '\\' OR r.candidate_json LIKE ? ESCAPE '\\')")
            args.extend([pat]*4)
        clause=" WHERE "+" AND ".join(where) if where else ""
        latest="FROM staging_assets a LEFT JOIN staging_asset_revisions r ON r.asset_id=a.asset_id AND r.revision=(SELECT max(revision) FROM staging_asset_revisions WHERE asset_id=a.asset_id)"
        if disposition: clause += (" AND " if clause else " WHERE ")+"r.disposition=?"; args.append(disposition)
        total=c.execute("SELECT count(*) "+latest+clause,args).fetchone()[0]
        if limit:
            page_size=min(100,max(1,limit)); page=max(1,(max(0,offset)//page_size)+1)
        else:
            page=max(1,page); page_size=min(100,max(1,page_size))
        items=rows(c,"SELECT a.*,"+BUSINESS_CATEGORY_EXPR+" AS business_category,r.revision,r.candidate_json,r.disposition,r.reason "+latest+clause+" ORDER BY a.kind,a.local_id LIMIT ? OFFSET ?",args+[page_size,(page-1)*page_size])
        for item in items:
            for key in ("chapters_json","source_refs_json","reference_candidates_json","locator_json","original_payload_json","candidate_json"):
                if item.get(key): item[key.removesuffix("_json")]=json.loads(item[key])
            item["name"]=_asset_display_name(item.get("candidate"), item.get("original_payload"))
        return {"items":items,"total":total,"page":page,"page_size":page_size}

def get_staging_asset_v2(asset_id):
    with transaction() as c:
        require_schema9(c)
        latest="FROM staging_assets a LEFT JOIN staging_asset_revisions r ON r.asset_id=a.asset_id AND r.revision=(SELECT max(revision) FROM staging_asset_revisions WHERE asset_id=a.asset_id)"
        item=one(c,"SELECT a.*,"+BUSINESS_CATEGORY_EXPR+" AS business_category,r.revision,r.candidate_json,r.disposition,r.reason "+latest+" WHERE a.asset_id=?",(asset_id,))
        if not item: fail("Schema 9 resource missing",404)
        for key in ("chapters_json","source_refs_json","reference_candidates_json","locator_json","original_payload_json","candidate_json"):
            if item.get(key): item[key.removesuffix("_json")]=json.loads(item[key])
        item["name"]=_asset_display_name(item.get("candidate"), item.get("original_payload"))
        return {"asset":item}

def list_staging_asset_revisions_v2(asset_id):
    with transaction() as c:
        require_schema9(c)
        if not c.execute("SELECT 1 FROM staging_assets WHERE asset_id=?", (asset_id,)).fetchone():
            fail("Schema 9 resource missing",404)
        items=rows(c,"SELECT revision,candidate_json,disposition,reason,edited_by,edited_at FROM staging_asset_revisions WHERE asset_id=? ORDER BY revision ASC",(asset_id,))
        for item in items:
            item["candidate"]=json.loads(item.pop("candidate_json")) if item.get("candidate_json") else {}
        return {"asset_id":asset_id,"revisions":items,"total":len(items)}

def _validate_candidate(candidate):
    try:
        json.dumps(candidate, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError):
        fail("候选字段包含无法序列化的值（如 NaN、Infinity 或非 JSON 类型）",400)

def patch_staging_asset_v2(asset_id: str, payload: StagingAssetPatch):
    if runtime_environment() != "temp": fail("正式环境禁止修改临时资产",403)
    with transaction() as c:
        require_schema9(c)
        if not c.execute("SELECT 1 FROM staging_assets WHERE asset_id=?", (asset_id,)).fetchone():
            fail("Schema 9 resource missing",404)
        if payload.disposition != "unreviewed" and not (payload.reason or "").strip():
            fail("Reviewed staging disposition requires reason",400)
        current=c.execute("SELECT max(revision) FROM staging_asset_revisions WHERE asset_id=?",(asset_id,)).fetchone()[0] or 0
        if current != payload.expected_revision: fail("暂存资产版本冲突",409)
        _validate_candidate(payload.candidate)
        revision=current+1; c.execute("INSERT INTO staging_asset_revisions(asset_id,revision,candidate_json,disposition,reason,edited_by,edited_at) VALUES(?,?,?,?,?,?,?)",(asset_id,revision,json.dumps(payload.candidate,ensure_ascii=False,allow_nan=False),payload.disposition,payload.reason,"api",now()))
        return {"asset_id":asset_id,"revision":revision,"disposition":payload.disposition}

_FORMAL_UNIVERSAL_TABLES = ["entities","entity_aliases","entity_sources","field_provenance","entity_relations"]
def _extract_ref_ids(items):
    ids=[]
    for it in items or []:
        if isinstance(it,str) and it.strip(): ids.append(it.strip())
        elif isinstance(it,dict):
            sid=it.get("source_id") or it.get("id")
            if isinstance(sid,str) and sid.strip(): ids.append(sid.strip())
    return ids

def promotion_preview_v2(asset_id="", unit="", asset_ids="", expected_revisions="", page=1, page_size=50):
    """Read-only staging→formal promotion preview. Never writes staging or formal."""
    if sum(bool(x) for x in (asset_id, unit, asset_ids)) != 1:
        fail("需提供且仅提供一种选择方式（asset_id / unit / asset_ids）", 400)
    with transaction() as c:
        require_schema9(c)
        actual={r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
        staging_enabled={"staging_assets","staging_asset_revisions"}<=actual
        s9=schema9_status()
        schema_info={"version":storage.version(c),"formal_target_ready":s9["formal_target"]["ready"],
                     "formal_missing_tables":s9["formal_target"]["missing_tables"],"staging_enabled":staging_enabled}
        env={"mode":runtime_environment()}
        if not staging_enabled:
            return {"available":False,"read_only":True,"message":"当前数据库没有 Schema 9 staging 目录",
                    "schema":schema_info,"environment":env,
                    "blockers_global":[{"category":"schema_incompatible","code":"staging_unavailable",
                                        "message":"staging 目录不存在，无法晋升预演","severity":"blocking"}]}
        expected={}
        if expected_revisions:
            try:
                parsed=json.loads(expected_revisions)
                if not isinstance(parsed,dict): raise ValueError
                for k,v in parsed.items():
                    if not isinstance(k,str) or type(v) is not int: raise ValueError
                    expected[k]=v
            except (ValueError,TypeError):
                fail("expected_revisions 必须是 {asset_id: revision} 的 JSON 对象", 400)
        where=[]; args=[]; requested_ids=[]; selection_mode="asset_id"
        if asset_id:
            where.append("a.asset_id=?"); args.append(asset_id); selection_mode="asset_id"
        elif unit:
            where.append("a.unit=?"); args.append(unit); selection_mode="unit"
        else:
            requested_ids=[x.strip() for x in asset_ids.split(",") if x.strip()]
            if not requested_ids: fail("asset_ids 不能为空", 400)
            if len(requested_ids)>200: fail("asset_ids 选择集最多 200 个", 400)
            where.append("a.asset_id IN (%s)"%",".join("?"*len(requested_ids))); args.extend(requested_ids); selection_mode="asset_ids"
        clause=" WHERE "+" AND ".join(where)
        latest="FROM staging_assets a LEFT JOIN staging_asset_revisions r ON r.asset_id=a.asset_id AND r.revision=(SELECT max(revision) FROM staging_asset_revisions WHERE asset_id=a.asset_id)"
        cols="a.asset_id,a.unit,a.kind,a.local_id,a.source_refs_json,a.reference_candidates_json,a.original_payload_json,r.revision,r.candidate_json,r.disposition,r.reason"
        total=c.execute("SELECT count(*) "+latest+clause, args).fetchone()[0]
        if unit:
            page=max(1,int(page)); page_size=min(200,max(1,int(page_size))); off=(page-1)*page_size
            raw_rows=rows(c, "SELECT "+cols+" "+latest+clause+" ORDER BY a.kind,a.local_id LIMIT ? OFFSET ?", args+[page_size,off])
        else:
            raw_rows=rows(c, "SELECT "+cols+" "+latest+clause+" ORDER BY a.kind,a.local_id", args)
        if selection_mode=="asset_id" and not raw_rows:
            fail("Schema 9 resource missing", 404)
        cur_rev={r["asset_id"]: (r["revision"] or 0) for r in raw_rows}
        conflicts=[]
        for aid,exp in expected.items():
            cur=cur_rev.get(aid)
            if cur is None or cur!=exp:
                conflicts.append({"asset_id":aid,"expected":exp,"current":cur})
        if conflicts:
            return JSONResponse({"code":409,"message":"部分暂存资产已更新，请重新读取后再预演","details":{"conflicts":conflicts}}, status_code=409)
        # collect all referenced source ids in one pass
        all_refs=[]
        decoded=[]
        for r in raw_rows:
            try: srefs=json.loads(r["source_refs_json"]) if r.get("source_refs_json") else []
            except (TypeError,json.JSONDecodeError): srefs=[]
            try: rcands=json.loads(r["reference_candidates_json"]) if r.get("reference_candidates_json") else []
            except (TypeError,json.JSONDecodeError): rcands=[]
            try: orig=json.loads(r["original_payload_json"]) if r.get("original_payload_json") else {}
            except (TypeError,json.JSONDecodeError): orig={}
            try: cand=json.loads(r["candidate_json"]) if r.get("candidate_json") else {}
            except (TypeError,json.JSONDecodeError): cand={}
            ids=_extract_ref_ids(srefs)+_extract_ref_ids(rcands)
            all_refs.extend(ids)
            decoded.append({"row":r,"srefs":srefs,"rcands":rcands,"orig":orig,"cand":cand,"ref_ids":ids})
        distinct_ids=sorted(set(all_refs))
        existing_sources=set()
        if distinct_ids:
            qmarks=",".join("?"*len(distinct_ids))
            existing_sources={row["id"] for row in rows(c, f"SELECT id FROM source_references WHERE id IN ({qmarks})", distinct_ids)}
        try:
            reg=promotion_mapping.load(); reg_version=reg["registry_version"]; reg_id=reg.get("registry_id",""); reg_kinds=len(reg["kinds"]); reg_error=None
        except promotion_mapping.RegistryError as exc:
            reg_version=None; reg_id=""; reg_kinds=0; reg_error=str(exc)
        items=[]
        for d in decoded:
            r=d["row"]; aid=r["asset_id"]; disp=r["disposition"] or "unreviewed"; reason=r["reason"]; kind=r.get("kind")
            eligible = disp=="accepted" and bool((reason or "").strip())
            blockers=[]
            if disp!="accepted":
                blockers.append({"category":"review_status","code":"disposition_not_accepted",
                                 "message":f"disposition={disp}，仅 accepted 可进入可晋升集合","severity":"blocking"})
            elif not (reason or "").strip():
                blockers.append({"category":"missing","code":"accepted_reason_blank",
                                 "message":"accepted 候选 reason 为空（违反锁定 CHECK，属异常数据）","severity":"blocking"})
            if reg_error:
                blockers.append({"category":"mapping","code":"registry_invalid",
                                 "message":"mapping registry 加载失败："+reg_error,"severity":"blocking"})
                kind_mapping=None; registry_kind=None
            else:
                # 技术类 staging kind（ability_candidate 等）先经 registry_semantics
                # 读取候选修订/原始 payload 的明确业务语义，翻译为 registry 业务 kind；
                # 最新候选修订分类优先，原始 payload 仅作兜底，与 CLI dry-run/simulator
                # 一致；原始 kind 仅留存审计。
                sem = promotion_mapping.registry_semantics(kind, d["cand"], d["orig"])
                registry_kind=sem["registry_kind"]
                kind_mapping=promotion_mapping.get_kind_mapping(registry_kind)
                if sem.get("blocker_code"):
                    blockers.append({"category":"mapping","code":sem["blocker_code"],
                                     "message":sem["reason"],"severity":"blocking"})
                elif kind_mapping is None:
                    blockers.append({"category":"mapping","code":"missing_kind_mapping",
                                     "message":f"staging kind={kind!r} → registry_kind={registry_kind!r} 未在 mapping registry 声明，缺少 kind→entity_type 映射（不按名称推断）",
                                     "severity":"blocking"})
            cands=d["cand"] if isinstance(d["cand"],dict) else {}
            _mapped_keys, unmapped_keys = promotion_mapping.classify_candidate_fields(registry_kind, cands)
            if kind_mapping is not None and unmapped_keys:
                blockers.append({"category":"mapping","code":"unmapped_field",
                                 "message":"候选含未在字段映射契约中列出的字段："+", ".join(sorted(unmapped_keys)[:5]),
                                 "severity":"blocking","fields":sorted(unmapped_keys)})
            ref_ids=d["ref_ids"]
            missing_srcs=[sid for sid in sorted(set(ref_ids)) if sid not in existing_sources]
            resolvable=[sid for sid in sorted(set(ref_ids)) if sid in existing_sources]
            if missing_srcs:
                blockers.append({"category":"source_evidence","code":"source_ref_unresolvable",
                                 "message":"引用了不存在的来源： "+", ".join(missing_srcs[:5]),"severity":"blocking"})
            elif not ref_ids:
                blockers.append({"category":"missing","code":"no_source_evidence",
                                 "message":"未提供来源证据（P-A-5：可晋升候选至少需一条可解析且可关联的来源）","severity":"blocking"})
            elif kind_mapping is not None and not (_mapped_keys & set(cands)):
                blockers.append({"category":"source_evidence","code":"source_evidence_unrelatable",
                                 "message":"来源可解析但无法关联到任何已映射候选字段","severity":"blocking"})
            target_id=None; target_match="none"
            if {"staging_entity_resolutions"}<=actual:
                trows=rows(c,"SELECT target_entity_id FROM staging_entity_resolutions WHERE asset_id=? AND status='confirmed' ORDER BY position",(aid,))
                confirmed=[t["target_entity_id"] for t in trows]
                if len(confirmed)==0:
                    blockers.append({"category":"target_entity","code":"no_confirmed_target",
                                     "message":"未解析到 confirmed 目标实体（P-A-2：不自动新建、不模糊匹配）","severity":"blocking"})
                elif len(confirmed)>1:
                    target_match="multiple"
                    blockers.append({"category":"target_entity","code":"multiple_confirmed_targets",
                                     "message":"解析到多条 confirmed 目标实体： "+", ".join(confirmed[:5]),"severity":"blocking"})
                else:
                    target_id=confirmed[0]; target_match="exact_single"
            else:
                blockers.append({"category":"target_entity","code":"no_confirmed_target",
                                 "message":"未解析到 confirmed 目标实体（staging_entity_resolutions 表不存在）","severity":"blocking"})
            raw=r["original_payload_json"] or ""
            summary_obj={"sha256":hashlib.sha256(raw.encode("utf-8")).hexdigest(),
                         "top_level_keys":list(d["orig"].keys()) if isinstance(d["orig"],dict) else [],
                         "byte_length":len(raw.encode("utf-8"))}
            ft=promotion_mapping.formal_tables_for_kind(registry_kind)
            diff={"available":False,"reason":"未解析到目标实体，无法生成 formal 对比","changes":[]}
            if kind_mapping is None:
                diff={"available":False,"reason":"kind 未在 mapping registry 声明，无法基于字段契约生成 diff","changes":[]}
            elif target_id and target_match=="exact_single":
                ent=one(c,"SELECT id,name,entity_type,description,source_type,canon_status,status,current_version FROM entities WHERE id=?",(target_id,))
                if ent:
                    detail={}
                    t=kind_mapping["dedicated_table"]
                    if t:
                        drow=one(c,f"SELECT * FROM {t} WHERE entity_id=?",(target_id,))
                        if drow: detail=drow
                    changes=[]
                    for field, spec in kind_mapping["field_mapping"].items():
                        if field not in cands: continue
                        formal_val=ent.get(spec["target_column"]) if spec["target_table"]=="entities" else detail.get(spec["target_column"])
                        op="unchanged" if formal_val==cands[field] else ("changed" if formal_val is not None else "added")
                        changes.append({"field":field,"target":f"{spec['target_table']}.{spec['target_column']}",
                                        "candidate":cands[field],"formal_current":formal_val,"op":op})
                    diff={"available":True,"reason":None,"changes":changes}
            decision_codes=promotion_decisions.decision_codes_for_blockers(blockers)
            review_decision=promotion_decisions.review_decision(decision_codes)
            items.append({
                "asset_id":aid,"unit":r.get("unit"),"kind":kind,"registry_kind":registry_kind,
                "semantic":sem,"local_id":r.get("local_id"),
                "current":{"revision":r["revision"] or 0,"disposition":disp,"reason":reason,
                           "expected_revision_matches":(expected.get(aid)==(r["revision"] or 0)) if expected else None},
                "eligible":eligible,"blockers":blockers,
                "mapping":{"defined":kind_mapping is not None,
                           "entity_type":kind_mapping["entity_type"] if kind_mapping else None,
                           "dedicated_table":kind_mapping["dedicated_table"] if kind_mapping else None,
                           "registry_version":reg_version,"unmapped_fields":sorted(unmapped_keys)},
                "decision_codes":decision_codes,"review_decision":review_decision,
                "original_payload_summary":summary_obj,"original_payload":d["orig"],"candidate":d["cand"],
                "target_entity":{"resolved_target_id":target_id,"kind":kind,"match":target_match,
                                 "candidate_name":cands.get("name") if isinstance(cands,dict) else None,
                                 "mapping_defined":kind_mapping is not None,
                                 "note":"目标实体仅接受 confirmed 精确匹配；映射严格来自 mapping registry"},
                "source_evidence":{"source_refs":d["srefs"],"reference_candidates":d["rcands"],
                                   "resolvable":[{"source_id":sid,"exists":sid in existing_sources} for sid in sorted(set(ref_ids))],
                                   "missing":missing_srcs,
                                   "relatable":bool(kind_mapping and resolvable and (_mapped_keys & set(cands)))},
                "unmapped_fields":sorted(unmapped_keys),
                "formal_tables":ft,"diff":diff,
            })
        not_found=[aid for aid in requested_ids if aid not in cur_rev] if selection_mode=="asset_ids" else []
        blocker_counts={}
        for it in items:
            for b in it["blockers"]:
                blocker_counts[b["category"]]=blocker_counts.get(b["category"],0)+1
        blockers_global=[]
        if not s9["formal_target"]["ready"]:
            blockers_global.append({"category":"schema_incompatible","code":"formal_target_not_ready",
                                    "message":"正式目录未就绪：缺失 "+str(len(s9["formal_target"]["missing_tables"]))+" 张表",
                                    "severity":"blocking"})
            blocker_counts["schema_incompatible"]=blocker_counts.get("schema_incompatible",0)+1
        if reg_error:
            blockers_global.append({"category":"mapping","code":"registry_invalid",
                                    "message":"mapping registry 加载失败："+reg_error,"severity":"blocking"})
            blocker_counts["mapping"]=blocker_counts.get("mapping",0)+1
        decision_summary={"ready":0,"needs_more_evidence":0,"blocked":0,"revision_conflict":0,"already_applied":0}
        for it in items:
            rd=it.get("review_decision")
            if rd in decision_summary: decision_summary[rd]+=1
        ready=sum(1 for it in items if it["eligible"] and not it["blockers"])
        sel_value=asset_id or unit or ",".join(requested_ids)
        return {"available":True,"read_only":True,"generated_at":now(),
                "selection":{"mode":selection_mode,"value":sel_value,"requested_count":len(requested_ids) if selection_mode=="asset_ids" else 1},
                "environment":env,"schema":schema_info,
                "mapping_registry":{"id":reg_id,"version":reg_version,"schema_version":9,"kinds_enabled":reg_kinds,
                                    "loaded":reg_error is None,"error":reg_error},
                "summary":{"total":total,"eligible":sum(1 for it in items if it["eligible"]),
                           "ready":ready,"blocked":sum(1 for it in items if it["blockers"]),
                           "blocker_counts":blocker_counts,"decision":decision_summary},
                "blockers_global":blockers_global,"items":items,"not_found":not_found}

def catalog_facets_v2():
    with transaction() as c:
        require_schema9(c)
        out = {"schema_version": storage.version(c), "entities": {}, "staging": {}, "observations": {}}
        out["entities"]["total"] = c.execute("SELECT count(*) FROM entities").fetchone()[0]
        by_type = rows(c, "SELECT entity_type AS key, count(*) AS count FROM entities GROUP BY entity_type ORDER BY count DESC, key ASC")
        out["entities"]["by_type"] = [{"key": r["key"], "count": r["count"]} for r in by_type if r["count"]]
        by_biz = rows(c, "SELECT "+_ENTITY_BUSINESS_CATEGORY_EXPR+" AS key, count(*) AS count FROM entities e GROUP BY key ORDER BY count DESC, key ASC")
        out["entities"]["by_business_category"] = [{"key": r["key"], "count": r["count"]} for r in by_biz if r["count"]]
        by_cont = rows(c, """
            SELECT COALESCE(x.continuity_id, '__none__') AS id,
                   COALESCE(k.name, '未归属') AS name,
                   k.kind AS kind,
                   count(*) AS count
            FROM entities e
            LEFT JOIN entity_context x ON x.entity_id=e.id
            LEFT JOIN continuities k ON k.id=x.continuity_id
            GROUP BY COALESCE(x.continuity_id, '__none__'), COALESCE(k.name, '未归属'), k.kind
            ORDER BY name ASC
        """)
        out["entities"]["by_continuity"] = [{"id": r["id"], "name": r["name"], "kind": r["kind"], "count": r["count"]} for r in by_cont if r["count"]]
        by_id = rows(c, "SELECT COALESCE(x.identity_status, '__none__') AS key, count(*) AS count FROM entities e LEFT JOIN entity_context x ON x.entity_id=e.id GROUP BY COALESCE(x.identity_status, '__none__') ORDER BY count DESC, key ASC")
        out["entities"]["by_identity"] = [{"key": r["key"], "count": r["count"]} for r in by_id if r["count"]]
        actual = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
        staging_present = {"staging_assets", "staging_asset_revisions"} <= actual
        if staging_present:
            out["staging"]["total"] = c.execute("SELECT count(*) FROM staging_assets").fetchone()[0]
            by_disp = rows(c, """
                SELECT COALESCE(r.disposition, '__none__') AS key, count(*) AS count
                FROM staging_assets a
                LEFT JOIN staging_asset_revisions r ON r.asset_id=a.asset_id
                    AND r.revision=(SELECT max(revision) FROM staging_asset_revisions WHERE asset_id=a.asset_id)
                GROUP BY COALESCE(r.disposition, '__none__')
                ORDER BY count DESC, key ASC
            """)
            out["staging"]["by_disposition"] = [{"key": r["key"], "count": r["count"]} for r in by_disp if r["count"]]
            by_kind = rows(c, "SELECT kind AS key, count(*) AS count FROM staging_assets GROUP BY kind ORDER BY count DESC, key ASC")
            out["staging"]["by_kind"] = [{"key": r["key"], "count": r["count"]} for r in by_kind if r["count"]]
            by_biz = rows(c, f"SELECT {BUSINESS_CATEGORY_EXPR} AS key, count(*) AS count FROM staging_assets a LEFT JOIN staging_asset_revisions r ON r.asset_id=a.asset_id AND r.revision=(SELECT max(revision) FROM staging_asset_revisions WHERE asset_id=a.asset_id) GROUP BY key ORDER BY count DESC, key ASC")
            out["staging"]["by_business_category"] = [{"key": r["key"], "count": r["count"]} for r in by_biz if r["count"]]
            by_unit = rows(c, "SELECT unit AS key, count(*) AS count FROM staging_assets WHERE unit IS NOT NULL AND unit<>'' GROUP BY unit ORDER BY count DESC, key ASC LIMIT 200")
            out["staging"]["by_unit"] = [{"key": r["key"], "count": r["count"]} for r in by_unit if r["count"]]
        else:
            out["staging"]["total"] = 0
            out["staging"]["by_disposition"] = []
            out["staging"]["by_kind"] = []
        out["observations"]["total"] = c.execute("SELECT count(*) FROM observations").fetchone()[0]
        by_rs = rows(c, "SELECT review_status AS key, count(*) AS count FROM observations GROUP BY review_status ORDER BY count DESC, key ASC")
        out["observations"]["by_review_status"] = [{"key": r["key"], "count": r["count"]} for r in by_rs if r["count"]]
        return out

def list_entities_v2(continuity_id="", entity_type="", identity_status="", q="", limit=50, offset=0, business_category=""):
    limit=int(limit); offset=int(offset)
    with transaction() as c:
        require_schema9(c); where=[]; args=[]
        if continuity_id: where.append("x.continuity_id=?"); args.append(continuity_id)
        if entity_type: where.append("e.entity_type=?"); args.append(entity_type)
        if identity_status: where.append("x.identity_status=?"); args.append(identity_status)
        if business_category: where.append(_ENTITY_BUSINESS_CATEGORY_EXPR+"=?"); args.append(business_category)
        if q: where.append("(e.id LIKE ? ESCAPE '\\' OR e.name LIKE ? ESCAPE '\\')"); args.extend([like_pattern(q)]*2)
        clause=" WHERE "+" AND ".join(where) if where else ""
        total=c.execute("SELECT count(*) FROM entities e LEFT JOIN entity_context x ON x.entity_id=e.id"+clause,args).fetchone()[0]; lim=min(200,max(1,limit)); off=max(0,offset)
        items=rows(c,"SELECT e.*,x.continuity_id,x.identity_status FROM entities e LEFT JOIN entity_context x ON x.entity_id=e.id"+clause+" ORDER BY e.id LIMIT ? OFFSET ?",args+[lim,off])
        return {"items":[_decorate_candidate_entity(x) for x in items],"total":total,"limit":lim,"offset":off}

def list_entity_relations_v2(entity_id):
    with transaction() as c:
        require_schema9(c)
        entity = one(c, "SELECT id FROM entities WHERE id=?", (entity_id,))
        if not entity:
            fail("Schema 9 resource missing", 404)
        relations = rows(c, """
            SELECT r.id,r.source_entity_id,r.target_entity_id,r.relation_type,r.direction,r.metadata,
                   rc.document_id,rc.first_chapter,rc.last_chapter,rc.assertion_kind,rc.review_status,
                   target.name AS target_name, source.name AS source_name
            FROM entity_relations r
            LEFT JOIN relation_context rc ON rc.relation_id=r.id
            JOIN entities source ON source.id=r.source_entity_id
            JOIN entities target ON target.id=r.target_entity_id
            WHERE r.source_entity_id=? OR r.target_entity_id=?
            ORDER BY r.id
        """, (entity_id, entity_id))
        for relation in relations:
            relation["sources"] = rows(c, """
                SELECT rs.source_id,s.title AS work_title,rs.evidence_role
                FROM relation_sources rs
                JOIN source_references s ON s.id=rs.source_id
                WHERE rs.relation_id=? ORDER BY rs.source_id
            """, (relation["id"],))
        return {"items": relations, "total": len(relations)}

def list_narrative_events_v2(entity_id, limit=50, offset=0):
    limit=int(limit); offset=int(offset)
    with transaction() as c:
        require_schema9(c); lim=min(200,max(1,limit)); off=max(0,offset)
        if not c.execute("SELECT 1 FROM entities WHERE id=?", (entity_id,)).fetchone():
            fail("Schema 9 resource missing",404)
        if candidate_entity_blocked(c, entity_id):
            return {"items": [], "total": 0, "limit": lim, "offset": off}
        review_filter = ""
        if any(col["name"] == "review_status" for col in c.execute("PRAGMA table_info(narrative_events)")):
            review_filter = " AND e.review_status NOT IN ('rejected','superseded')"
        total=c.execute("SELECT count(DISTINCT e.id) FROM narrative_events e JOIN narrative_event_participants p ON p.event_id=e.id WHERE p.entity_id=?"+review_filter,(entity_id,)).fetchone()[0]
        events=rows(c,"SELECT DISTINCT e.* FROM narrative_events e JOIN narrative_event_participants p ON p.event_id=e.id WHERE p.entity_id=?"+review_filter+" ORDER BY e.created_at,e.id LIMIT ? OFFSET ?",(entity_id,lim,off))
        for event in events: event["participants"]=rows(c,"SELECT entity_id,role FROM narrative_event_participants WHERE event_id=? ORDER BY entity_id",(event["id"],))
        return {"items":events,"total":total,"limit":lim,"offset":off}

def list_narrative_possessions_v2(character_id):
    with transaction() as c:
        require_schema9(c)
        if not c.execute("SELECT 1 FROM entities WHERE id=? AND entity_type='character'", (character_id,)).fetchone():
            fail("Schema 9 resource missing",404)
        if candidate_entity_blocked(c, character_id):
            return {"instances":[],"observations":[]}
        instances=rows(c,"SELECT p.* FROM narrative_possessions p JOIN entities d ON d.id=p.definition_id WHERE p.character_id=? AND NOT (d.id LIKE 'cand_%' AND d.status='archived') ORDER BY p.id",(character_id,)); observations=rows(c,"SELECT * FROM possession_observations WHERE character_id=? ORDER BY id",(character_id,)); return {"instances":instances,"observations":observations}



def schema9_status():
    with transaction() as c:
        actual={r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}; common=set(storage.schema9_tables(tuple(TABLES))); missing=sorted(common-actual); staging=sorted(set(storage.SCHEMA9_STAGING_TABLES)&actual)
        return {"schema_version":storage.version(c),"formal_target":{"table_count":storage.SCHEMA9_COMMON_TABLE_COUNT,"ready":not missing,"missing_tables":missing},"temporary_target":{"table_count":storage.SCHEMA9_TEMP_TABLE_COUNT,"ready":not (missing or len(staging)!=len(storage.SCHEMA9_STAGING_TABLES)),"missing_tables":sorted(set(storage.SCHEMA9_STAGING_TABLES)-actual)},"actual_table_count":len(actual),"staging_tables_present":staging}
app.add_api_route("/api/schema9/status", schema9_status, methods=["GET"])
app.add_api_route("/api/v2/schema", schema_v2, methods=["GET"])

def list_continuities():
    with transaction() as c:
        require_schema9(c)
        return rows(c,"SELECT id,name,kind,parent_id FROM continuities ORDER BY id")

def get_continuity_v2(continuity_id):
    with transaction() as c:
        require_schema9(c)
        continuity = one(c, "SELECT id,name,kind,parent_id FROM continuities WHERE id=?", (continuity_id,))
        if not continuity:
            fail("Schema 9 resource missing", 404)
        continuity["entities"] = rows(c, """
            SELECT e.id,e.entity_type,e.name,e.status,e.current_version,x.identity_status
            FROM entity_context x JOIN entities e ON e.id=x.entity_id
            WHERE x.continuity_id=? ORDER BY e.id
        """, (continuity_id,))
        return continuity
app.add_api_route("/api/v2/continuities", list_continuities, methods=["GET"])
app.add_api_route("/api/v2/continuities", create_continuity, methods=["POST"], status_code=201)
app.add_api_route("/api/v2/continuities/{continuity_id}", get_continuity_v2, methods=["GET"])
app.add_api_route("/api/v2/observations", create_observation, methods=["POST"], status_code=201)
app.add_api_route("/api/v2/observations", list_all_observations_v2, methods=["GET"])
app.add_api_route("/api/v2/observations/{entity_id}", list_observations_v2, methods=["GET"])
app.add_api_route("/api/v2/entities/{entity_id}/observations", list_observations_v2, methods=["GET"])
app.add_api_route("/api/v2/observations/{observation_id}/sources", observation_sources_v2, methods=["GET"])
app.add_api_route("/api/v2/entities", list_entities_v2, methods=["GET"])
app.add_api_route("/api/v2/entities/{entity_id}", get_entity_v2, methods=["GET"])
app.add_api_route("/api/v2/entities/{entity_id}/relations", list_entity_relations_v2, methods=["GET"])
app.add_api_route("/api/v2/entities/{entity_id}/narrative-events", list_narrative_events_v2, methods=["GET"])
app.add_api_route("/api/v2/entities/{character_id}/possessions", list_narrative_possessions_v2, methods=["GET"])
app.add_api_route("/api/v2/characters/{entity_id}/narrative-events", list_narrative_events_v2, methods=["GET"])
app.add_api_route("/api/v2/characters/{character_id}/narrative-possessions", list_narrative_possessions_v2, methods=["GET"])
app.add_api_route("/api/v2/sources/{source_id}", get_source_v2, methods=["GET"])
app.add_api_route("/api/v2/staging/assets", list_staging_assets_v2, methods=["GET"])
app.add_api_route("/api/v2/staging/assets/{asset_id}", get_staging_asset_v2, methods=["GET"])
app.add_api_route("/api/v2/staging/assets/{asset_id}", patch_staging_asset_v2, methods=["PATCH"])
app.add_api_route("/api/v2/staging/assets/{asset_id}/revisions", list_staging_asset_revisions_v2, methods=["GET"])
app.add_api_route("/api/v2/staging/promotion-preview", promotion_preview_v2, methods=["GET"])
app.add_api_route("/api/v2/catalog/facets", catalog_facets_v2, methods=["GET"])

def temp_business_status():
    """Read-only counts of definition normalization and temporary business entities."""
    with transaction() as c:
        require_schema9(c)
        return temp_business.status(c)

def temp_business_materialize():
    """Idempotent temporary business-ization; temp environment only, never promotes."""
    if runtime_environment() != "temp": fail("正式环境禁止创建临时候选业务实体",403)
    with transaction() as c:
        require_schema9(c)
        return temp_business.materialize(c)

def temp_business_pending(limit=50, offset=0):
    """Pending / unmapped definition assets with concrete reasons (read-only)."""
    limit=int(limit); offset=int(offset)
    with transaction() as c:
        require_schema9(c)
        definitions,_=temp_business.load_definitions(c)
        pending=[{"asset_id":d["asset_id"],"local_id":d["local_id"],"unit":d["unit"],
                  "staging_kind":d["staging_kind"],"name":d["name"],"revision":d["revision"],
                  "pending_reason":d["pending_reason"],"unmapped_fields":d["unmapped_fields"]}
                 for d in definitions if not d["entity_type"]]
        off=max(0,offset); lim=min(200,max(1,limit))
        return {"items":pending[off:off+lim],"total":len(pending),"limit":lim,"offset":off}

def temp_business_candidate_view(business_category="", q="", limit=50, offset=0):
    """Read-only candidate business view for contracted categories without a safe entity table."""
    limit=int(limit); offset=int(offset)
    with transaction() as c:
        require_schema9(c)
        definitions,_=temp_business.load_definitions(c)
        items=[{"asset_id":d["asset_id"],"local_id":d["local_id"],"unit":d["unit"],
                "name":d["name"],"business_category":d["business_category"],
                "entity_type":d["entity_type"],"item_kind":d["item_kind"],
                "chapter":d["chapter"],"revision":d["revision"],
                "source_refs":d["source_refs"],
                "candidate_status":temp_business.normalize_disposition(d.get("disposition"))}
               for d in definitions
               if d["entity_type"] and d["entity_type"] not in temp_business.ENTITY_TABLE_TYPES
               and not temp_business.is_blocked_disposition(d.get("disposition"))
               and (not business_category or d["business_category"]==business_category)
               and (not q or q in d["name"])]
        off=max(0,offset); lim=min(200,max(1,limit))
        return {"items":items[off:off+lim],"total":len(items),"limit":lim,"offset":off,
                "read_only":True,"note":"只读候选业务视图，未创建正式或临时数据库实体"}

app.add_api_route("/api/v2/temp-business/status", temp_business_status, methods=["GET"])
app.add_api_route("/api/v2/temp-business/materialize", temp_business_materialize, methods=["POST"])
app.add_api_route("/api/v2/temp-business/pending", temp_business_pending, methods=["GET"])
app.add_api_route("/api/v2/temp-business/candidate-view", temp_business_candidate_view, methods=["GET"])
