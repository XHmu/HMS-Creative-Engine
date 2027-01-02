import {EvidenceDetails, fieldEvidenceLabel} from './CanonEvidence'
import {useEffect,useState} from 'react'
import {parseLossless,stringifyLossless} from './losslessJson'

export type Row = Record<string,any>
export type Api = (path:string,method?:string,body?:unknown)=>Promise<any>
const statusNames:Record<string,string>={known:'已知',explicit_zero:'明确为零',unknown:'未知',not_provided:'未提供',derived:'推导',temporary_unavailable:'暂不可得',not_applicable:'不适用'}
const phaseNames:Record<string,string>={base:'基础值',profession:'职业',vigor:'气力',skill:'技能',perk:'专长',equipment:'装备',condition:'条件',final:'最终属性'}
const events:Record<string,string>={
 profession_acquired:'获得职业',profession_level_up:'职业升级',profession_stage_advancement:'职阶晋升',
 profession_branch_selection:'选择分支',profession_removed:'移除职业',skill_acquired:'获得技能或专长',
 skill_removed:'技能失效',skill_level_up:'技能升级',equipment_acquired:'获得装备',equipment_removed:'移除装备',
 life_tier_advancement:'生命层次晋升',race_evolution:'种族进化',attribute_allocation:'属性点分配',manual_adjustment:'手动调整'
}
const number = (value:FormDataEntryValue|null)=>value===''||value===null?null:Number(value)
const label = (items:Row[],id:string)=>items.find(x=>x.id===id)?.name||id
const sourceLabel = (sources:Row[],id?:string)=>sources.find(x=>x.id===id)?.title||id||'未提供'
const sourcesList = (sources:Row[])=><><option value="">未提供</option>{sources.map(s=><option key={s.id} value={s.id}>{s.title}</option>)}</>
const attributeList = (attrs:Row[])=><><option value="">选择属性</option>{attrs.map(a=><option key={a.id} value={a.id}>{a.name}</option>)}</>
const prefix = (id:string)=>'/characters/'+encodeURIComponent(id)
const snapshotFields:Record<string,string>={
 total_level:'人物总等级',experience:'经验',race:'种族',template:'模板',energy_level:'能级',
 power_rank:'超能阶位',vigor_level:'气力等级',free_attribute_points:'自由属性点',potential_points:'潜能点',
}
const textFields=new Set(['race','template','power_rank'])

type SnapshotInput = {snapshot_id:string; attribute_id:string; component:'value'|'current_value'|'maximum_value'};
type SnapshotSelection = SnapshotInput & {chapter:number};

function RecordedAttributes({title,values,attrs,sources,onUse}:{title:string,values:Row[],attrs:Row[],sources:Row[],
 onUse?:(id:string,component:SnapshotInput['component'])=>void}){
 return <details open><summary>{title}</summary>
  {values.length===0?<p>暂无记录</p>:<div className="tablewrap"><table><thead><tr><th>属性</th><th>记录</th><th>状态</th><th>来源与证据</th></tr></thead><tbody>
   {values.map(v=><tr key={v.attribute_id}><td>{label(attrs,v.attribute_id)}</td><td>{v.value??(v.current_value!=null||v.maximum_value!=null?`${v.current_value??'未知'} / ${v.maximum_value??'未知'}`:'—')} {v.unit}</td>
    <td>{statusNames[v.status]}</td><td>{sourceLabel(sources,v.source_id)} · {fieldEvidenceLabel(v.evidence_level)} {v.derivation}
     {onUse&&['A','B','C','D'].includes(v.evidence_level)&&<div>
      {v.current_value!=null||v.maximum_value!=null?<>{v.current_value!=null&&<button type="button" className="light" onClick={()=>onUse(v.attribute_id,'current_value')}>引用当前值</button>}
       {v.maximum_value!=null&&<button type="button" className="light" onClick={()=>onUse(v.attribute_id,'maximum_value')}>引用最大值</button>}</>:
       <button type="button" className="light" onClick={()=>onUse(v.attribute_id,'value')}>引用属性值</button>}
     </div>}
    </td></tr>)}
  </tbody></table></div>}
 </details>
}

