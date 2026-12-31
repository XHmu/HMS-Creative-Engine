import {useEffect,useMemo,useState} from 'react';
import {parseLossless,stringifyLossless} from './losslessJson';

type Api=(path:string,method?:string,body?:unknown)=>Promise<any>;
type Row=Record<string,any>;

const DISPOSITION:Row={unreviewed:'未审核',needs_review:'待人工审核',accepted:'已接受',duplicate:'重复',rejected:'已拒绝',unsupported:'不支持'};
const BLOCKER_CAT:Row={review_status:'审核状态',missing:'缺失',source_evidence:'来源证据',schema_incompatible:'Schema 不兼容',conflict:'冲突',target_entity:'目标实体',mapping:'映射'};
const DECISION:Row={ready:'就绪',needs_more_evidence:'待补证据',blocked:'阻塞',revision_conflict:'修订冲突',already_applied:'已处理'};
const DECISION_COLOR:Row={ready:'#2a7',needs_more_evidence:'#c80',blocked:'#c33',revision_conflict:'#c33',already_applied:'#666'};
const labelOf=(m:Row,k:any)=>k===null||k===undefined?'—':(m[k]??String(k));

const OFFLINE_GUIDE = `# 离线 dry-run 报告（本阶段仅实现 --dry-run；非 dry-run 写入一律拒绝）
python -B -m tools.promote_staging_to_formal \\
  --staging-db <temp-data-dir>/hms.db \\
  --formal-db <formal-data-dir>/hms.db \\
  --selection asset_ids=asset-a1,asset-a2 \\
  --operator <操作者> --reason "<审批理由>" \\
  --expected-revisions '{"asset-a1":3}' --dry-run
# 去掉 --dry-run 将被拒绝（退出码 3）：未获批准 / 本阶段未实现正式写入路径。`;

