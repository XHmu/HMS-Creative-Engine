import {useEffect,useState,useMemo,useCallback,useRef} from 'react';
import {parseLossless,stringifyLossless} from './losslessJson';

type Api=(path:string,method?:string,body?:unknown)=>Promise<any>;
type Row=Record<string,any>;
type Msg={type:'info'|'error'|'conflict';text:string};

const ENTITY_TYPES=[
  {key:'character',label:'人物'},{key:'profession',label:'职业'},{key:'skill',label:'技能'},
  {key:'equipment',label:'装备'},{key:'item',label:'物品'},{key:'race',label:'种族'},
  {key:'organization',label:'组织'},{key:'faction',label:'势力'},{key:'civilization',label:'文明'},
  {key:'location',label:'地点'},{key:'creature',label:'生物'},{key:'technology',label:'科技'},
  {key:'blueprint',label:'蓝图'},{key:'quest',label:'任务'},{key:'mechanism',label:'机制'},
  {key:'concept',label:'概念'},
];
const VALUE_STATUS:Row={known:'已知',explicit_zero:'明确为零',unknown:'未知',not_provided:'未提供',not_applicable:'不适用',derived:'推导',temporary_unavailable:'暂不可用'};
const ASSERTION:Row={canon_explicit:'原著明确',inference:'推导',fanon_approved:'二创认可',simulation_assumption:'模拟假设',legacy_unknown:'遗留未知'};
const OBS_REVIEW:Row={unreviewed:'未审核',verified:'已核实',disputed:'有争议',rejected:'已否决',superseded:'已取代'};
const DISPOSITION:Row={unreviewed:'未审核',needs_review:'待人工审核',accepted:'已接受',duplicate:'重复',rejected:'已拒绝',unsupported:'不支持'};
const BUSINESS_CATEGORY_LABELS:Row={character:'人物',profession:'职业',ability:'技能/能力',equipment:'装备',item:'物品',skill:'技能',growth:'成长/获得',observation:'观察资料',review:'审核问题',legacy:'遗留',entity_candidate:'候选实体',race:'种族',organization:'组织',faction:'势力',location:'地点',creature:'生物',technology:'科技',quest:'任务',mechanism:'机制',concept:'概念'};
const EVIDENCE_ROLE:Row={supports:'支持',contradicts:'矛盾',context:'背景'};
const VERIFICATION:Row={verified:'已核验',unverified:'未核验',transcribed:'已转录待核对',derived:'推导'};
const DIRECTION:Row={directed:'单向',bidirectional:'双向'};
const CONT_KIND:Row={canon:'原著',fanwork:'二创',original:'原创',legacy_unresolved:'遗留未解析'};
const IDENTITY:Row={candidate:'候选',confirmed:'已确认',retired:'已停用',merged:'已合并',legacy_unresolved:'遗留未解析'};
const SOURCE_TYPE:Row={canon:'原著',derived:'原著推导',fanmade:'原创',modified:'原著改编'};
const CANON_STATUS:Row={verified:'已核实',inferred:'推导',proposed:'待确认',disputed:'有争议',deprecated:'已废弃'};
const PREDICATE_LABELS:Row={level:'等级',name:'名称',title:'头衔',gender:'性别',race:'种族',age:'年龄',birth_date:'出生日期',origin:'出身地',faction:'所属势力',profession:'职业',status:'状态',description:'描述',height:'身高',weight:'体重',stamina:'体力',strength:'力量',agility:'敏捷',spirit:'精神',intelligence:'智力',hp:'生命值',mp:'法力值',luck:'幸运',charm:'魅力'};
const UNKNOWN_STATUSES=new Set(['unknown','not_provided','not_applicable','temporary_unavailable']);

const labelOf=(m:Row,k:any)=>k===null||k===undefined?'—':(m[k]??String(k));
type FieldType='text'|'number'|'boolean'|'null'|'json';
const FIELD_TYPE_OPTIONS:Row={text:'文本',number:'数字',boolean:'布尔',null:'空值',json:'JSON'};
let _fidSeq=0;
function nextFid(){return `f${++_fidSeq}_${Date.now().toString(36)}`}
function detectFieldType(v:any):FieldType{
  if(v===null||v===undefined)return 'null';
  const t=typeof v;
  if(t==='string')return 'text';
  if(t==='number'||t==='bigint')return 'number';
  if(t==='boolean')return 'boolean';
  return 'json';
}
function fieldToRaw(v:any,t:FieldType):string{
  if(t==='null')return v===null||v===undefined?'null':String(v);
  if(v===null||v===undefined)return '';
  if(t==='json')return stringifyLossless(v,null,2);
  if(t==='boolean')return v?'true':'false';
  return String(v);
}
function coerceFieldValue(raw:string,t:FieldType):{ok:true;value:any}|{ok:false;error:string}{
  switch(t){
    case 'text':return{ok:true,value:raw};
    case 'null':{
      const s=raw.trim().toLowerCase();
      if(s===''||s==='null')return{ok:true,value:null};
      return{ok:false,error:'空值类型只能填写 null 或留空'};
    }
    case 'boolean':{
      const s=raw.trim().toLowerCase();
      if(s==='true')return{ok:true,value:true};
      if(s==='false')return{ok:true,value:false};
      return{ok:false,error:'布尔类型只能填写 true 或 false'};
    }
    case 'number':{
      const s=raw.trim();
      if(s==='')return{ok:false,error:'数值不能为空'};
      if(!/^-?\d+(\.\d+)?([eE][+-]?\d+)?$/.test(s))return{ok:false,error:'不是合法数值（仅支持整数与小数）'};
      if(/^-?\d+$/.test(s)&&!Number.isSafeInteger(Number(s)))return{ok:false,error:'该整数超出安全数值范围，保存会丢精度，请改用文本类型保留原文'};
      const n=Number(s);
      if(!Number.isFinite(n))return{ok:false,error:'数值超出可表示范围'};
      if(String(n)!==s)return{ok:false,error:'该写法会改变数值表示（如前导零、尾随零或精度丢失），请改用文本类型保留原文'};
      return{ok:true,value:n};
    }
    case 'json':{
      try{return{ok:true,value:parseLossless(raw)}}catch{return{ok:false,error:'JSON 解析失败，请检查格式'}}
    }
  }
}
function formatObsValue(o:Row):string{
  if(o.value_kind==='unknown'||UNKNOWN_STATUSES.has(o.value_status))return '未知';
  if(o.value_kind==='entity')return o.object_entity_id||'未指定';
  const v=o.value;
  if(v===null||v===undefined)return '未知';
  if(typeof v==='boolean')return v?'是':'否';
  if(typeof v==='object')return stringifyLossless(v);
  return String(v);
}
function continuityName(contId:any,map:Row){return contId?(map[contId]??contId):'—'}

