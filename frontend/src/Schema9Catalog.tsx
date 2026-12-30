import {useEffect,useState,useMemo,useCallback} from 'react';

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
const EVIDENCE_ROLE:Row={supports:'支持',contradicts:'矛盾',context:'背景'};
const VERIFICATION:Row={verified:'已核验',unverified:'未核验',transcribed:'已转录待核对',derived:'推导'};
const DIRECTION:Row={directed:'单向',bidirectional:'双向'};
const CONT_KIND:Row={canon:'原著',fanwork:'二创',original:'原创',legacy_unresolved:'遗留未解析'};
const IDENTITY:Row={candidate:'候选',confirmed:'已确认',retired:'已停用',merged:'已合并'};
const SOURCE_TYPE:Row={canon:'原著',derived:'原著推导',fanmade:'原创',modified:'原著改编'};
const CANON_STATUS:Row={verified:'已核实',inferred:'推导',proposed:'待确认',disputed:'有争议',deprecated:'已废弃'};
const PREDICATE_LABELS:Row={level:'等级',name:'名称',title:'头衔',gender:'性别',race:'种族',age:'年龄',birth_date:'出生日期',origin:'出身地',faction:'所属势力',profession:'职业',status:'状态',description:'描述',height:'身高',weight:'体重',stamina:'体力',strength:'力量',agility:'敏捷',spirit:'精神',intelligence:'智力',hp:'生命值',mp:'法力值',luck:'幸运',charm:'魅力'};
const UNKNOWN_STATUSES=new Set(['unknown','not_provided','not_applicable','temporary_unavailable']);
const TERMINAL_DISP=new Set(['accepted','duplicate','rejected','unsupported']);