function ValueEditor({values,setValues,attrs,sources,resources=true}:{values:Row[],setValues:(v:Row[])=>void,attrs:Row[],sources:Row[],resources?:boolean}){
 function update(i:number,key:string,value:unknown){setValues(values.map((v,j)=>i===j?{...v,[key]:value}:v))}
 return <>
  {values.map((v,i)=>{
   const numeric=['known','derived','explicit_zero'].includes(v.status)
   return <div className="inset" key={i}><div className="mech-row">
    <label>属性<select aria-label="属性" required value={v.attribute_id} onChange={e=>update(i,'attribute_id',e.target.value)}>{attributeList(attrs)}</select></label>
    <label>数值状态<select aria-label="数值状态" value={v.status} onChange={e=>setValues(values.map((x,j)=>j===i?{...x,status:e.target.value,value:e.target.value==='explicit_zero'?0:null,current_value:null,maximum_value:null}:x))}>
     {Object.entries(statusNames).map(([k,n])=><option key={k} value={k}>{n}</option>)}
    </select></label>
    {numeric&& <label>数值<input type="number" step="any" value={v.value??''} onChange={e=>update(i,'value',e.target.value===''?null:e.target.valueAsNumber)}/></label>}
    {numeric&&resources&&<><label>当前值<input type="number" step="any" value={v.current_value??''} onChange={e=>update(i,'current_value',e.target.value===''?null:e.target.valueAsNumber)}/></label>
     <label>最大值<input type="number" step="any" value={v.maximum_value??''} onChange={e=>update(i,'maximum_value',e.target.value===''?null:e.target.valueAsNumber)}/></label></>}
    <button type="button" className="light" onClick={()=>setValues(values.filter((_,j)=>j!==i))}>移除属性行</button>
   </div><div className="mech-row">
    <label>单位<input value={v.unit??''} onChange={e=>update(i,'unit',e.target.value||null)}/></label>
    <label>属性来源<select value={v.source_id??''} onChange={e=>update(i,'source_id',e.target.value||null)}>{sourcesList(sources)}</select></label>
    <label>证据等级<input value={v.evidence_level??''} onChange={e=>update(i,'evidence_level',e.target.value||null)}/></label>
    {v.status==='derived'&&<label>推导说明<input required value={v.derivation??''} onChange={e=>update(i,'derivation',e.target.value)}/></label>}
   </div></div>
  })}
  <button type="button" className="light" onClick={()=>setValues([...values,{attribute_id:'',status:'unknown'}])}>添加属性行</button>
 </>
}