function Pager({offset,limit,total,onChange,label}:{offset:number;limit:number;total:number;onChange:(o:number)=>void;label?:string}){
  const pages=Math.max(1,Math.ceil(total/limit));
  const page=Math.floor(offset/limit)+1;
  const from=total?offset+1:0,to=Math.min(offset+limit,total);
  return <div className="row">
    <span>{label??''}{total?`第 ${from}–${to} 条 / 共 ${total} 条 · 第 ${page}/${pages} 页`:`共 0 条`}</span>
    <span><button className="light" disabled={offset<=0} onClick={()=>onChange(Math.max(0,offset-limit))}>上一页</button> <button className="light" disabled={offset+limit>=total} onClick={()=>onChange(offset+limit)}>下一页</button></span>
  </div>;
}

function Chip({label,count,active,onClick,title}:{label:string;count:number;active:boolean;onClick?:()=>void;title?:string}){
  return <button className={active?'':'light'} style={{margin:'2px'}} onClick={onClick} title={title}>{label} <b>{count}</b></button>;
}
function ObsEvidenceBlock({loading,error,sources,sourceDetail,sourceDetailError,onOpenSource,onCloseSource}:{
  loading:boolean;error:string;sources:Row[];sourceDetail:Row|null;sourceDetailError:string;
  onOpenSource:(id:string)=>void;onCloseSource:()=>void;
}){
  return <div className="inset">
    {loading?<p>加载证据来源…</p>:error?<p className="notice error">证据来源加载失败：{error}</p>:sources.length===0?<p>该观察未关联来源。</p>:
      <div className="tablewrap"><table><thead><tr><th>来源</th><th>章节</th><th>定位</th><th>核验</th><th>证据角色</th><th>字段</th><th></th></tr></thead><tbody>
        {sources.map((s:Row)=><tr key={s.source_id+s.field_path}><td>{s.work_title}<small>{s.source_id}</small></td><td>{s.chapter??'—'}</td><td>{s.locator_short||'—'}</td><td>{labelOf(VERIFICATION,s.verification_status)}</td><td>{labelOf(EVIDENCE_ROLE,s.evidence_role)}</td><td>{s.field_path}</td><td><button className="light" onClick={()=>void onOpenSource(s.source_id)}>来源详情</button></td></tr>)}
      </tbody></table></div>}
    {sourceDetailError&&<p className="notice error">来源详情加载失败：{sourceDetailError}</p>}
    {sourceDetail&&<div className="inset"><h4>来源详情</h4><button className="light" onClick={onCloseSource}>关闭</button>
      <p><b>{sourceDetail.source?.title}</b> <small>{sourceDetail.source?.id}</small> · {sourceDetail.source?.source_type?labelOf(SOURCE_TYPE,sourceDetail.source.source_type):''}</p>
      {sourceDetail.context&&<p>文档：{sourceDetail.context.document_title??'—'} · 版本：{sourceDetail.context.edition??'—'} · 定位：{sourceDetail.context.locator_short??sourceDetail.source?.location??'—'}</p>}
      {sourceDetail.chapters?.length?<div className="tablewrap"><table><thead><tr><th>章节</th><th>标题</th><th>区间</th></tr></thead><tbody>{sourceDetail.chapters.map((c:Row,i:number)=><tr key={i}><td>{c.number}</td><td>{c.title}</td><td>{c.start_offset}–{c.end_offset}</td></tr>)}</tbody></table></div>:<p>无章节信息。</p>}
      <details><summary>原始字段</summary><pre>{stringifyLossless(sourceDetail,null,2)}</pre></details>
    </div>}
  </div>;
}
function CategoryBrowser({facets,loading,error,stagingEnabled,active,onPick,onClear,onClearObs}:{
  facets:Row|null;loading:boolean;error:string;stagingEnabled:boolean;
  active:{entityType:string;continuityId:string;identityStatus:string;disposition:string;kind:string;businessCategory:string;obsReview:string};
  onPick:(section:string,key:string)=>void;onClear:()=>void;onClearObs:()=>void;
}){
  const tlabel=Object.fromEntries(ENTITY_TYPES.map(t=>[t.key,t.label]));
  const anyActive=!!(active.entityType||active.continuityId||active.identityStatus);
  return <details className="inset" open><summary>分类浏览与计数 {anyActive&&<button className="light" style={{marginLeft:8}} onClick={(e)=>{e.stopPropagation();onClear()}}>清除实体筛选</button>}</summary>
    {loading?<p>加载分类统计…</p>:
     error?<p className="notice error">分类统计加载失败：{error}</p>:
     !facets?<p className="notice">暂无分类统计。</p>:<>
    <div className="inset"><b>实体</b> · 共 {facets.entities?.total??0}
      <div>类型：{(facets.entities?.by_type??[]).map((x:Row)=><Chip key={x.key} label={labelOf(tlabel,x.key)} count={x.count} active={active.entityType===x.key} onClick={()=>onPick('type',x.key)} title={x.key}/>)}</div>
      <div>连续性：{(facets.entities?.by_continuity??[]).map((x:Row)=><Chip key={x.id} label={x.name} count={x.count} active={active.continuityId===x.id} onClick={()=>onPick('continuity',x.id)} title={x.id}/>)}</div>
      <div>身份状态：{(facets.entities?.by_identity??[]).map((x:Row)=><Chip key={x.key} label={labelOf(IDENTITY,x.key)} count={x.count} active={active.identityStatus===x.key} onClick={()=>onPick('identity',x.key)} title={x.key}/>)}</div>
    </div>
    {stagingEnabled&&<div className="inset"><b>审核资产</b> · 共 {facets.staging?.total??0}
      <div>业务分类：{(facets.staging?.by_business_category??[]).map((x:Row)=><Chip key={x.key} label={labelOf(BUSINESS_CATEGORY_LABELS,x.key)} count={x.count} active={active.businessCategory===x.key} onClick={()=>onPick('business_category',x.key)} title={x.key}/>)}</div>
      <div>审核状态：{(facets.staging?.by_disposition??[]).map((x:Row)=><Chip key={x.key} label={labelOf(DISPOSITION,x.key)} count={x.count} active={active.disposition===x.key} onClick={()=>onPick('disposition',x.key)} title={x.key}/>)}</div>
      <div>类型：{(facets.staging?.by_kind??[]).map((x:Row)=><Chip key={x.key} label={x.key} count={x.count} active={active.kind===x.key} onClick={()=>onPick('kind',x.key)}/>)}</div>
    </div>}
    <div className="inset"><b>观察记录审核状态</b> · 共 {facets.observations?.total??0}（点击下钻全局观察列表）
      <div>{(facets.observations?.by_review_status??[]).map((x:Row)=><Chip key={x.key} label={labelOf(OBS_REVIEW,x.key)} count={x.count} active={active.obsReview===x.key} onClick={()=>onPick('observation',x.key)} title={x.key}/>)}</div>
      {active.obsReview&&<div><button className="light" style={{margin:'2px'}} onClick={onClearObs}>清除观察筛选</button></div>}
    </div>
    </>}
  </details>;
}