export default function PromotionGate({api}:{api:Api}){
  const [mode,setMode]=useState<'preview'|'gate'>('preview');
  const [selMode,setSelMode]=useState<'unit'|'asset_ids'|'asset_id'>('unit');
  const [assetId,setAssetId]=useState('');
  const [unit,setUnit]=useState('');
  const [assetIds,setAssetIds]=useState('');
  const [data,setData]=useState<Row|null>(null);
  const [loading,setLoading]=useState(false);
  const [error,setError]=useState('');
  const [conflict,setConflict]=useState<Row|null>(null);
  const [selected,setSelected]=useState<Row|null>(null);
  const [schema,setSchema]=useState<Row|null>(null);
  const [s9status,setS9status]=useState<Row|null>(null);
  // client-side captured revision snapshot for the CAS freshness check
  const [expected,setExpected]=useState<Row|null>(null);

  useEffect(()=>{let active=true;
    Promise.all([api('/v2/schema').catch(()=>null),api('/schema9/status').catch(()=>null)])
      .then(([s,st])=>{if(active){setSchema(s);setS9status(st)}});
    return()=>{active=false};
  },[api]);

  function buildParams(){
    const p=new URLSearchParams();
    if(selMode==='asset_id'&&assetId.trim())p.set('asset_id',assetId.trim());
    else if(selMode==='unit'&&unit.trim())p.set('unit',unit.trim());
    else if(selMode==='asset_ids'&&assetIds.trim())p.set('asset_ids',assetIds.trim());
    return p;
  }
  async function load(withExpected=false){
    const p=buildParams();
    if(!p.toString()){setError('请先选择资产、批次或选择集');return}
    if(withExpected&&expected&&Object.keys(expected).length){p.set('expected_revisions',stringifyLossless(expected))}
    setLoading(true);setError('');setConflict(null);
    try{
      const r=await api('/v2/staging/promotion-preview?'+p.toString());
      setData(r);
      const snap:Row={};
      for(const it of r.items??[])snap[it.asset_id]=it.current?.revision??0;
      setExpected(snap);
      setSelected(null);
    }catch(e:any){
      if(e?.status===409){
        const body=e?.message&&typeof e.message==='string'?{}:(e as any);
        // TestClient/real fetch: error body may be attached; re-derive conflicts text
        setConflict({message:String(e?.message??'修订冲突'),conflicts:(e as any)?.conflicts??[]});
        setData(null);
      }else{
        setError(String(e?.message??e));setData(null);
      }
    }finally{setLoading(false)}
  }

  const blockerCounts=data?.summary?.blocker_counts??{};
  const items=data?.items??[];
  const gateItems=useMemo(()=>items.filter((it:Row)=>it.eligible),[items]);
  const blockedItems=useMemo(()=>items.filter((it:Row)=>!it.eligible||it.blockers?.length),[items]);

  return <section className="box">
    <div className="heading"><div>
      <h2>晋升预演与审批门禁（只读）</h2>
      <p>staging → formal 晋升只读预演；本页不执行任何正式写入。</p>
    </div><button className="light" disabled={loading} onClick={()=>void load(false)}>刷新</button></div>

    {(schema||s9status)&&<div className="inset">
      <b>{schema?.mode==='temp'?'临时环境':'正式环境'}</b>
      <span> · Schema {schema?.schema_version??'—'}{schema?.staging_enabled?' · staging 已启用':' · staging 未启用'}</span>
      {!schema?.staging_enabled&&<span className="notice error" style={{margin:'0 0 0 8px'}}>staging 目录不存在，无法预演</span>}
      {s9status?.formal_target?.ready===false&&<span className="notice error" style={{margin:'0 0 0 8px'}}>正式目录未就绪（缺失 {s9status.formal_target.missing_tables?.length??0} 张表），晋升被阻塞</span>}
    </div>}

    <div className="row">
      <label>视图
        <select value={mode} onChange={e=>setMode(e.target.value as any)}>
          <option value="preview">预演（全部候选）</option>
          <option value="gate">审批门禁（待批准项）</option>
        </select>
      </label>
      <label>选择方式
        <select value={selMode} onChange={e=>{setSelMode(e.target.value as any);setData(null);setExpected(null)}}>
          <option value="unit">批次 unit</option>
          <option value="asset_ids">选择集 asset_ids</option>
          <option value="asset_id">单个 asset_id</option>
        </select>
      </label>
      {selMode==='asset_id'&&<label>asset_id <input value={assetId} onChange={e=>setAssetId(e.target.value)} placeholder="asset-ok"/></label>}
      {selMode==='unit'&&<label>unit <input value={unit} onChange={e=>setUnit(e.target.value)} placeholder="batch-a"/></label>}
      {selMode==='asset_ids'&&<label>asset_ids（逗号分隔）<input value={assetIds} onChange={e=>setAssetIds(e.target.value)} placeholder="asset-a1,asset-a2"/></label>}
      <button disabled={loading} onClick={()=>void load(false)}>生成预演</button>
      <button className="light" disabled={loading||!expected||!Object.keys(expected).length} onClick={()=>void load(true)}>检查新鲜度（CAS）</button>
    </div>

    {error&&<p className="notice error">{error}</p>}
    {conflict&&<div className="notice error">
      修订冲突：部分资产已更新，已保留当前页面状态，请重新读取。
      {conflict.conflicts?.length>0&&<ul>{conflict.conflicts.map((c:Row,i:number)=><li key={i}>{c.asset_id}：预期 r{c.expected}，当前 r{c.current}</li>)}</ul>}
      <button className="light" onClick={()=>void load(false)}>重新读取</button>
    </div>}

    {loading&&<p className="notice">加载预演…</p>}

    {data&&data.available===false&&<div className="inset"><p className="notice error">{data.message??'无法预演'}</p>
      {data.blockers_global?.map((b:Row,i:number)=><p key={i}>[{labelOf(BLOCKER_CAT,b.category)}] {b.message}</p>)}</div>}

    {data&&data.available!==false&&<>
      <div className="cards">
        <div className="card"><span>候选总数</span><b>{data.summary?.total??0}</b></div>
        <div className="card"><span>可晋升（通过审核门槛）</span><b>{data.summary?.eligible??0}</b></div>
        <div className="card"><span>就绪（无阻塞）</span><b>{data.summary?.decision?.ready??data.summary?.ready??0}</b></div>
        <div className="card"><span>待补证据</span><b>{data.summary?.decision?.needs_more_evidence??0}</b></div>
        <div className="card"><span>阻塞</span><b>{data.summary?.decision?.blocked??data.summary?.blocked??0}</b></div>
        <div className="card"><span>修订冲突</span><b>{data.summary?.decision?.revision_conflict??0}</b></div>
      </div>
      {data.mapping_registry&&<div className="inset"><b>映射注册表</b>
        <span>版本 {data.mapping_registry.version??'—'} · 启用 kind {data.mapping_registry.kinds_enabled??0}</span>
        {data.mapping_registry.loaded===false&&<span className="notice error" style={{marginLeft:8}}>registry 加载失败，全部候选按映射缺失阻塞</span>}
      </div>}
      {data.blockers_global?.length>0&&<div className="inset"><b>预演级阻塞</b>
        {data.blockers_global.map((b:Row,i:number)=><p key={i}>[{labelOf(BLOCKER_CAT,b.category)}] {b.message}</p>)}</div>}
      {Object.keys(blockerCounts).length>0&&<div className="inset"><b>阻塞分类统计</b>
        {Object.entries(blockerCounts).map(([k,v])=><span key={k} className="quality-note" style={{marginRight:12}}>{labelOf(BLOCKER_CAT,k)} {v as number}</span>)}</div>}

      {mode==='gate'&&<div className="inset">
        <h3>离线执行指引</h3>
        <p className="quality-note">本页不提供执行晋升 / 写入正式 / 在线迁移的按钮。离线 <code>--dry-run</code> 报告已实现；正式写入执行路径本轮未实现，须离线工具人工批准后执行。</p>
        <pre style={{whiteSpace:'pre-wrap',background:'#f6f6f6',padding:8,borderRadius:4}}>{OFFLINE_GUIDE}</pre>
      </div>}

      {mode==='gate'?<>
        <h3>待批准项（可晋升）{gateItems.length}</h3>
        <ItemTable items={gateItems} onOpen={setSelected} selectedId={selected?.asset_id}/>
        <h3>阻塞项（不允许晋升）{blockedItems.length}</h3>
        <ItemTable items={blockedItems} onOpen={setSelected} selectedId={selected?.asset_id} showBlockers/>
      </>:<>
        <h3>全部候选 {items.length}</h3>
        <ItemTable items={items} onOpen={setSelected} selectedId={selected?.asset_id}/>
      </>}

      {selected&&<AssetDetail item={selected} onClose={()=>setSelected(null)}/>}
    </>}

    {mode==='gate'&&!data&&<div className="inset">
      <p>审批门禁为只读视图：选择批次 / 选择集 / 资产并生成预演后，将展示待批准项、阻塞原因、预演 diff 与离线执行指引。</p>
    </div>}
  </section>;
}