export function SnapshotPanel({entry,api,attrs,sources,onUse,onChanged}:{entry:Row,api:Api,attrs:Row[],sources:Row[],
 onUse:(input:SnapshotSelection)=>void;onChanged?:()=>void}){
 const url=prefix(entry.id)+'/snapshots'
 const [list,setList]=useState<Row[]>([])
 const [selected,setSelected]=useState('')
 const [compare,setCompare]=useState('')
 const [saved,setSaved]=useState<Row>()
 const [reference,setReference]=useState<Row>()
 const [values,setValues]=useState<Row[]>([])
 const [feedback,setFeedback]=useState('')
 const [abilityFilter,setAbilityFilter]=useState('all');const [sourceFilter,setSourceFilter]=useState('all');const [statusFilter,setStatusFilter]=useState('all')
 const [busy,setBusy]=useState(false)
 useEffect(()=>{let active=true;api(url).then(data=>{if(active){setList(data);setSelected(data[0]?.id||'')}}).catch(e=>{if(active)setFeedback(e.message)});return()=>{active=false}},[api,url])
 useEffect(()=>{let active=true;setSaved(undefined);if(selected)api(url+'/'+selected).then(data=>{if(active)setSaved(data)}).catch(e=>{if(active)setFeedback(e.message)});return()=>{active=false}},[api,url,selected])
 useEffect(()=>{let active=true;setReference(undefined);if(compare)api(url+'/'+compare).then(data=>{if(active)setReference(data)}).catch(e=>{if(active)setFeedback(e.message)});return()=>{active=false}},[api,url,compare])
 const options=list.map(s=><option key={s.id} value={s.id}>第 {s.chapter} 章 · {s.name}</option>)
 const recorded:Row[]=saved?.attributes??[]
 const savedSource=sources.find(source=>source.id===saved?.source_id)
 const useAttribute = saved?.growth_context?.canon?.source?.verification_status==='verified'
  && savedSource?.canon_evidence?.verification_status==='verified'
  ? (attribute_id:string,component:SnapshotInput['component'])=>onUse({snapshot_id:saved.id,chapter:saved.chapter,attribute_id,component})
  : undefined
 async function save(form:HTMLFormElement){
  setBusy(true);setFeedback('')
  try{
   const f=new FormData(form)
   const fields=Object.fromEntries(Object.keys(snapshotFields).map(k=>[k,textFields.has(k)?f.get(k)||null:number(f.get(k))]))
   const snapshot=await api(url,'POST',{...fields,chapter:number(f.get('chapter')),name:f.get('name'),source_id:f.get('source_id')||null,evidence:f.get('evidence')||null,attributes:values,expected_version:entry.current_version,expected_revision:entry.revision_token})
   setList(current=>[snapshot,...current].sort((a,b)=>b.chapter-a.chapter))
   setSelected(snapshot.id);setValues([]);form.reset();setFeedback('章节快照已保存');onChanged?.()
  }catch(e){setFeedback((e as Error).message)}finally{setBusy(false)}
 }
 const format=(v:Row|undefined)=>v?[statusNames[v.status],v.value,v.current_value!=null||v.maximum_value!=null?`${v.current_value??'未知'}/${v.maximum_value??'未知'}`:null,v.unit,sourceLabel(sources,v.source_id),v.evidence_level,v.derivation].filter(x=>x!=null).join(' · '):'无记录'
 const diffs: [string,unknown,unknown][]=[]
 if(saved&&reference){
  for(const [key,name] of Object.entries(snapshotFields)) if(reference[key]!==saved[key])diffs.push([name,reference[key],saved[key]])
  for(const key of new Set<string>([...recorded,...reference.attributes].map(r=>r.attribute_id))){
   const before=format(reference.attributes.find((r:Row)=>r.attribute_id===key))
   const after=format(recorded.find(r=>r.attribute_id===key))
   if(before!==after)diffs.push([label(attrs,key),before,after])
  }
 }
 return <section className="box form"><h2>人物总览与历史快照</h2>
  <div className="mech-row"><label>查看章节<select value={selected} onChange={e=>setSelected(e.target.value)}><option value="">选择快照</option>{options}</select></label>
   <label>对比章节<select value={compare} onChange={e=>setCompare(e.target.value)}><option value="">请选择</option>{options}</select></label></div>
  {saved&&<>
   <div className="twocol">{Object.entries(snapshotFields).map(([k,n])=><div key={k}>{n} {saved[k]??'未提供'}</div>)}</div>
   <p>来源 {sourceLabel(sources,saved.source_id)}　{saved.evidence}</p>
   {saved.growth_context?.canon && <details open><summary>原著时点证据</summary>
    <EvidenceDetails source={savedSource?.canon_evidence??saved.growth_context.canon.source}
     confirmed={Boolean(saved.growth_context.canon.confirmed_fact&&savedSource?.confirmed_fact)}/>
    {saved.growth_context.canon.snapshot.attributes.filter((row:Row)=>row.formula_status==='unverified')
      .map((row:Row)=><p key={row.attribute_id}>{row.original_name}公式待核实 · 保留原始记录</p>)}
    {saved.growth_context.canon.professions.map((job:Row)=><p key={job.id}>
     {job.role==='main'?'主职业':'副职业'} · {job.original_name} Lv.{job.level}
    </p>)}
    {saved.growth_context.canon.vigor_trait&&<p>气力属性 {saved.growth_context.canon.vigor_trait}</p>}
    {saved.growth_context.canon.equipment_note&&<p>{saved.growth_context.canon.equipment_note}</p>}
   </details>}
   {saved.growth_context&&!saved.growth_context.canon&&<details><summary>记录时的职业、技能与装备</summary>
    <p>此处显示保存快照时的实例状态。章节号用于标注面板记录。</p>
    {Object.entries(saved.growth_context).filter(([,entries])=>Array.isArray(entries)).map(([group,entries])=><div key={group}>
     <h3>{({professions:'职业',skills:'技能与专长',equipment:'装备'} as Record<string,string>)[group]}</h3>
     {!(entries as Row[]).length?<p>暂无记录</p>:(entries as Row[]).map(x=><p key={x.id}>
      {x.profession_id??x.definition_id} · {x.active?'有效':'已移除'} · {x.path?.map((p:Row)=>p.stage_key+' Lv.'+p.level).join(' → ')??('等级 '+(x.level??'未知'))}
     </p>)}
    </div>)}
   </details>}
   <RecordedAttributes title="基础属性" values={recorded.filter(v=>v.current_value==null&&v.maximum_value==null&&!attrs.find(a=>a.id===v.attribute_id)?.is_advanced)} attrs={attrs} sources={sources} onUse={useAttribute}/>
   <RecordedAttributes title="高级属性" values={recorded.filter(v=>v.current_value==null&&v.maximum_value==null&&attrs.find(a=>a.id===v.attribute_id)?.is_advanced)} attrs={attrs} sources={sources} onUse={useAttribute}/>
   <RecordedAttributes title="资源状态" values={recorded.filter(v=>v.current_value!=null||v.maximum_value!=null)} attrs={attrs} sources={sources} onUse={useAttribute}/>
  </>}
  {saved&&reference&&<details open><summary>快照差异</summary>{!diffs.length?<p>已比较的面板字段相同。</p>:<div className="tablewrap"><table><thead><tr><th>字段</th><th>对比快照</th><th>当前快照</th></tr></thead><tbody>
   {diffs.map(([name,before,after],i)=><tr key={i}><td>{name}</td><td>{String(before??'未提供')}</td><td>{String(after??'未提供')}</td></tr>)}</tbody></table></div>}
   <form className="mech-row" onSubmit={async e=>{
    e.preventDefault()
    if(!confirm('将对比快照复制为一条新记录？职业和装备的当前状态不变。'))return
    const f=new FormData(e.currentTarget)
    setBusy(true);setFeedback('')
    try{
     const copy=await api(url+'/'+reference.id+'/copy','POST',{chapter:number(f.get('copy_chapter')),name:f.get('copy_name'),expected_version:entry.current_version,expected_revision:entry.revision_token})
     setList(current=>[copy,...current].sort((a,b)=>b.chapter-a.chapter));setSelected(copy.id);setFeedback('已从对比快照保存新记录');onChanged?.()
    }catch(err){setFeedback((err as Error).message)}finally{setBusy(false)}
   }}>
    <label>新记录章节<input name="copy_chapter" type="number" min={0} required/></label>
    <label>新记录名称<input name="copy_name" required/></label><button disabled={busy||selected===compare}>从对比快照另存</button>
   </form>
  </details>}
  <details><summary>记录新快照</summary><form onSubmit={e=>{e.preventDefault();void save(e.currentTarget)}}>
   <div className="twocol"><label>章节<input name="chapter" type="number" min={0} required/></label><label>快照名称<input name="name" required/></label>
    {Object.entries(snapshotFields).map(([k,n])=><label key={k}>{n}<input name={k} type={textFields.has(k)?'text':'number'} min={0}/></label>)}
    <label>快照来源<select name="source_id">{sourcesList(sources)}</select></label><label>证据说明<input name="evidence"/></label>
   </div><ValueEditor values={values} setValues={setValues} attrs={attrs} sources={sources}/>
   <button disabled={busy}>保存章节快照</button>
  </form></details>
  {feedback&&<p role="status">{feedback}</p>}
 </section>
}