export default function Schema9Catalog({api}:{api:Api}){
  const LIMIT=20,SLIMIT=20;
  const [schema,setSchema]=useState<Row|undefined>();
  const [schemaLoading,setSchemaLoading]=useState(true);
  const [schemaError,setSchemaError]=useState('');
  const [continuities,setContinuities]=useState<Row[]>([]);
  const contMap=useMemo(()=>{const m:Row={};for(const c of continuities)m[c.id]=c.name;return m},[continuities]);
  const [facets,setFacets]=useState<Row|null>(null);
  const [facetsLoading,setFacetsLoading]=useState(false),[facetsError,setFacetsError]=useState('');

  const [q,setQ]=useState(''),[qDeb,setQDeb]=useState('');
  const [entityType,setEntityType]=useState(''),[continuityId,setContinuityId]=useState('');
  const [identityStatus,setIdentityStatus]=useState('');
  const [offset,setOffset]=useState(0);
  const [entities,setEntities]=useState<Row[]>([]),[total,setTotal]=useState(0);
  const [entitiesLoading,setEntitiesLoading]=useState(false),[entitiesError,setEntitiesError]=useState('');

  const [selected,setSelected]=useState<Row|null>(null);
  const [detailError,setDetailError]=useState('');
  const [obs,setObs]=useState<Row[]>([]),[obsLoading,setObsLoading]=useState(false);
  const [obsOffset,setObsOffset]=useState(0),[obsTotal,setObsTotal]=useState(0);
  const [relations,setRelations]=useState<Row[]>([]);
  const [narrative,setNarrative]=useState<Row[]>([]);
  const [narrativeOffset,setNarrativeOffset]=useState(0),[narrativeTotal,setNarrativeTotal]=useState(0);
  const [possessions,setPossessions]=useState<Row|null>(null);
  const [expandedObs,setExpandedObs]=useState<string|null>(null);
  const [obsSources,setObsSources]=useState<Row[]>([]),[sourcesLoading,setSourcesLoading]=useState(false);
  const [sourcesError,setSourcesError]=useState('');
  const [sourceDetail,setSourceDetail]=useState<Row|null>(null);
  const [sourceDetailError,setSourceDetailError]=useState('');
  const [assetError,setAssetError]=useState('');
  const entityReqId=useRef(0),obsReqId=useRef(0),sourceDetailReqId=useRef(0);
  const entityListRef=useRef<HTMLDivElement>(null);

  const [staging,setStaging]=useState<Row[]>([]),[stagingTotal,setStagingTotal]=useState(0);
  const [stagingOffset,setStagingOffset]=useState(0);
  const [sf,setSf]=useState({kind:'',unit:'',disposition:'',q:'',chapter:'',business_category:''});
  const [stagingLoading,setStagingLoading]=useState(false),[stagingError,setStagingError]=useState('');
  const [selectedAsset,setSelectedAsset]=useState<Row|null>(null);
  const [revisions,setRevisions]=useState<Row[]>([]),[revisionsLoading,setRevisionsLoading]=useState(false),[revisionsError,setRevisionsError]=useState('');
  const assetReqId=useRef(0),assetRevReqId=useRef(0),stagingReqId=useRef(0);
  const [fields,setFields]=useState<{fid:string;key:string;value:any;type:FieldType}[]>([]);
  const [keyDrafts,setKeyDrafts]=useState<Record<string,string>>({});
  const [valDrafts,setValDrafts]=useState<Record<string,string>>({});
  const [fieldErrors,setFieldErrors]=useState<Record<string,string>>({});
  const [assetReason,setAssetReason]=useState('');
  const [assetMsg,setAssetMsg]=useState<Msg|null>(null);
  const [assetSaving,setAssetSaving]=useState(false);
  const candidate=useMemo(()=>{const o:Row={};for(const f of fields)o[f.key]=f.value;return o},[fields]);

  const [obsList,setObsList]=useState<Row[]>([]),[obsListLoading,setObsListLoading]=useState(false);
  const [obsListError,setObsListError]=useState('');
  const [obsListOffset,setObsListOffset]=useState(0),[obsListTotal,setObsListTotal]=useState(0);
  const [obsListFilter,setObsListFilter]=useState('');
  const obsListReqId=useRef(0);

  useEffect(()=>{const t=setTimeout(()=>setQDeb(q),350);return ()=>clearTimeout(t)},[q]);
  useEffect(()=>{setOffset(0)},[qDeb,entityType,continuityId,identityStatus]);
  useEffect(()=>{setStagingOffset(0)},[sf]);
  useEffect(()=>{setObsListOffset(0);setObsList([])},[obsListFilter]);

  const loadFacets=useCallback(async()=>{
    setFacetsLoading(true);setFacetsError('');
    try{const f=await api('/v2/catalog/facets');setFacets(f)}
    catch(e:any){setFacetsError(String(e?.message??e))}
    finally{setFacetsLoading(false)}
  },[api]);
  const loadSchema=useCallback(async()=>{
    setSchemaLoading(true);setSchemaError('');
    try{
      const s=await api('/v2/schema');setSchema(s);
      const cs=await api('/v2/continuities').catch(()=>[]as Row[]);
      setContinuities(Array.isArray(cs)?cs:[]);
      void loadFacets();
    }catch(e:any){setSchema(undefined);setContinuities([]);setFacets(null);setSchemaError(e?.status===503?'Schema 9 未就绪，请先完成数据迁移后重试。':String(e?.message??e))}
    finally{setSchemaLoading(false)}
  },[api,loadFacets]);
  useEffect(()=>{void loadSchema()},[loadSchema]);

  useEffect(()=>{
    if(!schema)return;let active=true;
    setEntitiesLoading(true);setEntitiesError('');
    const p=new URLSearchParams();
    if(qDeb)p.set('q',qDeb);if(entityType)p.set('entity_type',entityType);if(continuityId)p.set('continuity_id',continuityId);if(identityStatus)p.set('identity_status',identityStatus);
    p.set('limit',String(LIMIT));p.set('offset',String(offset));
    api('/v2/entities?'+p.toString()).then(r=>{if(active){setEntities(r.items??[]);setTotal(r.total??0)}})
      .catch(e=>{if(active)setEntitiesError(String(e?.message??e))}).finally(()=>{if(active)setEntitiesLoading(false)});
    return ()=>{active=false};
  },[schema,qDeb,entityType,continuityId,identityStatus,offset,api]);

  const loadStaging=useCallback(async()=>{
    if(!schema?.staging_enabled)return;
    const reqId=++stagingReqId.current;
    setStagingLoading(true);setStagingError('');
    try{
      const p=new URLSearchParams();
      if(sf.kind)p.set('kind',sf.kind);if(sf.unit)p.set('unit',sf.unit);if(sf.disposition)p.set('disposition',sf.disposition);if(sf.q)p.set('q',sf.q);if(sf.chapter)p.set('chapter',sf.chapter);if(sf.business_category)p.set('business_category',sf.business_category);
      p.set('limit',String(SLIMIT));p.set('offset',String(stagingOffset));
      const r=await api('/v2/staging/assets?'+p.toString());
      if(reqId!==stagingReqId.current)return;
      setStaging(r.items??[]);setStagingTotal(r.total??0);
    }catch(e:any){if(reqId===stagingReqId.current)setStagingError(String(e?.message??e))}
    finally{if(reqId===stagingReqId.current)setStagingLoading(false)}
  },[schema,sf,stagingOffset,api]);
  useEffect(()=>{void loadStaging()},[loadStaging]);

  useEffect(()=>{
    if(!schema||!obsListFilter)return;let active=true;
    const reqId=++obsListReqId.current;
    setObsListLoading(true);setObsListError('');
    api('/v2/observations?review_status='+encodeURIComponent(obsListFilter)+'&limit='+LIMIT+'&offset='+obsListOffset)
      .then(r=>{if(active&&reqId===obsListReqId.current){setObsList(r.items??[]);setObsListTotal(r.total??0)}})
      .catch(e=>{if(active&&reqId===obsListReqId.current)setObsListError(String(e?.message??e))})
      .finally(()=>{if(active&&reqId===obsListReqId.current)setObsListLoading(false)});
    return ()=>{active=false};
  },[schema,obsListFilter,obsListOffset,api]);

  async function openEntity(id:string){
    const reqId=++entityReqId.current;
    setSelected(null);setDetailError('');
    setObs([]);setObsOffset(0);setObsTotal(0);
    setRelations([]);setNarrative([]);setNarrativeOffset(0);setNarrativeTotal(0);
    setPossessions(null);setExpandedObs(null);setObsSources([]);setSourcesError('');setSourceDetail(null);setSourceDetailError('');sourceDetailReqId.current++;
    try{
      const [e,rel]=await Promise.all([
        api('/v2/entities/'+encodeURIComponent(id)),
        api('/v2/entities/'+encodeURIComponent(id)+'/relations'),
      ]);
      if(reqId!==entityReqId.current)return;
      setSelected(e);setRelations(rel.items??[]);
    }catch(err:any){if(reqId===entityReqId.current)setDetailError(String(err?.message??err))}
  }
  useEffect(()=>{
    if(!selected)return;let active=true;
    setObsLoading(true);
    api('/v2/entities/'+encodeURIComponent(selected.id)+'/observations?limit=200&offset='+obsOffset)
      .then(r=>{if(active){setObs(r.items??[]);setObsTotal(r.total??0)}})
      .catch(e=>{if(active)setDetailError(String(e?.message??e))})
      .finally(()=>{if(active)setObsLoading(false)});
    return ()=>{active=false};
  },[selected?.id,obsOffset,api]);
  useEffect(()=>{
    if(!selected)return;let active=true;
    (async()=>{
      try{const r=await api('/v2/entities/'+encodeURIComponent(selected.id)+'/narrative-events?limit=50&offset='+narrativeOffset);if(active){setNarrative(r.items??[]);setNarrativeTotal(r.total??0)}}catch{}
      if(selected.entity_type==='character'){try{const r=await api('/v2/entities/'+encodeURIComponent(selected.id)+'/possessions');if(active)setPossessions(r)}catch{}}
    })();
    return ()=>{active=false};
  },[selected?.id,narrativeOffset,api]);

  async function toggleObsSources(obsId:string){
    if(expandedObs===obsId){setExpandedObs(null);setObsSources([]);setSourcesError('');setSourceDetail(null);setSourceDetailError('');sourceDetailReqId.current++;return}
    const reqId=++obsReqId.current;
    setExpandedObs(obsId);setSourcesLoading(true);setObsSources([]);setSourcesError('');setSourceDetail(null);setSourceDetailError('');sourceDetailReqId.current++;
    try{const r=await api('/v2/observations/'+encodeURIComponent(obsId)+'/sources');if(reqId!==obsReqId.current)return;setObsSources(Array.isArray(r)?r:[])}
    catch(e:any){if(reqId===obsReqId.current){setObsSources([]);setSourcesError(String(e?.message??e))}}
    finally{if(reqId===obsReqId.current)setSourcesLoading(false)}
  }
  async function openSourceDetail(sourceId:string){
    const reqId=++sourceDetailReqId.current;
    setSourceDetailError('');
    try{const r=await api('/v2/sources/'+encodeURIComponent(sourceId));if(reqId!==sourceDetailReqId.current)return;setSourceDetail(r)}
    catch(e:any){if(reqId===sourceDetailReqId.current){setSourceDetail(null);setSourceDetailError(String(e?.message??e))}}
  }
  function closeSourceDetail(){sourceDetailReqId.current++;setSourceDetail(null);setSourceDetailError('')}

  const loadRevisions=useCallback(async(assetId:string)=>{
    const reqId=++assetRevReqId.current;
    setRevisionsLoading(true);setRevisionsError('');
    try{
      const r=await api('/v2/staging/assets/'+encodeURIComponent(assetId)+'/revisions');
      if(reqId!==assetRevReqId.current)return;
      setRevisions(r.revisions??[]);
    }catch(e:any){if(reqId===assetRevReqId.current)setRevisionsError(String(e?.message??e))}
    finally{if(reqId===assetRevReqId.current)setRevisionsLoading(false)}
  },[api]);
  async function openAsset(id:string){
    const reqId=++assetReqId.current;
    setAssetError('');
    setSelectedAsset(prev=>prev&&prev.asset_id===id?prev:null);
    try{
      const r=await api('/v2/staging/assets/'+encodeURIComponent(id));
      if(reqId!==assetReqId.current)return;
      setSelectedAsset(r.asset);
      const c=r.asset.candidate??{};
      setFields(Object.entries(c).map(([k,v])=>({fid:nextFid(),key:k,value:v,type:detectFieldType(v)})));
      setKeyDrafts({});setValDrafts({});setFieldErrors({});
      setAssetReason(r.asset.reason??'');
      setAssetMsg(null);
      void loadRevisions(id);
    }catch(e:any){if(reqId===assetReqId.current){setAssetMsg(null);setAssetError(String(e?.message??e))}}
  }
  async function reloadAsset(id:string){
    try{
      const r=await api('/v2/staging/assets/'+encodeURIComponent(id));
      setSelectedAsset(prev=>prev&&prev.asset_id===id?{...prev,...r.asset}:r.asset);
      void loadRevisions(id);
    }catch(e:any){setAssetMsg({type:'error',text:String(e?.message??e)})}
  }
  function changeFieldKey(fid:string,typed:string){
    setAssetMsg(null);
    setKeyDrafts(d=>({...d,[fid]:typed}));
    if(typed.trim()===''){setFieldErrors(fe=>({...fe,[fid]:'字段名不能为空'}));return}
    if(fields.some(f=>f.fid!==fid&&f.key===typed)){setFieldErrors(fe=>({...fe,[fid]:`字段名「${typed}」已存在，请勿重复`}));return}
    setFields(fs=>fs.map(f=>f.fid===fid?{...f,key:typed}:f));
    setFieldErrors(fe=>{const n={...fe};delete n[fid];return n});
  }
  function changeFieldValue(fid:string,raw:string){
    setAssetMsg(null);
    setValDrafts(d=>({...d,[fid]:raw}));
    const f=fields.find(x=>x.fid===fid);if(!f)return;
    const r=coerceFieldValue(raw,f.type);
    if(r.ok){setFields(fs=>fs.map(x=>x.fid===fid?{...x,value:r.value}:x));setFieldErrors(fe=>{const n={...fe};delete n[fid];return n})}
    else setFieldErrors(fe=>({...fe,[fid]:r.error}));
  }
  function changeFieldType(fid:string,type:FieldType){
    setAssetMsg(null);
    const f=fields.find(x=>x.fid===fid);if(!f)return;
    const raw=valDrafts[fid]!==undefined?valDrafts[fid]:fieldToRaw(f.value,f.type);
    const r=coerceFieldValue(raw,type);
    setFields(fs=>fs.map(x=>x.fid===fid?{...x,type,value:r.ok?r.value:x.value}:x));
    if(r.ok)setFieldErrors(fe=>{const n={...fe};delete n[fid];return n});
    else setFieldErrors(fe=>({...fe,[fid]:r.error}));
  }
  function removeField(fid:string){
    setAssetMsg(null);
    setFields(fs=>fs.filter(f=>f.fid!==fid));
    setKeyDrafts(d=>{const n={...d};delete n[fid];return n});
    setValDrafts(d=>{const n={...d};delete n[fid];return n});
    setFieldErrors(fe=>{const n={...fe};delete n[fid];return n});
  }
  function addField(){
    setAssetMsg(null);
    const fid=nextFid();
    setFields(fs=>[...fs,{fid,key:'',value:'',type:'text'}]);
    setKeyDrafts(d=>({...d,[fid]:''}));
    setFieldErrors(fe=>({...fe,[fid]:'字段名不能为空'}));
  }
  const candidateValid=fields.every(f=>{
    const k=keyDrafts[f.fid]!==undefined?keyDrafts[f.fid]:f.key;
    return k.trim()!==''&&!fieldErrors[f.fid];
  });

  async function reviewAsset(disposition:string){
    if(!selectedAsset)return;
    if(schema?.mode!=='temp'){setAssetMsg({type:'error',text:'当前为正式环境，审核写入已禁用。'});return}
    if(disposition!=='unreviewed'&&!assetReason.trim()){setAssetMsg({type:'error',text:'审核（待人工审核/接受/重复/拒绝/不支持）必须填写原因。'});return}
    if(!candidateValid){setAssetMsg({type:'error',text:'候选字段有误，请修正后再提交（重名、空字段名或无效类型值均不允许）。'});return}
    setAssetSaving(true);setAssetMsg(null);
    try{
      await api('/v2/staging/assets/'+encodeURIComponent(selectedAsset.asset_id),'PATCH',{expected_revision:selectedAsset.revision??0,candidate,disposition,reason:assetReason||undefined});
      setAssetReason('');
      await loadStaging();await openAsset(selectedAsset.asset_id);
      void loadFacets();
      setAssetMsg({type:'info',text:'审核已提交'});
    }catch(e:any){
      if(e?.status===409){await reloadAsset(selectedAsset.asset_id);setAssetMsg({type:'conflict',text:'修订冲突：该资产已被更新，已载入最新版本；你的未提交修改已保留，请核对后重新提交。'})}
      else setAssetMsg({type:'error',text:String(e?.message??e)});
    }finally{setAssetSaving(false)}
  }

  const obsGroups=useMemo(()=>{const m:Record<string,Row[]>={};for(const o of obs)(m[o.predicate_key]??=[]).push(o);return Object.entries(m)},[obs]);
  const isTemp=schema?.mode==='temp';
  const pickCategory=useCallback((section:string,key:string)=>{
    if(section==='type'){setEntityType(key);setOffset(0);entityListRef.current?.scrollIntoView({behavior:'smooth',block:'start'})}
    else if(section==='continuity'){setContinuityId(key);setOffset(0);entityListRef.current?.scrollIntoView({behavior:'smooth',block:'start'})}
    else if(section==='identity'){setIdentityStatus(key);setOffset(0);entityListRef.current?.scrollIntoView({behavior:'smooth',block:'start'})}
    else if(section==='disposition'){setSf(s=>({...s,disposition:key}))}
    else if(section==='kind'){setSf(s=>({...s,kind:key}))}
    else if(section==='business_category'){setSf(s=>({...s,business_category:s.business_category===key?'':key}))}
    else if(section==='observation'){setObsListFilter(key);setObsListOffset(0)}
  },[]);
  const clearEntityFilters=useCallback(()=>{setQ('');setEntityType('');setContinuityId('');setIdentityStatus('');setOffset(0)},[]);
  const clearObsFilter=useCallback(()=>{setObsListFilter('');setObsList([]);setExpandedObs(null);setObsSources([]);setSourcesError('');setSourceDetail(null);setSourceDetailError('');sourceDetailReqId.current++},[]);
  const facetActive={entityType,continuityId,identityStatus,disposition:sf.disposition,kind:sf.kind,businessCategory:sf.business_category,obsReview:obsListFilter};

  return <section className="box">
    <div className="heading"><div><h2>Schema 9 资料目录</h2><p>查询连续性、统一实体、观察记录与临时审核资产。</p></div><button className="light" onClick={()=>void loadSchema()}>刷新</button></div>
    {schemaError&&<p className="notice error">{schemaError}</p>}
    {schemaLoading&&<p className="notice">正在加载 Schema 9 概览…</p>}
    {schema&&<>
      <div className="inset"><b>{isTemp?'临时环境':'正式环境'}</b><span> · Schema {schema.schema_version} · 目录 {schema.catalog_tables} 表 · 临时审核 {schema.staging_enabled?'已启用':'未启用'}</span>{!isTemp&&<span> · 审核写入已禁用（仅临时环境可写）</span>}</div>

      <CategoryBrowser facets={facets} loading={facetsLoading} error={facetsError} stagingEnabled={!!schema.staging_enabled}
        active={facetActive} onPick={pickCategory} onClear={clearEntityFilters} onClearObs={clearObsFilter}/>

      {obsListFilter&&<details className="inset" open>
        <summary><b>观察记录 · {labelOf(OBS_REVIEW,obsListFilter)}</b> · 共 {obsListTotal} <button className="light" style={{marginLeft:8}} onClick={(e)=>{e.stopPropagation();clearObsFilter()}}>清除观察筛选</button></summary>
        {obsListLoading&&obsList.length===0?<p>加载中…</p>:
         obsListError?<p className="notice error">{obsListError}</p>:
         obsList.length===0?<p>没有匹配的观察记录。</p>:
         <div className="tablewrap"><table><thead><tr><th>主体实体</th><th>谓词</th><th>值</th><th>审核</th><th>章节</th><th></th></tr></thead><tbody>
           {obsList.map((o:Row)=><tr key={o.id}>
             <td>{o.subject_entity_id}</td>
             <td>{labelOf(PREDICATE_LABELS,o.predicate_key)} <small>{o.predicate_key}</small></td>
             <td>{formatObsValue(o)}</td>
             <td>{labelOf(OBS_REVIEW,o.review_status)}</td>
             <td>{o.chapter??'—'}</td>
             <td><button className="light" onClick={()=>void toggleObsSources(o.id)}>证据</button></td>
           </tr>)}
         </tbody></table></div>}
        {expandedObs&&obsList.some((o:Row)=>o.id===expandedObs)&&<ObsEvidenceBlock loading={sourcesLoading} error={sourcesError} sources={obsSources} sourceDetail={sourceDetail} sourceDetailError={sourceDetailError} onOpenSource={openSourceDetail} onCloseSource={closeSourceDetail}/>}
        <Pager offset={obsListOffset} limit={LIMIT} total={obsListTotal} onChange={setObsListOffset} label="观察 · "/>
      </details>}

      <div className="row">
        <label>搜索 <input value={q} onChange={e=>setQ(e.target.value)} placeholder="名称或 ID"/></label>
        <label>实体类型 <select value={entityType} onChange={e=>setEntityType(e.target.value)}><option value="">全部类型</option>{ENTITY_TYPES.map(t=><option key={t.key} value={t.key}>{t.label}</option>)}</select></label>
        <label>连续性 <select value={continuityId} onChange={e=>setContinuityId(e.target.value)}><option value="">全部连续性</option>{continuities.map(c=><option key={c.id} value={c.id}>{c.name}（{labelOf(CONT_KIND,c.kind)}）</option>)}</select></label>
        <label>身份状态 <select value={identityStatus} onChange={e=>setIdentityStatus(e.target.value)}><option value="">全部</option>{Object.entries(IDENTITY).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></label>
        <span>{entitiesLoading?'加载中…':`实体 ${entities.length}/${total}`}</span>
      </div>
      {entitiesError&&<p className="notice error">{entitiesError}</p>}
      <div className="tablewrap" ref={entityListRef}><table><thead><tr><th>名称</th><th>类型</th><th>连续性</th><th>身份状态</th><th>操作</th></tr></thead>
        <tbody>{entitiesLoading&&entities.length===0?<tr><td colSpan={5}>加载中…</td></tr>:
          entities.length===0?<tr><td colSpan={5}>没有匹配的实体。</td></tr>:
          entities.map(item=><tr key={item.id}><td>{item.name}<small>{item.id}</small></td><td>{labelOf(Object.fromEntries(ENTITY_TYPES.map(t=>[t.key,t.label])),item.entity_type)}</td><td>{continuityName(item.continuity_id,contMap)}</td><td>{labelOf(IDENTITY,item.identity_status)}</td><td><button className="light" onClick={()=>void openEntity(item.id)}>查看详情</button></td></tr>)}
        </tbody></table></div>
      <Pager offset={offset} limit={LIMIT} total={total} onChange={setOffset} label="实体 · "/>

      {detailError&&<p className="notice error">{detailError}</p>}
      {selected&&<EntityDetail selected={selected} obs={obs} obsLoading={obsLoading} obsTotal={obsTotal} obsOffset={obsOffset} onObsPage={setObsOffset}
        relations={relations} narrative={narrative} narrativeTotal={narrativeTotal} narrativeOffset={narrativeOffset} onNarrativePage={setNarrativeOffset} possessions={possessions}
        contMap={contMap} obsGroups={obsGroups} expandedObs={expandedObs} obsSources={obsSources} sourcesLoading={sourcesLoading} sourcesError={sourcesError} sourceDetail={sourceDetail} sourceDetailError={sourceDetailError}
        onToggleSources={toggleObsSources} onOpenSource={openSourceDetail} onCloseSource={closeSourceDetail} onBack={()=>setSelected(null)}/>}

      {schema.staging_enabled&&<>
        <details className="inset" open><summary>临时审核资产 {stagingTotal}</summary>
          <div className="row">
            <label>业务分类 <select value={sf.business_category} onChange={e=>setSf(s=>({...s,business_category:e.target.value}))}><option value="">全部分类</option>{(facets?.staging?.by_business_category??[]).map((x:Row)=><option key={x.key} value={x.key}>{labelOf(BUSINESS_CATEGORY_LABELS,x.key)}（{x.count}）</option>)}</select></label>
            <label>批次 <select value={sf.unit} onChange={e=>setSf(s=>({...s,unit:e.target.value}))}><option value="">全部批次</option>{(facets?.staging?.by_unit??[]).map((x:Row)=><option key={x.key} value={x.key}>{x.key}（{x.count}）</option>)}</select></label>
            <label>章节 <input value={sf.chapter} onChange={e=>setSf(s=>({...s,chapter:e.target.value}))} placeholder="如 701"/></label>
            <label>类型 <input value={sf.kind} onChange={e=>setSf(s=>({...s,kind:e.target.value}))} placeholder="如 entity_candidate"/></label>
            <label>状态 <select value={sf.disposition} onChange={e=>setSf(s=>({...s,disposition:e.target.value}))}><option value="">全部</option>{Object.entries(DISPOSITION).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></label>
            <label>搜索 <input value={sf.q} onChange={e=>setSf(s=>({...s,q:e.target.value}))} placeholder="中文名称/内容/ID/local_id"/></label>
          </div>
          {stagingError&&<p className="notice error">{stagingError}</p>}
          {assetError&&<p role="alert" className="notice error">审核资产加载失败：{assetError}</p>}
          <div className="tablewrap"><table><thead><tr><th>名称</th><th>资产</th><th>分类</th><th>单元</th><th>修订</th><th>状态</th><th>操作</th></tr></thead>
            <tbody>{stagingLoading&&staging.length===0?<tr><td colSpan={7}>加载中…</td></tr>:
              staging.length===0?<tr><td colSpan={7}>没有匹配的审核资产。</td></tr>:
              staging.map(item=><tr key={item.asset_id}><td>{item.name||'—'}</td><td>{item.local_id}<small>{item.asset_id}</small></td><td>{labelOf(BUSINESS_CATEGORY_LABELS,item.business_category)}</td><td>{item.unit??'—'}</td><td>{item.revision??'—'}</td><td>{labelOf(DISPOSITION,item.disposition)}</td><td><button className="light" onClick={()=>{setAssetMsg(null);void openAsset(item.asset_id)}}>查看</button></td></tr>)}
            </tbody></table></div>
          <Pager offset={stagingOffset} limit={SLIMIT} total={stagingTotal} onChange={setStagingOffset} label="资产 · "/>
        </details>
        {selectedAsset&&<StagingAssetDetail asset={selectedAsset} fields={fields} keyDrafts={keyDrafts} valDrafts={valDrafts} fieldErrors={fieldErrors} candidateValid={candidateValid} assetReason={assetReason} assetMsg={assetMsg} assetSaving={assetSaving} isTemp={isTemp}
          revisions={revisions} revisionsLoading={revisionsLoading} revisionsError={revisionsError}
          onReason={setAssetReason} onChangeKey={changeFieldKey} onChangeValue={changeFieldValue} onChangeType={changeFieldType} onRemoveField={removeField} onAddField={addField} onReview={reviewAsset} onReload={()=>openAsset(selectedAsset.asset_id)} onClose={()=>{setSelectedAsset(null);setRevisions([]);setRevisionsError('')}}/>}
      </>}
    </>}
  </section>;
}

function EntityDetail(props:any){
  const {selected,obs,obsLoading,obsTotal,obsOffset,onObsPage,relations,narrative,narrativeTotal,narrativeOffset,onNarrativePage,possessions,contMap,obsGroups,expandedObs,obsSources,sourcesLoading,sourcesError,sourceDetail,sourceDetailError,onToggleSources,onOpenSource,onCloseSource,onBack}=props;
  const tlabel=Object.fromEntries(ENTITY_TYPES.map((t:any)=>[t.key,t.label]));
  return <details className="inset" open>
    <summary><b>{selected.name}</b> · {labelOf(tlabel,selected.entity_type)} · 观察 {obsTotal} · 关系 {relations.length} <button className="light" onClick={onBack}>关闭</button></summary>
    <div className="twocol">
      <p>名称：<b>{selected.name}</b> <small>{selected.id}</small></p>
      <p>类型：{labelOf(tlabel,selected.entity_type)}（{selected.entity_type}）</p>
      <p>连续性：{continuityName(selected.continuity_id,contMap)}</p>
      <p>身份状态：{labelOf(IDENTITY,selected.identity_status)}</p>
      <p>来源：{labelOf(SOURCE_TYPE,selected.source_type)} · 核实：{labelOf(CANON_STATUS,selected.canon_status)}</p>
      <p>状态：{selected.status??'—'} · 版本：{selected.current_version??'—'}</p>
    </div>
    {selected.description&&<p className="inset">{selected.description}</p>}

    {obsLoading?<p>加载观察记录…</p>:
    obsGroups.length===0?<p className="notice">暂无观察记录。</p>:
    <details open><summary>观察记录 {obsTotal}</summary>
      {obsGroups.map(([pk,items]:[string,Row[]])=><div key={pk} className="inset">
        <h4>{labelOf(PREDICATE_LABELS,pk)} <small>{pk} · {items.length} 条</small></h4>
        <div className="tablewrap"><table><thead><tr><th>值</th><th>状态</th><th>断言</th><th>审核</th><th>单位</th><th>章节</th><th></th></tr></thead><tbody>
          {items.map((o:Row)=><tr key={o.id}>
            <td>{formatObsValue(o)}</td><td>{labelOf(VALUE_STATUS,o.value_status)}</td><td>{labelOf(ASSERTION,o.assertion_kind)}</td><td>{labelOf(OBS_REVIEW,o.review_status)}</td><td>{o.unit||'—'}</td><td>{o.chapter??'—'}</td>
            <td><button className="light" onClick={()=>void onToggleSources(o.id)}>证据</button></td>
          </tr>)}
        </tbody></table></div>
        {expandedObs!==null&&items.some((o:Row)=>o.id===expandedObs)&&<ObsEvidenceBlock loading={sourcesLoading} error={sourcesError} sources={obsSources} sourceDetail={sourceDetail} sourceDetailError={sourceDetailError} onOpenSource={onOpenSource} onCloseSource={onCloseSource}/>}
      </div>)}
      <Pager offset={obsOffset} limit={200} total={obsTotal} onChange={onObsPage} label="观察 · "/>
    </details>}

    {relations.length>0&&<details open><summary>关系 {relations.length}</summary>
      <div className="tablewrap"><table><thead><tr><th>关系</th><th>方向</th><th>对方</th><th>断言</th><th>审核</th><th>章节</th></tr></thead><tbody>
        {relations.map((r:Row)=><tr key={r.id}><td>{r.relation_type}</td><td>{labelOf(DIRECTION,r.direction)}</td><td>{r.source_entity_id===selected.id?r.target_name:r.source_name} <small>{r.source_entity_id===selected.id?r.target_entity_id:r.source_entity_id}</small></td><td>{labelOf(ASSERTION,r.assertion_kind)}</td><td>{labelOf(OBS_REVIEW,r.review_status)}</td><td>{r.first_chapter??'—'}{r.last_chapter?`–${r.last_chapter}`:''}</td></tr>)}
      </tbody></table></div>
    </details>}

    <details><summary>叙事事件 {narrativeTotal}</summary>
      {narrative.length===0?<p className="notice">暂无叙事事件。</p>:
      <div className="tablewrap"><table><thead><tr><th>类型</th><th>章节</th><th>参与者</th><th>时间</th></tr></thead><tbody>
        {narrative.map((e:Row)=><tr key={e.id}><td>{e.event_type??e.kind??'—'}</td><td>{e.chapter??'—'}</td><td>{(e.participants??[]).map((p:Row)=>`${p.entity_id}(${p.role})`).join('，')||'—'}</td><td>{e.created_at??'—'}</td></tr>)}
      </tbody></table></div>}
      <Pager offset={narrativeOffset} limit={50} total={narrativeTotal} onChange={onNarrativePage} label="叙事 · "/>
    </details>

    {possessions&&(possessions.instances?.length>0||possessions.observations?.length>0)&&<details><summary>持有物 {possessions.instances?.length??0} · 持有观察 {possessions.observations?.length??0}</summary>
      {possessions.instances?.length>0&&<div className="tablewrap"><table><thead><tr><th>持有物</th><th>章节</th></tr></thead><tbody>{possessions.instances.map((p:Row)=><tr key={p.id}><td>{p.item_name??p.item_id??p.id}</td><td>{p.chapter??'—'}</td></tr>)}</tbody></table></div>}
      {possessions.observations?.length>0&&<div className="tablewrap"><table><thead><tr><th>观察</th><th>谓词</th><th>值</th></tr></thead><tbody>{possessions.observations.map((o:Row)=><tr key={o.id}><td>{o.id}</td><td>{o.predicate_key}</td><td>{formatObsValue(o)}</td></tr>)}</tbody></table></div>}
    </details>}

    <details><summary>原始字段</summary><pre>{stringifyLossless(selected,null,2)}</pre></details>
  </details>;
}

function StagingAssetDetail(props:any){
  const {asset,fields,keyDrafts,valDrafts,fieldErrors,candidateValid,assetReason,assetMsg,assetSaving,isTemp,revisions,revisionsLoading,revisionsError,onReason,onChangeKey,onChangeValue,onChangeType,onRemoveField,onAddField,onReview,onReload,onClose}=props;
  return <details className="inset" open>
    <summary>审核资产详情 · {asset.asset_id} <button className="light" onClick={onClose}>关闭</button></summary>
    <p>原始记录只读保留：<b>{asset.local_id}</b> · {asset.kind} · {asset.unit??'—'} · 修订 {asset.revision??0} · 当前状态 {labelOf(DISPOSITION,asset.disposition)}</p>
    {assetMsg&&<p className={'notice '+(assetMsg.type==='error'?'error':assetMsg.type==='conflict'?'error':'')}>{assetMsg.text}{assetMsg.type==='conflict'&&<><button className="light" onClick={onReload}>重新载入最新版本</button></>}</p>}
    <details><summary>原始 payload（只读）</summary><pre>{stringifyLossless(asset.original_payload??{},null,2)}</pre></details>
    <h4>候选字段{isTemp?'（可编辑）':'（只读）'}</h4>
    {isTemp&&<p className="notice">每个字段可显式选择类型（文本/数字/布尔/空值/JSON），未切换时保留原有类型，不会自动转换。</p>}
    {!candidateValid&&<p className="notice error">候选字段存在错误（重名、空字段名或类型值无效），修正后才能提交。</p>}
    <div className="form">
      {fields.map((f:any)=>{
        const keyText=keyDrafts[f.fid]!==undefined?keyDrafts[f.fid]:f.key;
        const valText=valDrafts[f.fid]!==undefined?valDrafts[f.fid]:fieldToRaw(f.value,f.type);
        const err=fieldErrors[f.fid];
        const complex=f.type==='json';
        return <div className="inlineform" key={f.fid}>
          <input aria-label="字段名" value={keyText} onChange={e=>onChangeKey(f.fid,e.target.value)} placeholder="字段名" disabled={!isTemp}/>
          {isTemp&&<select aria-label="字段类型" value={f.type} onChange={e=>onChangeType(f.fid,e.target.value)} title="显式选择类型，避免自动转换">
            {Object.entries(FIELD_TYPE_OPTIONS).map(([k,v])=><option key={k} value={k}>{v}</option>)}
          </select>}
          {complex
            ? <textarea rows={3} value={valText} onChange={e=>onChangeValue(f.fid,e.target.value)} placeholder="JSON" disabled={!isTemp}/>
            : <input aria-label="字段值" value={valText} onChange={e=>onChangeValue(f.fid,e.target.value)} placeholder="值" disabled={!isTemp}/>}
          <button className="light" onClick={()=>onRemoveField(f.fid)} disabled={!isTemp}>删除</button>
          {err&&<span className="notice error" style={{margin:0}}>{err}</span>}
        </div>;
      })}
      {isTemp&&<button className="light" onClick={onAddField}>+ 添加字段</button>}
    </div>
    {isTemp?<>
      <div className="row"><label>审核原因 <input value={assetReason} onChange={e=>onReason(e.target.value)} placeholder="审核必填（未审核除外）"/></label><span>除「未审核」外均需填写原因（对齐数据库约束）</span></div>
      <div className="row">
        <button disabled={assetSaving} onClick={()=>void onReview('accepted')}>接受</button>
        <button className="light" disabled={assetSaving} onClick={()=>void onReview('needs_review')}>待人工审核</button>
        <button className="light" disabled={assetSaving} onClick={()=>void onReview('duplicate')}>重复</button>
        <button className="light" disabled={assetSaving} onClick={()=>void onReview('unsupported')}>不支持</button>
        <button className="light" disabled={assetSaving} onClick={()=>void onReview('rejected')}>拒绝</button>
        <button className="light" onClick={onReload}>重新载入</button>
      </div>
    </>:<p className="notice">当前为正式环境，审核写入已禁用；仅可查看候选与原始记录。</p>}
    <details open><summary>修订历史 {revisions.length}</summary>
      {revisionsLoading?<p>加载修订历史…</p>:
      revisionsError?<p className="notice error">修订历史加载失败：{revisionsError}</p>:
      revisions.length===0?<p className="notice">暂无修订记录。</p>:
      <div className="tablewrap"><table><thead><tr><th>修订</th><th>状态</th><th>原因</th><th>编辑者</th><th>编辑时间</th><th>候选快照</th></tr></thead><tbody>
        {[...revisions].reverse().map((r:Row)=><tr key={r.revision}>
          <td>#{r.revision}</td><td>{labelOf(DISPOSITION,r.disposition)}</td><td>{r.reason??'—'}</td><td>{r.edited_by??'—'}</td><td>{r.edited_at??'—'}</td>
          <td><details><summary>展开</summary><pre>{stringifyLossless(r.candidate??{},null,2)}</pre></details></td>
        </tr>)}
      </tbody></table></div>}
    </details>
  </details>;
}