const labelOf=(m:Row,k:any)=>k===null||k===undefined?'—':(m[k]??String(k));
function parseScalar(raw:string):any{if(raw==='')return '';try{return JSON.parse(raw)}catch{return raw}}
function formatObsValue(o:Row):string{
  if(o.value_kind==='unknown'||UNKNOWN_STATUSES.has(o.value_status))return '未知';
  if(o.value_kind==='entity')return o.object_entity_id||'未指定';
  const v=o.value;
  if(v===null||v===undefined)return '未知';
  if(typeof v==='boolean')return v?'是':'否';
  if(typeof v==='object')return JSON.stringify(v);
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

export default function Schema9Catalog({api}:{api:Api}){
  const LIMIT=20,SLIMIT=20;
  const [schema,setSchema]=useState<Row|undefined>();
  const [schemaLoading,setSchemaLoading]=useState(true);
  const [schemaError,setSchemaError]=useState('');
  const [continuities,setContinuities]=useState<Row[]>([]);
  const contMap=useMemo(()=>{const m:Row={};for(const c of continuities)m[c.id]=c.name;return m},[continuities]);

  const [q,setQ]=useState(''),[qDeb,setQDeb]=useState('');
  const [entityType,setEntityType]=useState(''),[continuityId,setContinuityId]=useState('');
  const [offset,setOffset]=useState(0);
  const [entities,setEntities]=useState<Row[]>([]),[total,setTotal]=useState(0);
  const [entitiesLoading,setEntitiesLoading]=useState(false),[entitiesError,setEntitiesError]=useState('');

  const [selected,setSelected]=useState<Row|null>(null);
  const [detailError,setDetailError]=useState('');
  const [obs,setObs]=useState<Row[]>([]),[obsLoading,setObsLoading]=useState(false);
  const [relations,setRelations]=useState<Row[]>([]);
  const [narrative,setNarrative]=useState<Row[]>([]);
  const [possessions,setPossessions]=useState<Row|null>(null);
  const [expandedObs,setExpandedObs]=useState<string|null>(null);
  const [obsSources,setObsSources]=useState<Row[]>([]),[sourcesLoading,setSourcesLoading]=useState(false);
  const [sourceDetail,setSourceDetail]=useState<Row|null>(null);

  const [staging,setStaging]=useState<Row[]>([]),[stagingTotal,setStagingTotal]=useState(0);
  const [stagingOffset,setStagingOffset]=useState(0);
  const [sf,setSf]=useState({kind:'',unit:'',disposition:'',q:''});
  const [stagingLoading,setStagingLoading]=useState(false),[stagingError,setStagingError]=useState('');
  const [selectedAsset,setSelectedAsset]=useState<Row|null>(null);
  const [candidate,setCandidate]=useState<Row|null>(null);
  const [drafts,setDrafts]=useState<Record<string,string>>({});
  const [assetReason,setAssetReason]=useState('');
  const [assetMsg,setAssetMsg]=useState<Msg|null>(null);
  const [assetSaving,setAssetSaving]=useState(false);

  useEffect(()=>{const t=setTimeout(()=>setQDeb(q),350);return ()=>clearTimeout(t)},[q]);
  useEffect(()=>{setOffset(0)},[qDeb,entityType,continuityId]);
  useEffect(()=>{setStagingOffset(0)},[sf]);

  const loadSchema=useCallback(async()=>{
    setSchemaLoading(true);setSchemaError('');
    try{
      const s=await api('/v2/schema');setSchema(s);
      const cs=await api('/v2/continuities').catch(()=>[]as Row[]);
      setContinuities(Array.isArray(cs)?cs:[]);
    }catch(e:any){setSchema(undefined);setContinuities([]);setSchemaError(e?.status===503?'Schema 9 未就绪，请先完成数据迁移后重试。':String(e?.message??e))}
    finally{setSchemaLoading(false)}
  },[api]);
  useEffect(()=>{void loadSchema()},[loadSchema]);

  useEffect(()=>{
    if(!schema)return;let active=true;
    setEntitiesLoading(true);setEntitiesError('');
    const p=new URLSearchParams();
    if(qDeb)p.set('q',qDeb);if(entityType)p.set('entity_type',entityType);if(continuityId)p.set('continuity_id',continuityId);
    p.set('limit',String(LIMIT));p.set('offset',String(offset));
    api('/v2/entities?'+p.toString()).then(r=>{if(active){setEntities(r.items??[]);setTotal(r.total??0)}})
      .catch(e=>{if(active)setEntitiesError(String(e?.message??e))}).finally(()=>{if(active)setEntitiesLoading(false)});
    return ()=>{active=false};
  },[schema,qDeb,entityType,continuityId,offset,api]);

  const loadStaging=useCallback(async()=>{
    if(!schema?.staging_enabled)return;
    setStagingLoading(true);setStagingError('');
    try{
      const p=new URLSearchParams();
      if(sf.kind)p.set('kind',sf.kind);if(sf.unit)p.set('unit',sf.unit);if(sf.disposition)p.set('disposition',sf.disposition);if(sf.q)p.set('q',sf.q);
      p.set('limit',String(SLIMIT));p.set('offset',String(stagingOffset));
      const r=await api('/v2/staging/assets?'+p.toString());
      setStaging(r.items??[]);setStagingTotal(r.total??0);
    }catch(e:any){setStagingError(String(e?.message??e))}finally{setStagingLoading(false)}
  },[schema,sf,stagingOffset,api]);
  useEffect(()=>{void loadStaging()},[loadStaging]);

  async function openEntity(id:string){
    setSelected(null);setDetailError('');setObsLoading(true);setObs([]);setRelations([]);setNarrative([]);setPossessions(null);setExpandedObs(null);setSourceDetail(null);
    try{
      const [e,o,rel]=await Promise.all([
        api('/v2/entities/'+encodeURIComponent(id)),
        api('/v2/entities/'+encodeURIComponent(id)+'/observations?limit=200'),
        api('/v2/entities/'+encodeURIComponent(id)+'/relations'),
      ]);
      setSelected(e);setObs(o.items??[]);setRelations(rel.items??[]);
    }catch(err:any){setDetailError(String(err?.message??err))}finally{setObsLoading(false)}
  }
  useEffect(()=>{
    if(!selected)return;let active=true;
    (async()=>{
      try{const r=await api('/v2/entities/'+encodeURIComponent(selected.id)+'/narrative-events?limit=50');if(active)setNarrative(r.items??[])}catch{}
      if(selected.entity_type==='character'){try{const r=await api('/v2/entities/'+encodeURIComponent(selected.id)+'/possessions');if(active)setPossessions(r)}catch{}}
    })();
    return ()=>{active=false};
  },[selected?.id,api]);

  async function toggleObsSources(obsId:string){
    if(expandedObs===obsId){setExpandedObs(null);setObsSources([]);return}
    setExpandedObs(obsId);setSourcesLoading(true);setObsSources([]);
    try{const r=await api('/v2/observations/'+encodeURIComponent(obsId)+'/sources');setObsSources(Array.isArray(r)?r:[])}
    catch(e:any){setObsSources([])}finally{setSourcesLoading(false)}
  }
  async function openSourceDetail(sourceId:string){
    try{const r=await api('/v2/sources/'+encodeURIComponent(sourceId));setSourceDetail(r)}catch{setSourceDetail(null)}
  }

  async function openAsset(id:string){
    try{
      const r=await api('/v2/staging/assets/'+encodeURIComponent(id));
      setSelectedAsset(r.asset);setCandidate(r.asset.candidate?{...r.asset.candidate}:{});setDrafts({});setAssetReason(r.asset.reason??'');
    }catch(e:any){setAssetMsg({type:'error',text:String(e?.message??e)})}
  }
  function setField(k:string,raw:string){setCandidate(c=>c?{...c,[k]:parseScalar(raw)}:c)}
  function removeField(k:string){setDrafts(d=>{const n={...d};delete n[k];return n});setCandidate(c=>{if(!c)return c;const n:Row={};for(const[key,v]of Object.entries(c))if(key!==k)n[key]=v;return n})}
  function renameKey(oldK:string,newK:string){
    setCandidate(c=>{if(!c||oldK===newK)return c;const n:Row={};for(const[k,v]of Object.entries(c))n[k===oldK?newK:k]=v;return n});
    setDrafts(d=>{if(!d[oldK])return d;const n={...d};const v=n[oldK];delete n[oldK];if(newK)n[newK]=v;return n});
  }
  function editComplex(k:string,text:string){try{const parsed=JSON.parse(text);setDrafts(d=>{const n={...d};delete n[k];return n});setCandidate(c=>c?{...c,[k]:parsed}:c)}catch{setDrafts(d=>({...d,[k]:text}))}}
  function addField(){setCandidate(c=>({...(c??{}),'':''}))}
  const candidateValid=candidate?Object.keys(drafts).length===0&&Object.keys(candidate).every(k=>k.trim()):false;

  async function reviewAsset(disposition:string){
    if(!selectedAsset)return;
    if(schema?.mode!=='temp'){setAssetMsg({type:'error',text:'当前为正式环境，审核写入已禁用。'});return}
    if(TERMINAL_DISP.has(disposition)&&!assetReason.trim()){setAssetMsg({type:'error',text:'终态审核（接受/重复/拒绝/不支持）必须填写原因。'});return}
    if(!candidateValid||!candidate){setAssetMsg({type:'error',text:'候选字段存在无效 JSON 或空字段名，请修正后再提交。'});return}
    setAssetSaving(true);setAssetMsg(null);
    try{
      await api('/v2/staging/assets/'+encodeURIComponent(selectedAsset.asset_id),'PATCH',{expected_revision:selectedAsset.revision,candidate,disposition,reason:assetReason||undefined});
      setAssetReason('');
      await loadStaging();await openAsset(selectedAsset.asset_id);
      setAssetMsg({type:'info',text:'审核已提交'});
    }catch(e:any){
      setAssetSaving(false);
      if(e?.status===409){await openAsset(selectedAsset.asset_id);setAssetMsg({type:'conflict',text:'修订冲突：该资产已被更新，已载入最新版本，请核对后重新提交。'})}
      else setAssetMsg({type:'error',text:String(e?.message??e)});
    }
  }

  const obsGroups=useMemo(()=>{const m:Record<string,Row[]>={};for(const o of obs)(m[o.predicate_key]??=[]).push(o);return Object.entries(m)},[obs]);
  const isTemp=schema?.mode==='temp';

  return <section className="box">
    <div className="heading"><div><h2>Schema 9 资料目录</h2><p>查询连续性、统一实体、观察记录与临时审核资产。</p></div><button className="light" onClick={()=>void loadSchema()}>刷新</button></div>
    {schemaError&&<p className="notice error">{schemaError}</p>}
    {schemaLoading&&<p className="notice">正在加载 Schema 9 概览…</p>}
    {schema&&<>
      <div className="inset"><b>{isTemp?'临时环境':'正式环境'}</b><span> · Schema {schema.schema_version} · 目录 {schema.catalog_tables} 表 · 临时审核 {schema.staging_enabled?'已启用':'未启用'}</span>{!isTemp&&<span> · 审核写入已禁用（仅临时环境可写）</span>}</div>

      <div className="row">
        <label>搜索 <input value={q} onChange={e=>setQ(e.target.value)} placeholder="名称或 ID"/></label>
        <label>实体类型 <select value={entityType} onChange={e=>setEntityType(e.target.value)}><option value="">全部类型</option>{ENTITY_TYPES.map(t=><option key={t.key} value={t.key}>{t.label}</option>)}</select></label>
        <label>连续性 <select value={continuityId} onChange={e=>setContinuityId(e.target.value)}><option value="">全部连续性</option>{continuities.map(c=><option key={c.id} value={c.id}>{c.name}（{labelOf(CONT_KIND,c.kind)}）</option>)}</select></label>
        <span>{entitiesLoading?'加载中…':`实体 ${entities.length}/${total}`}</span>
      </div>
      {entitiesError&&<p className="notice error">{entitiesError}</p>}
      <div className="tablewrap"><table><thead><tr><th>名称</th><th>类型</th><th>连续性</th><th>身份状态</th><th>操作</th></tr></thead>
        <tbody>{entitiesLoading&&entities.length===0?<tr><td colSpan={5}>加载中…</td></tr>:
          entities.length===0?<tr><td colSpan={5}>没有匹配的实体。</td></tr>:
          entities.map(item=><tr key={item.id}><td>{item.name}<small>{item.id}</small></td><td>{labelOf(Object.fromEntries(ENTITY_TYPES.map(t=>[t.key,t.label])),item.entity_type)}</td><td>{continuityName(item.continuity_id,contMap)}</td><td>{labelOf(IDENTITY,item.identity_status)}</td><td><button className="light" onClick={()=>void openEntity(item.id)}>查看详情</button></td></tr>)}
        </tbody></table></div>
      <Pager offset={offset} limit={LIMIT} total={total} onChange={setOffset} label="实体 · "/>

      {detailError&&<p className="notice error">{detailError}</p>}
      {selected&&<EntityDetail selected={selected} obs={obs} obsLoading={obsLoading} relations={relations} narrative={narrative} possessions={possessions}
        contMap={contMap} obsGroups={obsGroups} expandedObs={expandedObs} obsSources={obsSources} sourcesLoading={sourcesLoading} sourceDetail={sourceDetail}
        onToggleSources={toggleObsSources} onOpenSource={openSourceDetail} onCloseSource={()=>setSourceDetail(null)} onBack={()=>setSelected(null)}/>}

      {schema.staging_enabled&&<>
        <details className="inset" open><summary>临时审核资产 {stagingTotal}</summary>
          <div className="row">
            <label>类型 <input value={sf.kind} onChange={e=>setSf(s=>({...s,kind:e.target.value}))} placeholder="如 candidate"/></label>
            <label>单元 <input value={sf.unit} onChange={e=>setSf(s=>({...s,unit:e.target.value}))} placeholder="unit"/></label>
            <label>状态 <select value={sf.disposition} onChange={e=>setSf(s=>({...s,disposition:e.target.value}))}><option value="">全部</option>{Object.entries(DISPOSITION).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></label>
            <label>搜索 <input value={sf.q} onChange={e=>setSf(s=>({...s,q:e.target.value}))} placeholder="资产 ID 或 local_id"/></label>
          </div>
          {stagingError&&<p className="notice error">{stagingError}</p>}
          <div className="tablewrap"><table><thead><tr><th>资产</th><th>类型</th><th>单元</th><th>修订</th><th>状态</th><th>操作</th></tr></thead>
            <tbody>{stagingLoading&&staging.length===0?<tr><td colSpan={6}>加载中…</td></tr>:
              staging.length===0?<tr><td colSpan={6}>没有匹配的审核资产。</td></tr>:
              staging.map(item=><tr key={item.asset_id}><td>{item.local_id}<small>{item.asset_id}</small></td><td>{item.kind}</td><td>{item.unit??'—'}</td><td>{item.revision??'—'}</td><td>{labelOf(DISPOSITION,item.disposition)}</td><td><button className="light" onClick={()=>{setAssetMsg(null);void openAsset(item.asset_id)}}>查看</button></td></tr>)}
            </tbody></table></div>
          <Pager offset={stagingOffset} limit={SLIMIT} total={stagingTotal} onChange={setStagingOffset} label="资产 · "/>
        </details>
        {selectedAsset&&<StagingAssetDetail asset={selectedAsset} candidate={candidate} drafts={drafts} candidateValid={candidateValid} assetReason={assetReason} assetMsg={assetMsg} assetSaving={assetSaving} isTemp={isTemp}
          onReason={setAssetReason} onSetField={setField} onRemoveField={removeField} onRenameKey={renameKey} onEditComplex={editComplex} onAddField={addField} onReview={reviewAsset} onReload={()=>openAsset(selectedAsset.asset_id)} onClose={()=>setSelectedAsset(null)}/>}
      </>}
    </>}
  </section>;
}

function EntityDetail(props:any){
  const {selected,obs,obsLoading,relations,narrative,possessions,contMap,obsGroups,expandedObs,obsSources,sourcesLoading,sourceDetail,onToggleSources,onOpenSource,onCloseSource,onBack}=props;
  const tlabel=Object.fromEntries(ENTITY_TYPES.map((t:any)=>[t.key,t.label]));
  return <details className="inset" open>
    <summary><b>{selected.name}</b> · {labelOf(tlabel,selected.entity_type)} · 观察 {obs.length} · 关系 {relations.length} <button className="light" onClick={onBack}>关闭</button></summary>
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
    <details open><summary>观察记录 {obs.length}</summary>
      {obsGroups.map(([pk,items]:[string,Row[]])=><div key={pk} className="inset">
        <h4>{labelOf(PREDICATE_LABELS,pk)} <small>{pk} · {items.length} 条</small></h4>
        <div className="tablewrap"><table><thead><tr><th>值</th><th>状态</th><th>断言</th><th>审核</th><th>单位</th><th>章节</th><th></th></tr></thead><tbody>
          {items.map((o:Row)=><tr key={o.id}>
            <td>{formatObsValue(o)}</td><td>{labelOf(VALUE_STATUS,o.value_status)}</td><td>{labelOf(ASSERTION,o.assertion_kind)}</td><td>{labelOf(OBS_REVIEW,o.review_status)}</td><td>{o.unit||'—'}</td><td>{o.chapter??'—'}</td>
            <td><button className="light" onClick={()=>void onToggleSources(o.id)}>证据</button></td>
          </tr>)}
        </tbody></table></div>
        {expandedObs!==null&&items.some((o:Row)=>o.id===expandedObs)&&<div className="inset">
          {sourcesLoading?<p>加载证据来源…</p>:obsSources.length===0?<p>该观察未关联来源。</p>:
            <div className="tablewrap"><table><thead><tr><th>来源</th><th>章节</th><th>定位</th><th>核验</th><th>证据角色</th><th>字段</th><th></th></tr></thead><tbody>
              {obsSources.map((s:Row)=><tr key={s.source_id+s.field_path}><td>{s.work_title}<small>{s.source_id}</small></td><td>{s.chapter??'—'}</td><td>{s.locator_short||'—'}</td><td>{labelOf(VERIFICATION,s.verification_status)}</td><td>{labelOf(EVIDENCE_ROLE,s.evidence_role)}</td><td>{s.field_path}</td><td><button className="light" onClick={()=>void onOpenSource(s.source_id)}>来源详情</button></td></tr>)}
            </tbody></table></div>}
          {sourceDetail&&<div className="inset"><h4>来源详情</h4><button className="light" onClick={onCloseSource}>关闭</button>
            <p><b>{sourceDetail.source?.title}</b> <small>{sourceDetail.source?.id}</small> · {sourceDetail.source?.source_type?labelOf(SOURCE_TYPE,sourceDetail.source.source_type):''}</p>
            {sourceDetail.context&&<p>文档：{sourceDetail.context.document_title??'—'} · 版本：{sourceDetail.context.edition??'—'} · 定位：{sourceDetail.context.locator_short??sourceDetail.source?.location??'—'}</p>}
            {sourceDetail.chapters?.length?<div className="tablewrap"><table><thead><tr><th>章节</th><th>标题</th><th>区间</th></tr></thead><tbody>{sourceDetail.chapters.map((c:Row,i:number)=><tr key={i}><td>{c.number}</td><td>{c.title}</td><td>{c.start_offset}–{c.end_offset}</td></tr>)}</tbody></table></div>:<p>无章节信息。</p>}
            <details><summary>原始字段</summary><pre>{JSON.stringify(sourceDetail,null,2)}</pre></details>
          </div>}
        </div>}
      </div>)}
    </details>}

    {relations.length>0&&<details open><summary>关系 {relations.length}</summary>
      <div className="tablewrap"><table><thead><tr><th>关系</th><th>方向</th><th>对方</th><th>断言</th><th>审核</th><th>章节</th></tr></thead><tbody>
        {relations.map((r:Row)=><tr key={r.id}><td>{r.relation_type}</td><td>{labelOf(DIRECTION,r.direction)}</td><td>{r.source_entity_id===selected.id?r.target_name:r.source_name} <small>{r.source_entity_id===selected.id?r.target_entity_id:r.source_entity_id}</small></td><td>{labelOf(ASSERTION,r.assertion_kind)}</td><td>{labelOf(OBS_REVIEW,r.review_status)}</td><td>{r.first_chapter??'—'}{r.last_chapter?`–${r.last_chapter}`:''}</td></tr>)}
      </tbody></table></div>
    </details>}

    {narrative.length>0&&<details><summary>叙事事件 {narrative.length}</summary>
      <div className="tablewrap"><table><thead><tr><th>类型</th><th>章节</th><th>参与者</th><th>时间</th></tr></thead><tbody>
        {narrative.map((e:Row)=><tr key={e.id}><td>{e.event_type??e.kind??'—'}</td><td>{e.chapter??'—'}</td><td>{(e.participants??[]).map((p:Row)=>`${p.entity_id}(${p.role})`).join('，')||'—'}</td><td>{e.created_at??'—'}</td></tr>)}
      </tbody></table></div>
    </details>}

    {possessions&&(possessions.instances?.length>0||possessions.observations?.length>0)&&<details><summary>持有物 {possessions.instances?.length??0} · 持有观察 {possessions.observations?.length??0}</summary>
      {possessions.instances?.length>0&&<div className="tablewrap"><table><thead><tr><th>持有物</th><th>章节</th></tr></thead><tbody>{possessions.instances.map((p:Row)=><tr key={p.id}><td>{p.item_name??p.item_id??p.id}</td><td>{p.chapter??'—'}</td></tr>)}</tbody></table></div>}
      {possessions.observations?.length>0&&<div className="tablewrap"><table><thead><tr><th>观察</th><th>谓词</th><th>值</th></tr></thead><tbody>{possessions.observations.map((o:Row)=><tr key={o.id}><td>{o.id}</td><td>{o.predicate_key}</td><td>{formatObsValue(o)}</td></tr>)}</tbody></table></div>}
    </details>}

    <details><summary>原始字段</summary><pre>{JSON.stringify(selected,null,2)}</pre></details>
  </details>;
}

function StagingAssetDetail(props:any){
  const {asset,candidate,drafts,candidateValid,assetReason,assetMsg,assetSaving,isTemp,onReason,onSetField,onRemoveField,onRenameKey,onEditComplex,onAddField,onReview,onReload,onClose}=props;
  return <details className="inset" open>
    <summary>审核资产详情 · {asset.asset_id} <button className="light" onClick={onClose}>关闭</button></summary>
    <p>原始记录只读保留：<b>{asset.local_id}</b> · {asset.kind} · {asset.unit??'—'} · 修订 {asset.revision??0} · 当前状态 {labelOf(DISPOSITION,asset.disposition)}</p>
    {assetMsg&&<p className={'notice '+(assetMsg.type==='error'?'error':assetMsg.type==='conflict'?'error':'')}>{assetMsg.text}{assetMsg.type==='conflict'&&<><button className="light" onClick={onReload}>重新载入最新版本</button></>}</p>}
    <details><summary>原始 payload（只读）</summary><pre>{JSON.stringify(asset.original_payload??{},null,2)}</pre></details>
    <h4>候选字段{isTemp?'（可编辑）':'（只读）'}</h4>
    {!candidateValid&&<p className="notice error">候选字段存在无效 JSON 或空字段名，修正后才能提交。</p>}
    <div className="form">
      {candidate&&Object.entries(candidate).map(([k,v]:[string,any])=>{
        const complex=v!==null&&typeof v==='object';
        return <div className="inlineform" key={k}>
          <input aria-label="字段名" value={k} onChange={e=>onRenameKey(k,e.target.value)} placeholder="字段名" disabled={!isTemp}/>
          {complex
            ? <textarea rows={3} value={drafts[k]??JSON.stringify(v,null,2)} onChange={e=>onEditComplex(k,e.target.value)} placeholder="JSON" disabled={!isTemp}/>
            : <input aria-label="字段值" value={v===null||v===undefined?'':String(v)} onChange={e=>onSetField(k,e.target.value)} placeholder="值" disabled={!isTemp}/>}
          <button className="light" onClick={()=>onRemoveField(k)} disabled={!isTemp}>删除</button>
        </div>;
      })}
      {isTemp&&<button className="light" onClick={onAddField}>+ 添加字段</button>}
    </div>
    {isTemp?<>
      <div className="row"><label>审核原因 <input value={assetReason} onChange={e=>onReason(e.target.value)} placeholder="终态审核必填"/></label><span>终态（接受/重复/拒绝/不支持）必须填写原因</span></div>
      <div className="row">
        <button disabled={assetSaving} onClick={()=>void onReview('accepted')}>接受</button>
        <button className="light" disabled={assetSaving} onClick={()=>void onReview('needs_review')}>待人工审核</button>
        <button className="light" disabled={assetSaving} onClick={()=>void onReview('duplicate')}>重复</button>
        <button className="light" disabled={assetSaving} onClick={()=>void onReview('unsupported')}>不支持</button>
        <button className="light" disabled={assetSaving} onClick={()=>void onReview('rejected')}>拒绝</button>
        <button className="light" onClick={onReload}>重新载入</button>
      </div>
    </>:<p className="notice">当前为正式环境，审核写入已禁用；仅可查看候选与原始记录。</p>}
  </details>;
}