export function GrowthPanel({id,api,items,sources,onChanged}:{id:string,api:Api,items:Row[],sources:Row[],onChanged:()=>void}){
 const url=prefix(id)+'/growth'
 const [state,setState]=useState<Row>()
 const [kind,setKind]=useState('profession_acquired')
 const [definition,setDefinition]=useState('')
 const [instance,setInstance]=useState('')
 const [stages,setStages]=useState<Row[]>([])
 const [feedback,setFeedback]=useState('')
 const [abilityFilter,setAbilityFilter]=useState('all');const [sourceFilter,setSourceFilter]=useState('all');const [statusFilter,setStatusFilter]=useState('all')
 const [busy,setBusy]=useState(false)
 useEffect(()=>{let live=true;api(url).then(d=>{if(live)setState(d)}).catch(e=>{if(live)setFeedback(e.message)});return()=>{live=false}},[url,api])
 const isProfession=kind.startsWith('profession')
 const isSkill=kind.startsWith('skill')
 const acquired=kind.endsWith('_acquired')
 const isAdvance=['profession_stage_advancement','profession_branch_selection'].includes(kind)
 const current=(isProfession?state?.professions:isSkill?state?.skills:state?.equipment)?.find((x:Row)=>x.id===instance)
 useEffect(()=>{
  let live=true;setStages([])
  const target=kind==='profession_acquired'?definition:isAdvance?current?.profession_id:''
  if(target) {
   const path='/professions/'+encodeURIComponent(target)+'/mechanics'
   const endpoint=isAdvance?path+'/history/'+current.rule_revision:path
   api(endpoint).then(data=>{
    if(!live)return
    const plan=data.plan??data
    const last=current?.path.at(-1)
    setStages(plan.stages.filter((s:Row)=>isAdvance
      ?plan.transitions.some((edge:Row)=>edge.from_stage===last?.stage_key&&edge.to_stage===s.stage_key&&Boolean(edge.choice_group)===(kind==='profession_branch_selection'))
      :!plan.transitions.some((edge:Row)=>edge.to_stage===s.stage_key)))
   }).catch(e=>{if(live)setFeedback(e.message)})
  }
  return()=>{live=false}
 },[api,kind,definition,isAdvance,current])
 async function save(form:HTMLFormElement){
  if(!state)return
  setBusy(true);setFeedback('')
  try{
   const f=new FormData(form)
   const manual=!kind.startsWith('profession_')&&!kind.startsWith('skill_')&&!kind.startsWith('equipment_')
   setState(await api(url,'POST',{
    kind,chapter:number(f.get('chapter')),expected_growth_revision:state.revision,expected_epoch:state.epoch,
    source_id:f.get('source_id')||null,evidence:[f.get('certainty'),f.get('evidence')].filter(Boolean).join(' · ')||null,
    definition_id:acquired?definition:null,instance_id:acquired?null:instance||null,
    role:f.get('role'),stage_key:f.get('stage_key'),level:number(f.get('level')),skill_kind:f.get('skill_kind')||'skill',
    effect_ref:f.get('effect_ref')||null,
    before:manual&&f.get('before')?{description:f.get('before')}:null,after:manual&&f.get('after')?{description:f.get('after')}:null,
   }))
   onChanged()
   setFeedback('成长事件已记录')
  }catch(e){setFeedback((e as Error).message)}finally{setBusy(false)}
 }
 const instances:Row[]=isProfession?state?.professions??[]:isSkill?state?.skills??[]:state?.equipment??[]
 const definitions=items.filter(x=>x.status==='active'&&x.entity_type===(isProfession?'profession':isSkill?'skill':'equipment'))
 const eventFor=(instance:Row)=> (state?.events??[]).find((event:Row)=>event.kind.endsWith('_acquired')&&event.after?.id===instance.id)
 const sourceType=(id?:string)=>sources.find(source=>source.id===id)?.canon_evidence?.source_type||sources.find(source=>source.id===id)?.source_type||'unknown'
 const filteredAbilities=(state?.skills??[]).concat((state?.equipment??[]).map((item:Row)=>({...item,kind:'equipment'}))).filter((item:Row)=>abilityFilter==='all'||item.kind===abilityFilter).filter((item:Row)=>sourceFilter==='all'||sourceType(item.source_id)===sourceFilter).filter((item:Row)=>statusFilter==='all'||(statusFilter==='active'?item.active:!item.active))
 const display=(rows:Row[],isJob=false)=>rows.length?rows.map(x=>{const origin=eventFor(x);return <div key={x.id} className="inset">
  <details><summary><strong>{label(items,x.profession_id??x.definition_id)}</strong> · {x.active?'有效':'已移除'} · 第 {x.acquired_chapter} 章取得</summary><p>定义 ID {x.definition_id??x.profession_id} · 类别 {x.kind??x.role}</p><p>来源 {sourceLabel(sources,x.source_id)} {origin?.evidence&&'· '+origin.evidence}</p><p>生命周期 {origin?.evidence?.match(/生命周期：([^ ·]+)/)?.[1]||'永久或未说明'}</p><p>此能力保留实际获取来源，不改变人物职业身份。</p></details>
  {isJob?<p>{x.path.map((p:Row)=>p.stage_key+' Lv.'+p.level).join(' → ')} · 累计 {x.cumulative_level} 级 · 规则版本 {x.rule_revision}</p>:<p>{x.kind==='perk'?'专长 ':''}等级 {x.level??'未知'} {x.effect_ref&&'· 效果引用 '+x.effect_ref}</p>}
  <p>来源 {sourceLabel(sources,x.source_id)} {origin?.evidence&&'· '+origin.evidence}</p>
 </div>;}):<p>暂无记录</p>
 return <section className="box form"><h2>职业与成长</h2>
  <details open><summary>主职业</summary>{display((state?.professions??[]).filter((x:Row)=>x.role==='main'),true)}</details>
  <details><summary>副职业</summary>{display((state?.professions??[]).filter((x:Row)=>x.role==='secondary'),true)}</details>
  <details open><summary>能力筛选与详情</summary><div className="twocol"><label>类别<select aria-label="能力类别筛选" value={abilityFilter} onChange={e=>setAbilityFilter(e.target.value)}><option value="all">全部</option><option value="skill">技能</option><option value="perk">专长</option><option value="equipment">装备</option></select></label><label>来源<select aria-label="能力来源筛选" value={sourceFilter} onChange={e=>setSourceFilter(e.target.value)}><option value="all">全部来源</option><option value="canon">原著</option><option value="fanmade">同人</option><option value="original">原创</option></select></label><label>状态<select aria-label="能力状态筛选" value={statusFilter} onChange={e=>setStatusFilter(e.target.value)}><option value="all">全部</option><option value="active">有效</option><option value="inactive">已失效</option></select></label></div>{display(filteredAbilities)}</details>
  
  <details open><summary>记录成长事件</summary>
   <form onSubmit={e=>{e.preventDefault();void save(e.currentTarget)}}>
    <div className="twocol">
     <label>事件类型<select value={kind} onChange={e=>{setKind(e.target.value);setDefinition('');setInstance('')}}>{Object.entries(events).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></label>
     <label>发生章节<input name="chapter" type="number" min={0} required/></label>
     {acquired&&<label>选择定义<select required value={definition} onChange={e=>setDefinition(e.target.value)}><option value="">请选择</option>{definitions.map(d=><option value={d.id} key={d.id}>{d.name}</option>)}</select></label>}
     {kind==='profession_acquired'&&<label>职业角色<select name="role"><option value="main">主职业</option><option value="secondary">副职业</option></select></label>}
     {!acquired&&(isProfession||isSkill||kind.startsWith('equipment'))&&<label>选择实例<select required value={instance} onChange={e=>setInstance(e.target.value)}><option value="">请选择</option>{instances.filter(x=>x.active).map(x=><option key={x.id} value={x.id}>{label(items,x.profession_id??x.definition_id)} · {x.id.slice(0,8)}</option>)}</select></label>}
     {(kind==='profession_acquired'||isAdvance)&&<label>目标职阶<select name="stage_key" required><option value="">请选择</option>{stages.map(s=><option value={s.stage_key} key={s.stage_key}>{s.name}</option>)}</select></label>}
     {kind==='skill_acquired'&&<label>类型<select name="skill_kind"><option value="skill">技能</option><option value="perk">专长</option></select></label>}
     {acquired&&!isProfession&&<><label>获得时等级<input name="level" type="number" min={1}/></label><label>效果引用<input name="effect_ref"/></label></>}
     {!isProfession&&!isSkill&&!kind.startsWith('equipment')&&<><label>变化前<input name="before"/></label><label>变化后<input name="after"/></label></>}
     <label>事件来源<select name="source_id">{sourcesList(sources)}</select></label>
     <label>记载性质<select name="certainty"><option>待核实</option><option>原著明确记载</option><option>推导</option></select></label>
     <label>事件证据<input name="evidence"/></label>
    </div><button disabled={busy||!state}>保存成长事件</button>
   </form>
  </details>
  <details><summary>成长事件时间线</summary>{(state?.events??[]).map((e:Row)=><details key={e.id}>
   <summary>第 {e.chapter} 章 · {events[e.kind]} · {sourceLabel(sources,e.source_id)}</summary>
   <p>来源类型 {sourceType(e.source_id)} · 事件 ID {e.id} · 获取定义 {e.after?.definition_id||e.after?.id||"—"}</p><p>{e.evidence||"未提供事件证据"}</p><div className="twocol"><div>变化前<pre>{stringifyLossless(e.before,null,2)}</pre></div><div>变化后<pre>{stringifyLossless(e.after,null,2)}</pre></div></div>
  </details>)}</details>
  {feedback&&<p role="status">{feedback}</p>}
 </section>
}

export function CalculationPanel({id,api,attrs,sources,items,generation,snapshotInputs,onRemoveInput}:{
 id:string;api:Api;attrs:Row[];sources:Row[];items:Row[];generation:number;
 snapshotInputs:SnapshotSelection[];onRemoveInput:(id:string)=>void;
}){
 const [base,setBase]=useState<Row[]>([])
 const manualSources=sources.filter(source=>!source.canon_evidence)
 const [effects,setEffects]=useState<Row[]>([])
 const [result,setResult]=useState<Row>()
 const [secondary,setSecondary]=useState<Row[]>([])
 const [confirmed,setConfirmed]=useState<string[]>([])
 const [possessions,setPossessions]=useState<Row[]>([])
 useEffect(()=>{
  let live=true
  setResult(undefined)
  api(prefix(id)+'/growth').then(state=>{
   if(!live)return
   setSecondary(state.professions.filter((x:Row)=>x.active&&x.role==='secondary'))
   setConfirmed([])
   setPossessions([...state.skills,...state.equipment.map((x:Row)=>({...x,kind:'equipment'}))].filter(x=>x.active))
  }).catch(e=>{if(live)setError(e.message)})
  return()=>{live=false}
 },[id,api,generation])
 const [error,setError]=useState('')
 const [busy,setBusy]=useState(false)
 useEffect(()=>setResult(undefined),[snapshotInputs])
 const update=(i:number,key:string,value:unknown)=>{setEffects(effects.map((x,j)=>i===j?{...x,[key]:value}:x));setResult(undefined)}
 return <details className="box"><summary>属性计算明细</summary><form className="form" onSubmit={async e=>{
  e.preventDefault();setBusy(true);setError('');setResult(undefined)
  const declarations=effects.map(effect=>{
   const linked=possessions.find(item=>item.id===effect.instance_id)
   return {...effect,effect_ref:linked?.effect_ref,from_attribute_id:effect.operation==='convert'?effect.from_attribute_id:null}
  })
  try{setResult(await api(prefix(id)+'/calculate','POST',{base,snapshot_inputs:snapshotInputs.map(({snapshot_id,attribute_id,component})=>({snapshot_id,attribute_id,component})),effects:declarations,confirmed_secondary_ids:confirmed}))}catch(err){setError((err as Error).message)}finally{setBusy(false)}
 }}>
  <p>手动基础值请填写加成前的数值。引用的历史快照字段不会自动叠加当前职业成长。</p>
  <ValueEditor values={base} setValues={v=>{setBase(v);setResult(undefined)}} attrs={attrs} sources={manualSources} resources={false}/>
  {snapshotInputs.length>0&&<ul aria-label="已引用快照字段">{snapshotInputs.map(input=><li key={input.attribute_id}>
   第 {input.chapter} 章 · {label(attrs,input.attribute_id)} · {({value:'数值',current_value:'当前值',maximum_value:'最大值'})[input.component]}
   <button type="button" className="light" onClick={()=>onRemoveInput(input.attribute_id)}>撤销引用</button>
  </li>)}</ul>}
  {secondary.map(job=><label key={job.id}><input type="checkbox" checked={confirmed.includes(job.id)}
    onChange={e=>{setConfirmed(e.target.checked?[...confirmed,job.id]:confirmed.filter(id=>id!==job.id));setResult(undefined)}}/>
    确认副职业 {label(items,job.profession_id)} 的规则版本 {job.rule_revision} 适用并计入成长</label>)}
  {effects.map((effect,i)=><div key={i} className="inset twocol">
   <label>效果阶段<select value={effect.phase} onChange={e=>(()=>{setEffects(effects.map((x,j)=>i===j?{...x,phase:e.target.value,instance_id:null}:x));setResult(undefined)})()}>{Object.entries(phaseNames).slice(2,-1).map(([k,n])=><option key={k} value={k}>{n}</option>)}</select></label>
   <label>目标属性<select required value={effect.attribute_id} onChange={e=>update(i,'attribute_id',e.target.value)}>{attributeList(attrs)}</select></label>
   <label>运算<select value={effect.operation} onChange={e=>update(i,'operation',e.target.value)}><option value="add">固定增量</option><option value="multiply">乘以倍率</option><option value="convert">按其他属性转换</option></select></label>
   {effect.operation==='convert'&&<label>输入属性<select required value={effect.from_attribute_id??''} onChange={e=>update(i,'from_attribute_id',e.target.value)}>{attributeList(attrs)}</select></label>}
   <label>增量 / 倍率 / 转换系数<input required type="number" step="any" value={effect.amount??''} onChange={e=>update(i,'amount',e.target.value===''?null:e.target.valueAsNumber)}/></label>
   <label>规则版本<input required value={effect.rule_version} onChange={e=>update(i,'rule_version',e.target.value)}/></label>
   {['skill','perk','equipment'].includes(effect.phase)&&<label>关联人物实例<select required value={effect.instance_id??''} onChange={e=>update(i,'instance_id',e.target.value||null)}>
    <option value="">未关联实例</option>{possessions.filter(x=>x.kind===effect.phase&&x.effect_ref).map(x=><option key={x.id} value={x.id}>{label(items,x.definition_id)} · {x.id.slice(0,8)}</option>)}
   </select></label>}
   <label>证据等级<input required value={effect.evidence_level} onChange={e=>update(i,'evidence_level',e.target.value)}/></label>
   <label>效果说明<input required value={effect.description} onChange={e=>update(i,'description',e.target.value)}/></label>
   <label>效果来源<select value={effect.source_id??''} onChange={e=>update(i,'source_id',e.target.value||null)}>{sourcesList(manualSources)}</select></label>
   <label>适用情况<select value={String(effect.applies)} onChange={e=>update(i,'applies',e.target.value==='null'?null:e.target.value==='true')}><option value="true">适用</option><option value="false">不适用</option><option value="null">待核实</option></select></label>
   <button type="button" className="light" onClick={()=>{setEffects(effects.filter((_,j)=>j!==i));setResult(undefined)}}>移除效果</button>
  </div>)}
  <button type="button" className="light" onClick={()=>{setEffects([...effects,{phase:'vigor',attribute_id:'',operation:'add',amount:null,rule_version:'',description:'',evidence_level:'',applies:true}]);setResult(undefined)}}>添加声明式效果</button>
  <button disabled={busy}>预览属性计算</button>
  {error&&<p role="alert">{error}</p>}
  {result&&<><h3>计算结果</h3>{result.notes.map((note:string,i:number)=><p key={i}>{note}</p>)}{result.attributes.length===0&&<p>暂无可计算属性。请提供基础值或已核实效果。</p>}{result.attributes.map((a:Row)=><p key={a.attribute_id}>{label(attrs,a.attribute_id)} · {a.value??'未核实'} {a.value==null&&a.known_subtotal!=null&&`（已知小计 ${a.known_subtotal}）`} {a.reasons.join('、')}</p>)}
   <div className="tablewrap"><table><thead><tr><th>步骤</th><th>属性</th><th>原值</th><th>修改量</th><th>结果</th><th>依据</th></tr></thead><tbody>
    {result.trace.map((r:Row)=><tr key={r.order}><td>{r.order} · {phaseNames[r.phase]}</td><td>{label(attrs,r.attribute_id)}</td><td>{r.before??'未知'}</td><td>{r.delta??r.amount??'—'}</td><td>{r.after??'未知'}</td><td>{r.description} · {sourceLabel(sources,r.source_id)} · {r.input_kind==='manual'?(r.evidence_level?'自填证据 '+r.evidence_level:'等级未提供'):fieldEvidenceLabel(r.evidence_level)}
      {r.input_kind==='canon_recorded'?' · 原著输入':r.input_kind==='canon_derived'?' · 推导输入':
       r.input_kind==='canon_unresolved'?' · 待核实输入':r.input_kind==='manual'?' · 手动输入':''}
      {r.chapter!=null&&' · 第 '+r.chapter+' 章'} {r.derivation} {r.rule_version}</td></tr>)}
   </tbody></table></div></>}
 </form></details>
}

const sourceAssetId=(rowId?:string)=>{const m=rowId?.match(/^cand_(?:ev|snap|pos)_(.+)$/);return m?m[1]:rowId||''}
const possessionKindLabel=(kind?:string)=>({ability:'能力',item:'物品',equipment:'装备',profession:'职业',skill:'技能'}as Record<string,string>)[kind??'']||kind||'—'

function TimelinePanel({id,api,sources,items,generation}:{id:string,api:Api,sources:Row[],items:Row[],generation:number}){
 const [timeline,setTimeline]=useState<Row|null>(null)
 const [error,setError]=useState('')
 const [candEvents,setCandEvents]=useState<{items:Row[];total:number}|null>(null)
 const [candPos,setCandPos]=useState<{instances:Row[];observations:Row[]}|null>(null)
 useEffect(()=>{let live=true;setError('');
  api(prefix(id)+'/timeline').then(value=>{if(live)setTimeline(value)}).catch((err:Error)=>{if(live){setTimeline({snapshots:[],growth_events:[]});setError(err.message)}});
  api('/v2/characters/'+encodeURIComponent(id)+'/narrative-events?limit=200').then((v:any)=>{if(live)setCandEvents({items:v.items??[],total:v.total??0})}).catch(()=>{if(live)setCandEvents({items:[],total:0})});
  api('/v2/characters/'+encodeURIComponent(id)+'/narrative-possessions').then((v:any)=>{if(live)setCandPos(v)}).catch(()=>{if(live)setCandPos({instances:[],observations:[]})});
  return()=>{live=false}},[id,api,generation])
 const source=(sourceId?:string)=>sourceLabel(sources,sourceId)
 const entries=[...(timeline?.snapshots??[]).map((x:Row)=>({...x,_type:'snapshot'})),...(timeline?.growth_events??[]).map((x:Row)=>({...x,_type:'growth'}))].sort((a:Row,b:Row)=>a.chapter-b.chapter||(a.created_at||'').localeCompare(b.created_at||''))
 const evs=(candEvents?.items??[]).slice().sort((a:Row,b:Row)=>(a.chapter??0)-(b.chapter??0)||(a.created_at||'').localeCompare(b.created_at||''))
 const showCand=Boolean(candEvents&&candEvents.total>0)||Boolean(candPos&&(candPos.instances?.length??0)>0)
 return <details className="box" open><summary>章节成长时间线</summary>{error?<p role="alert" className="notice error">章节成长时间线加载失败：{error}</p>:entries.length?<div className="tablewrap"><table className="timeline-table"><thead><tr><th>章节</th><th>类型</th><th>来源 / 证据</th><th>变化</th></tr></thead><tbody>{entries.map((x:Row,i)=><tr key={(x.id||x.snapshot_id)+i}><td>第{x.chapter}章</td><td>{x._type==='snapshot'?'人物快照':'成长事件 · '+(events[x.kind]??x.kind)}</td><td>{source(x.source_id)} · {x.evidence||'未提供证据'}</td><td>{x._type==='snapshot'?x.name:<details><summary>查看 before / after</summary><div className="twocol"><pre>{x.before_json}</pre><pre>{x.after_json}</pre></div></details>}</td></tr>)}</tbody></table></div>:<p>暂无章节快照或成长事件记录。</p>}
  {showCand&&<hr/>}
  {candEvents&&candEvents.total>0&&<details open><summary>候选成长事件（未审核 · 共 {candEvents.total} 条，展示前 {evs.length} 条）</summary>
   <p className="quality-note">来自 Schema 9 staging 候选资料映射，状态为候选/未审核，不作为已确认原著事实；每行可追溯至原始 staging 资产（ID 后缀）与对应章节证据。</p>
   <div className="tablewrap"><table className="timeline-table"><thead><tr><th>章节</th><th>事件类别</th><th>描述</th><th>审核状态</th><th>来源资产</th></tr></thead><tbody>
    {evs.map((x:Row)=><tr key={x.id}><td>{x.chapter!=null?`第${x.chapter}章`:'—'}</td><td>{x.event_kind}</td><td>{x.description||'—'}</td><td>{x.review_status==='unreviewed'?'候选·未审核':x.review_status}</td><td><code>{sourceAssetId(x.id)}</code></td></tr>)}
   </tbody></table></div></details>}
  {candPos&&(candPos.instances?.length??0)>0&&<details open><summary>候选拥有物（未审核 · 共 {candPos.instances.length} 条）</summary>
   <p className="quality-note">可解析到定义实体的候选拥有记录，状态为候选，不代表已确认拥有。</p>
   <div className="tablewrap"><table><thead><tr><th>定义</th><th>类别</th><th>身份状态</th><th>来源资产</th></tr></thead><tbody>
    {candPos.instances.map((p:Row)=><tr key={p.id}><td>{label(items,p.definition_id)}</td><td>{possessionKindLabel(p.possession_kind)}</td><td>{p.identity_status==='candidate'?'候选':p.identity_status}</td><td><code>{sourceAssetId(p.id)}</code></td></tr>)}
   </tbody></table></div></details>}
 </details>
}

export default function CharacterEngine({entry,api,items,sources}:{entry:Row,api:Api,items:Row[],sources:Row[]}){
 const [attrs,setAttrs]=useState<Row[]>([])
 const [snapshotInputs,setSnapshotInputs]=useState<SnapshotSelection[]>([])
 const [generation,setGeneration]=useState(0)
 const [timelineVersion,setTimelineVersion]=useState(0)
 const [error,setError]=useState('')
 const [capabilities,setCapabilities]=useState<Row>()
 useEffect(()=>{let live=true;api('/mechanics/attributes').then(data=>{if(live)setAttrs(data)}).catch(e=>{if(live)setError(e.message)});return()=>{live=false}},[api])
 useEffect(()=>{let live=true;api(prefix(entry.id)+'/simulation-capabilities').then(data=>{if(live)setCapabilities(data)}).catch(()=>{});return()=>{live=false}},[api,entry.id])
 return <>
  {error&&<p role="alert">{error}</p>}
  {capabilities&&<section className="box"><h3>模拟能力状态</h3><p>快照是原著记录，不是模拟结果。未知字段保持未知，不转换为 0。</p><p><b>可执行：</b> {capabilities.safe.join('、')}</p><p><b>当前阻塞：</b> {capabilities.blocked.join('、')}</p><p>{capabilities.reasons.join('；')}</p>{!capabilities.instances.professions&&!capabilities.instances.skills&&!capabilities.instances.equipment&&<p className="quality-note">交付包未提供可安全建立的职业、技能或装备拥有实例，空列表不代表人物明确没有能力。</p>}</section>}
  <SnapshotPanel entry={entry} api={api} attrs={attrs} sources={sources}
   onUse={input=>setSnapshotInputs(current=>[...current.filter(row=>row.attribute_id!==input.attribute_id),input])}
   onChanged={()=>setTimelineVersion(n=>n+1)}/>
  <GrowthPanel id={entry.id} api={api} items={items} sources={sources} onChanged={()=>{setGeneration(n=>n+1);setTimelineVersion(n=>n+1)}}/>
  <TimelinePanel id={entry.id} api={api} sources={sources} items={items} generation={timelineVersion}/>
  <CalculationPanel id={entry.id} api={api} attrs={attrs} sources={sources} items={items} generation={generation} snapshotInputs={snapshotInputs}
   onRemoveInput={id=>setSnapshotInputs(current=>current.filter(row=>row.attribute_id!==id))}/>
 </>
}