function ItemTable({items,onOpen,selectedId,showBlockers}:{items:Row[];onOpen:(it:Row)=>void;selectedId?:string;showBlockers?:boolean}){
  if(!items.length)return <p className="notice">没有匹配的候选。</p>;
  return <div className="tablewrap"><table><thead><tr>
    <th>资产</th><th>类型</th><th>单元</th><th>修订</th><th>状态</th><th>可晋升</th><th>决策</th><th>阻塞</th><th></th>
  </tr></thead><tbody>
    {items.map(it=><tr key={it.asset_id} style={selectedId===it.asset_id?{background:'#eef'}:undefined}>
      <td>{it.local_id??'—'}<small>{it.asset_id}</small></td>
      <td>{it.kind??'—'}</td><td>{it.unit??'—'}</td>
      <td>r{it.current?.revision??0}</td>
      <td>{labelOf(DISPOSITION,it.current?.disposition)}</td>
      <td>{it.eligible?<b style={{color:'#2a7'}}>是</b>:'否'}</td>
      <td>{it.review_decision?<b style={{color:DECISION_COLOR[it.review_decision]??'#333'}}>{labelOf(DECISION,it.review_decision)}</b>:'—'}</td>
      <td>{(it.blockers??[]).length?<span style={{color:'#c33'}}>{it.blockers.length}</span>:'—'}</td>
      <td><button className="light" onClick={()=>onOpen(it)}>查看详情</button></td>
    </tr>)}
  </tbody></table></div>;
}

