import {useEffect,useState} from 'react';

type Api=(path:string,method?:string,body?:unknown)=>Promise<any>;
type Row=Record<string,any>;

export default function Schema9Catalog({api}:{api:Api}){
  const [schema,setSchema]=useState<Row>();
  const [continuities,setContinuities]=useState<Row[]>([]);
  const [entities,setEntities]=useState<Row[]>([]);
  const [selected,setSelected]=useState<Row>();
  const [observations,setObservations]=useState<Row[]>([]);
  const [staging,setStaging]=useState<Row[]>([]);
  const [selectedAsset,setSelectedAsset]=useState<Row>();
  const [assetReason,setAssetReason]=useState('');
  const [query,setQuery]=useState('');
  const [error,setError]=useState('');
  async function load(){
    try{
      const [info,conts,list]=await Promise.all([api('/v2/schema'),api('/v2/continuities'),api('/v2/entities?limit=100')]);
      setSchema(info);setContinuities(conts);setEntities(list.items??[]);
      if(info.staging_enabled){const assets=await api('/v2/staging/assets?limit=50');setStaging(assets.items??[])}else setStaging([]);
      setError('');
    }catch(e){setError(String(e))}
  }
  useEffect(()=>{void load()},[]);
  async function open(id:string){
    try{const [detail,obs]=await Promise.all([api('/v2/entities/'+encodeURIComponent(id)),api('/v2/entities/'+encodeURIComponent(id)+'/observations?limit=50')]);setSelected(detail);setObservations(obs.items??[]);setError('')}
    catch(e){setError(String(e))}
  }
  async function openAsset(id:string){
    try{setSelectedAsset(await api('/v2/staging/assets/'+encodeURIComponent(id)));setError('')}
    catch(e){setError(String(e))}
  }
  async function reviewAsset(disposition:'accepted'|'needs_review'|'rejected'){
    if(!selectedAsset||schema?.mode!=='temp')return;
    const latest=selectedAsset.revisions?.[0];
    if(!latest){setError('该资产没有可修订版本');return}
    try{await api('/v2/staging/assets/'+encodeURIComponent(selectedAsset.asset.asset_id),'PATCH',{expected_revision:latest.revision,candidate:latest.candidate,disposition,reason:assetReason||'前端审核'});setAssetReason('');await load();await openAsset(selectedAsset.asset.asset_id)}catch(e){setError(String(e))}
  }
  const visible=entities.filter(item=>!query||`${item.name} ${item.id} ${item.entity_type}`.toLowerCase().includes(query.toLowerCase()));
  return <section className="box">
    <div className="heading"><div><h2>Schema 9 资料目录</h2><p>查询连续性、统一实体和可追溯观察记录。</p></div><button className="light" onClick={()=>void load()}>刷新</button></div>
    {error&&<p className="notice error">{error}</p>}
    {schema&&<div className="inset"><b>{schema.mode==='temp'?'临时环境':'正式环境'}</b><span> · Schema {schema.schema_version} · catalog {schema.catalog_tables} 表 · staging {schema.staging_enabled?'已启用':'未启用'}</span></div>}
    <div className="row"><label>实体搜索 <input value={query} onChange={e=>setQuery(e.target.value)} placeholder="名称、ID 或类型" /></label><span>连续性 {continuities.length} 个 · 实体 {visible.length}/{entities.length}</span></div>
    <div className="tablewrap"><table><thead><tr><th>名称</th><th>类型</th><th>连续性</th><th>身份状态</th><th>操作</th></tr></thead><tbody>{visible.map(item=><tr key={item.id}><td>{item.name}<small>{item.id}</small></td><td>{item.entity_type}</td><td>{item.continuity_id}</td><td>{item.identity_status}</td><td><button className="light" onClick={()=>void open(item.id)}>查看详情</button></td></tr>)}</tbody></table></div>
    {selected&&<details className="inset" open><summary>{selected.name} · 观察记录 {observations.length}</summary><p>连续性：{selected.continuity_id} · 身份：{selected.identity_status}</p><pre>{JSON.stringify(selected.profile??{},null,2)}</pre>{observations.length>0&&<table><thead><tr><th>谓词</th><th>状态</th><th>值</th><th>断言</th></tr></thead><tbody>{observations.map(item=><tr key={item.id}><td>{item.predicate_key}</td><td>{item.value_status}</td><td>{item.value_kind==='unknown'?'未知':JSON.stringify(item.value)}</td><td>{item.assertion_kind}</td></tr>)}</tbody></table>}</details>}
    {schema?.staging_enabled&&<details className="inset" open><summary>临时审核资产 {staging.length}</summary><div className="tablewrap"><table><thead><tr><th>资产</th><th>类型</th><th>批次</th><th>修订</th><th>状态</th><th>操作</th></tr></thead><tbody>{staging.map(item=><tr key={item.asset_id}><td>{item.local_id}<small>{item.asset_id}</small></td><td>{item.kind}</td><td>{item.unit}</td><td>{item.latest_revision??'—'}</td><td>{item.disposition??'未审核'}</td><td><button className="light" onClick={()=>void openAsset(item.asset_id)}>查看</button></td></tr>)}</tbody></table></div></details>}
    {selectedAsset&&<details className="inset" open><summary>审核资产详情 · {selectedAsset.asset.asset_id}</summary><p>原始记录保持不变。</p><pre>{JSON.stringify(selectedAsset.asset.original_payload??{},null,2)}</pre><p>当前候选：</p><pre>{JSON.stringify(selectedAsset.revisions?.[0]?.candidate??{},null,2)}</pre>{schema?.mode==='temp'&&<><label>审核原因 <input value={assetReason} onChange={e=>setAssetReason(e.target.value)} placeholder="填写审核说明" /></label><div className="row"><button onClick={()=>void reviewAsset('accepted')}>接受</button><button className="light" onClick={()=>void reviewAsset('needs_review')}>待人工审核</button><button className="light" onClick={()=>void reviewAsset('rejected')}>拒绝</button></div></>}</details>}
  </section>;
}