function AssetDetail({item,onClose}:{item:Row;onClose:()=>void}){
  const blockers=item.blockers??[];
  return <details className="inset" open>
    <summary>预演详情 · {item.asset_id} <button className="light" onClick={onClose}>关闭</button></summary>
    <div className="twocol">
      <p>资产：<b>{item.local_id??'—'}</b> <small>{item.asset_id}</small></p>
      <p>类型 / 单元：{item.kind??'—'} / {item.unit??'—'}</p>
      <p>当前修订：r{item.current?.revision??0} · 状态：{labelOf(DISPOSITION,item.current?.disposition)}</p>
      <p>原因：{item.current?.reason??'—'}</p>
      <p>可晋升：{item.eligible?<b style={{color:'#2a7'}}>是</b>:'否'}</p>
      <p>目标实体：{item.target_entity?.resolved_target_id??'未解析'} <small>{item.target_entity?.note??''}</small></p>
    </div>
    {blockers.length>0&&<div className="inset"><b>阻塞项</b>
      {blockers.map((b:Row,i:number)=><p key={i}>[{labelOf(BLOCKER_CAT,b.category)}] {b.message}</p>)}
    </div>}
    <div className="twocol">
      <p>决策码：<b style={{color:DECISION_COLOR[item.review_decision]??'#333'}}>{labelOf(DECISION,item.review_decision)}</b>
        {(item.decision_codes??[]).length>0&&<small>（{(item.decision_codes as string[]).map(c=>labelOf(DECISION,c)).join('、')}）</small>}</p>
      <p>映射：{item.mapping?.defined?<>entity_type=<b>{item.mapping.entity_type}</b> · 专属表 <b>{item.mapping.dedicated_table??'—'}</b> · registry {item.mapping.registry_version}</>:<span style={{color:'#c33'}}>kind 未映射（缺少映射 → 阻塞）</span>}</p>
      {(item.unmapped_fields??[]).length>0&&<p className="notice error">未映射字段（不得写入）：{(item.unmapped_fields as string[]).join('、')}</p>}
    </div>
    <details><summary>原始 payload（只读摘要）</summary>
      <p>SHA256：<code>{item.original_payload_summary?.sha256}</code></p>
      <p>顶层键：{(item.original_payload_summary?.top_level_keys??[]).join(', ')||'—'} · 字节数：{item.original_payload_summary?.byte_length??0}</p>
      <pre>{stringifyLossless(item.original_payload??{},null,2)}</pre>
    </details>
    <details><summary>候选字段（只读）</summary><pre>{stringifyLossless(item.candidate??{},null,2)}</pre></details>
    <details><summary>来源证据（只读）</summary>
      {(item.source_evidence?.resolvable??[]).length===0?<p>无引用来源。</p>:
      <div className="tablewrap"><table><thead><tr><th>来源 ID</th><th>可解析</th></tr></thead><tbody>
        {(item.source_evidence?.resolvable??[]).map((s:Row,i:number)=><tr key={i}><td>{s.source_id}</td><td>{s.exists?'是':'否（缺失）'}</td></tr>)}
      </tbody></table></div>}
      {(item.source_evidence?.missing??[]).length>0&&<p className="notice error">缺失来源：{(item.source_evidence.missing as string[]).join('、')}</p>}
    </details>
    <details><summary>将写入的 formal 表（registry 投影，严格只读）</summary>
      <p>{item.formal_tables?.note??''}</p>
      <p>通用表：{(item.formal_tables?.universal??[]).join('、')||'—'}</p>
      <p>类型专属表：{(item.formal_tables?.kind_specific??[]).join('、')||'—'}</p>
    </details>
    <details open><summary>预演 diff（只读）</summary>
      {item.diff?.available?
        <div className="tablewrap"><table><thead><tr><th>字段</th><th>候选值</th><th>formal 当前</th><th>变化</th></tr></thead><tbody>
          {(item.diff?.changes??[]).map((c:Row,i:number)=><tr key={i}><td>{c.field}</td><td><pre style={{margin:0}}>{stringifyLossless(c.candidate)}</pre></td><td><pre style={{margin:0}}>{stringifyLossless(c.formal_current)}</pre></td><td>{c.op}</td></tr>)}
        </tbody></table></div>
        :<p className="notice">{item.diff?.reason??'不可用'}</p>}
    </details>
  </details>;
}
