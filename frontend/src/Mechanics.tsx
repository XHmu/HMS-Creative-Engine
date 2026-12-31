import {useEffect, useState} from 'react'
import {parseLossless,stringifyLossless} from './losslessJson'

type Growth = {level:number, attribute_id:string, amount:number, source_id:string|null}
type Stage = {stage_key:string, name:string, max_level:number, growth:Growth[]}
type Edge = {from_stage:string, to_stage:string, required_level:number, choice_group:string|null}
type Plan = {stages:Stage[], transitions:Edge[], revision:number}
type Step = {stage_key:string, level:number}
type Result = {
  total_level:number
  known_growth:Record<string,number>
  levels_without_growth_data:Step[]
  trace:(Growth & Step)[]
  next_transitions:(Edge & {eligible:boolean})[]
}
type AttributeDef = {
  id:string, key:string, name:string, category:string, data_type:string, unit:string|null,
  default_policy:string, default_value:string|null, min_value:number|null, max_value:number|null,
  display_group:string, display_order:number, is_advanced:boolean, description:string|null,
  original_labels:string[], visibility_group:string, is_resource:boolean, has_current_max:boolean,
  status:'active'|'archived', sources:{source_id:string,evidence_level:string,evidence_type:string,confidence:number|null,notes:string|null}[]
}
type Props = {
  id:string
  api:(path:string, method?:string, body?:unknown)=>Promise<any>
  sources:Record<string,any>[]
}
const keyPattern = '[a-z][a-z0-9_]{0,63}'
const signed = (n:number) => (n>0?'+':'') + Number(n.toPrecision(14))

export default function Mechanics({id,api,sources}:Props) {
  const url = '/professions/'+encodeURIComponent(id)+'/mechanics'
  const [plan,setPlan] = useState<Plan>()
  const [attrs,setAttrs] = useState<AttributeDef[]>([])
  const [editingAttribute,setEditingAttribute] = useState<AttributeDef|null>(null)
  const [path,setPath] = useState<Step[]>([])
  const [result,setResult] = useState<Result>()
  const [error,setError] = useState('')
  const [message,setMessage] = useState('')
  const [busy,setBusy] = useState(false)
  const [dirty,setDirty] = useState(false)
  const [history,setHistory] = useState<{revision:number,change_note:string|null,created_at:string}[]>([])
  const draftKey = 'hms-mechanics-draft:'+id

  useEffect(()=>{
    let live = true
    Promise.all([api(url),api('/mechanics/attributes'),api(url+'/history')]).then(([data,attributes,versions])=>{
      if(live){
        setAttrs(attributes); setHistory(versions)
        const raw = localStorage.getItem(draftKey)
        if(raw){
          try { const draft=parseLossless(raw); if(draft.baseRevision===data.revision && confirm('发现未保存的职业成长草稿，是否恢复？')) {setPlan(draft.plan);setDirty(true)} else {setPlan(data); if(draft.baseRevision!==data.revision) setMessage('发现旧版本草稿，因配置已更新未自动恢复；草稿仍保留在本地。')} }
          catch {setPlan(data); setError('本地草稿无法读取，原草稿未自动删除。')}
        } else setPlan(data)
      }
    }).catch(e=>{if(live)setError(e.message)})
    return ()=>{live=false}
  },[url,api,draftKey])

  useEffect(()=>{
    if(dirty && plan) localStorage.setItem(draftKey, stringifyLossless({baseRevision:plan.revision,plan, savedAt:new Date().toISOString()}))
  },[dirty,plan,draftKey])

  useEffect(()=>{
    const warn=(event:BeforeUnloadEvent)=>{if(dirty){event.preventDefault();event.returnValue=''} }
    window.addEventListener('beforeunload',warn)
    return ()=>window.removeEventListener('beforeunload',warn)
  },[dirty])

  async function run(action:()=>Promise<void>){
    setBusy(true)
    setError('')
    setMessage('')
    try {await action()} catch(e) {setError((e as Error).message)}
    finally {setBusy(false)}
  }
  if(!plan) return <section className="box">{error || '正在读取职阶…'}</section>
  const {stages,transitions} = plan
  const roots = stages.filter(s=>!transitions.some(t=>t.to_stage===s.stage_key))
  const stage = (key:string)=>stages.find(s=>s.stage_key===key)
  const label = (key:string)=>stage(key)?.name || key
  const attr = (id:string)=>attrs.find(a=>a.id===id)
  const source = (id:string|null)=>sources.find(s=>s.id===id)?.title || '待核实'
  const options = (list:Stage[])=>list.map(s=><option key={s.stage_key} value={s.stage_key}>{label(s.stage_key)}</option>)
  function route(steps:Step[]){
    setPath(steps)
    setResult(undefined)
    setError('')
  }
  function change(update:(draft:Plan)=>void, topology=false){
    const draft = structuredClone(plan!)
    update(draft)
    setPlan(draft)
    setDirty(true)
    setMessage('')
    route(topology ? [] : path)
  }
  function preview(steps:Step[]){
    route(steps)
    run(async()=>setResult(await api(url+'/preview','POST',{path:steps,plan})))
  }
  return <section className="box form mechanics">
    <div className="mech-row"><h2>职阶与成长 <small>{dirty?'配置未保存':'共 '+stages.length+' 个职阶'}</small></h2>
      <button disabled={busy} className="light" onClick={()=>change(d=>{
        let n=1
        while(stage('stage_'+n)) n++
        d.stages.push({stage_key:'stage_'+n,name:'',max_level:1,growth:[]})
      })}>添加职阶</button>
    </div>
    <form id="route-preview" onSubmit={e=>e.preventDefault()}/>
    <details open={attrs.length===0 || editingAttribute!==null}>
      <summary>属性字典 · {attrs.length} 项</summary>
      <div className="inset">
        <div className="mech-row">
          <strong>{editingAttribute ? '编辑属性定义' : '新增共享属性'}</strong>
          {editingAttribute && <button type="button" className="light" onClick={()=>setEditingAttribute(null)}>取消编辑</button>}
        </div>
        <form key={editingAttribute?.id || 'new-attribute'} className="mech-row" onSubmit={e=>{
          e.preventDefault()
          const form=e.currentTarget
          const fd=new FormData(form)
          const raw=Object.fromEntries(fd.entries()) as Record<string,string>
          const policy=raw.default_policy || 'no_default'
          const sourceId=raw.source_id || ''
          const retainedSources=editingAttribute?.sources || []
          const sourceLinks=sourceId
            ? [...retainedSources.filter(x=>x.source_id!==sourceId),{
                ...(retainedSources.find(x=>x.source_id===sourceId)||{}),
                source_id:sourceId,evidence_level:raw.evidence_level || 'A',
                evidence_type:retainedSources.find(x=>x.source_id===sourceId)?.evidence_type || 'explicit'
              }]
            : retainedSources
          const payload:any={
            key:raw.key,name:raw.name,category:raw.category,data_type:raw.data_type,
            unit:raw.unit || null,default_policy:policy,
            default_value:policy==='no_default'?null:(policy==='explicit_zero'?'0':(raw.default_value || null)),
            min_value:raw.min_value===''?null:Number(raw.min_value),
            max_value:raw.max_value===''?null:Number(raw.max_value),
            display_group:raw.display_group || '基础属性',display_order:Number(raw.display_order || 0),
            is_advanced:raw.is_advanced==='true',description:raw.description || null,
            original_labels:(raw.original_labels || '').split(/[，,]/).map(x=>x.trim()).filter(Boolean),
            visibility_group:raw.visibility_group || 'basic',
            is_resource:raw.is_resource==='true',has_current_max:raw.has_current_max==='true',
            status:raw.status || 'active',
            sources:sourceLinks
          }
          run(async()=>{
            const saved=await api(editingAttribute?'/mechanics/attributes/'+editingAttribute.id:'/mechanics/attributes',editingAttribute?'PUT':'POST',payload)
            setAttrs(current=>editingAttribute?current.map(a=>a.id===saved.id?saved:a).sort((a,b)=>a.display_order-b.display_order):[...current,saved].sort((a,b)=>a.display_order-b.display_order))
            setEditingAttribute(null)
            form.reset()
            setMessage((editingAttribute?'已更新':'已创建')+'属性 '+saved.name)
          })
        }}>
          <label>名称<input name="name" required maxLength={120} defaultValue={editingAttribute?.name||''}/></label>
          <label>英文标识<input name="key" required pattern={keyPattern} maxLength={64} defaultValue={editingAttribute?.key||''} placeholder="strength"/></label>
          <label>分类<select name="category" defaultValue={editingAttribute?.category||'base'}>
            <option value="base">基础属性</option><option value="derived">衍生属性</option><option value="resource">资源属性</option><option value="special">特殊属性</option>
          </select></label>
          <label>数据类型<select name="data_type" defaultValue={editingAttribute?.data_type||'integer'}>
            <option value="integer">整数</option><option value="decimal">小数</option><option value="number">数值（兼容）</option><option value="boolean">布尔</option><option value="enum">枚举</option><option value="text">文本</option>
          </select></label>
          <label>单位<input name="unit" maxLength={40} defaultValue={editingAttribute?.unit||''} placeholder="点 / % / 欧纳"/></label>
          <label>显示分组<input name="display_group" maxLength={80} defaultValue={editingAttribute?.display_group||'基础属性'}/></label>
          <label>显示顺序<input name="display_order" type="number" min={-10000} max={10000} defaultValue={editingAttribute?.display_order??0}/></label>
          <label>可见性<select name="visibility_group" defaultValue={editingAttribute?.visibility_group||'basic'}>
            <option value="basic">基础</option><option value="advanced">高级</option><option value="hidden">隐藏</option><option value="debug">调试</option>
          </select></label>
          <label>默认值策略<select name="default_policy" defaultValue={editingAttribute?.default_policy||'no_default'}>
            <option value="no_default">无默认值（未知不补零）</option><option value="explicit_zero">明确为零</option><option value="configured_default">指定默认值</option>
          </select></label>
          <label>指定默认值<input name="default_value" defaultValue={editingAttribute?.default_value||''} placeholder="仅指定默认值策略使用"/></label>
          <label>最小值<input name="min_value" type="number" step="any" defaultValue={editingAttribute?.min_value??''}/></label>
          <label>最大值<input name="max_value" type="number" step="any" defaultValue={editingAttribute?.max_value??''}/></label>
          <label>原著别名（逗号分隔）<input name="original_labels" defaultValue={(editingAttribute?.original_labels||[]).join('，')}/></label>
          <label>说明<textarea name="description" rows={2} defaultValue={editingAttribute?.description||''}/></label>
          <label>关联原著出处<select name="source_id" defaultValue={editingAttribute?.sources?.[0]?.source_id||''}>
            <option value="">暂不关联</option>{sources.map(source=><option key={source.id} value={source.id}>{source.title}{source.chapter_number?` · 第${source.chapter_number}章`:''}</option>)}
          </select></label>
          <label>证据等级<select name="evidence_level" defaultValue={editingAttribute?.sources?.[0]?.evidence_level||'A'}>
            <option value="A">A · 原著明确</option><option value="B">B · 数学推导</option><option value="C">C · 机制推测</option><option value="D">D · 未知/缺资料</option><option value="E">E · 存在冲突</option>
          </select></label>
          <label className="mech-check"><input type="checkbox" name="is_advanced" value="true" defaultChecked={editingAttribute?.is_advanced||false}/> 高级属性</label>
          <label className="mech-check"><input type="checkbox" name="is_resource" value="true" defaultChecked={editingAttribute?.is_resource||false}/> 资源属性</label>
          <label className="mech-check"><input type="checkbox" name="has_current_max" value="true" defaultChecked={editingAttribute?.has_current_max||false}/> 拥有当前值/上限</label>
          <label>状态<select name="status" defaultValue={editingAttribute?.status||'active'}>
            <option value="active">启用</option><option value="archived">归档</option>
          </select></label>
          <button disabled={busy}>{editingAttribute?'保存属性修改':'创建属性'}</button>
        </form>
        <div className="tablewrap">
          <table><thead><tr><th>属性</th><th>分类</th><th>类型/单位</th><th>证据</th><th>状态</th><th>操作</th></tr></thead>
            <tbody>{attrs.map(a=><tr key={a.id}>
              <td><strong>{a.name}</strong><small>{a.key}</small></td>
              <td>{a.category}</td><td>{a.data_type} / {a.unit||'—'}</td>
              <td>{a.sources?.map(x=>x.evidence_level).join(', ')||'待补证据'}</td>
              <td>{a.status==='archived'?'已归档':'启用'}</td>
              <td><button type="button" className="light" onClick={()=>setEditingAttribute(a)}>编辑</button>
                {a.status==='active'&&<button type="button" className="light" disabled={busy} onClick={()=>run(async()=>{
                  const saved=await api('/mechanics/attributes/'+a.id+'/archive','POST')
                  setAttrs(current=>current.map(x=>x.id===a.id?saved:x))
                  if(editingAttribute?.id===a.id)setEditingAttribute(saved)
                  setMessage('属性已归档，历史引用保留')
                })}>归档</button>}</td>
            </tr>)}</tbody>
          </table>
        </div>
      </div>
    </details>
    <details className="inset" open={history.length>0}>
      <summary>成长配置历史（当前 V{plan.revision}）</summary>
      {history.map(item=><div className="mech-row" key={item.revision}>
        <strong>V{item.revision}</strong><span>{item.change_note||'配置保存'}</span><small>{new Date(item.created_at).toLocaleString()}</small>
        <button type="button" className="light" disabled={busy || item.revision===plan.revision || dirty}
          onClick={()=>run(async()=>{
            if(!confirm(`将成长配置恢复至 V${item.revision}？当前配置会保留为新的历史版本。`)) return
            const restored=await api(url+'/restore','POST',{revision:item.revision,expected_revision:plan.revision})
            setPlan(restored);setHistory(await api(url+'/history'));setDirty(false);localStorage.removeItem(draftKey);setMessage('已恢复，当前配置为 V'+restored.revision)
          })}>恢复</button>
      </div>)}
    </details>
    <form className="form" onSubmit={e=>{
      e.preventDefault()
      if((e.nativeEvent as SubmitEvent).submitter?.getAttribute('value')==='preview'){
        if (path.every(step=>Number.isInteger(step.level) && step.level>=1 && step.level<=stage(step.stage_key)!.max_level)) preview(path)
        else setError("请填写职阶上限范围内的整数等级")
        return
      }
      run(async()=>{
        const saved=await api(url,'PUT',plan)
        setPlan(saved)
        setDirty(false)
        localStorage.removeItem(draftKey)
        setHistory(await api(url+'/history'))
        setMessage('成长配置已保存，版本 V'+saved.revision)
      })
    }}>
      <fieldset disabled={busy}>
      {stages.map((s,i)=>{
        const edit=(fn:(item:Stage)=>void)=>change(d=>fn(d.stages[i]))
        return <div className="mech-stage" key={s.stage_key}>
          <div className="mech-row">
            <label>职阶名称<input required maxLength={120} value={s.name} onChange={e=>edit(x=>x.name=e.target.value)}/></label>
            <label>等级上限<input type="number" required min={1} max={10000} value={s.max_level||''} onChange={e=>edit(x=>x.max_level=+e.target.value)}/></label>
            <button type="button" className="light" onClick={()=>{
              if(confirm('移除该职阶及其成长和关联分支？保存配置后生效。')) change(d=>{
                d.stages.splice(i,1)
                d.transitions=d.transitions.filter(t=>t.from_stage!==s.stage_key && t.to_stage!==s.stage_key)
              },true)
            }}>移除职阶</button>
          </div>
          {s.growth.map((g,j)=><div className="mech-row" key={j}>
            <label>达到等级<input type="number" required min={1} max={s.max_level} value={g.level||''} onChange={e=>edit(x=>x.growth[j].level=+e.target.value)}/></label>
            <label>属性<select required value={g.attribute_id} onChange={e=>edit(x=>x.growth[j].attribute_id=e.target.value)}>
              <option value="">选择属性</option>{attrs.map(a=><option key={a.id} value={a.id} disabled={a.status==="archived" && a.id!==g.attribute_id}>{a.name} · {a.key}{a.status==="archived" ? "（已归档）" : ""}</option>)}
            </select></label>
            <label>该级增量<input type="number" step="any" required value={Number.isNaN(g.amount)?'':g.amount} onChange={e=>edit(x=>x.growth[j].amount=e.target.valueAsNumber)}/></label>
            <label>来源<select value={g.source_id||''} onChange={e=>edit(x=>x.growth[j].source_id=e.target.value||null)}>
              <option value="">待核实</option>{sources.map(a=><option key={a.id} value={a.id}>{a.title}</option>)}
            </select></label>
            <button type="button" className="light" onClick={()=>edit(x=>x.growth.splice(j,1))}>移除增量</button>
          </div>)}
          <button type="button" disabled={!attrs.length} className="light" onClick={()=>edit(x=>x.growth.push({
            level:Math.min(s.max_level,(s.growth[s.growth.length-1]?.level||0)+1),attribute_id:attrs[0].id,amount:NaN,source_id:null
          }))}>添加逐级成长</button>
          {!attrs.length && <p>请先在上方创建共享属性。</p>}
        </div>
      })}
      <div className="mech-row"><h3>进阶分支</h3>
        <button className="light" type="button" disabled={stages.length<2} onClick={()=>change(d=>d.transitions.push({
          from_stage:stages[0].stage_key,to_stage:stages[1].stage_key,required_level:stages[0].max_level,choice_group:null
        }),true)}>添加分支</button>
      </div>
      <p>至少需要两个职阶。互斥路线填写相同的英文组名，例如 route。普通进阶可留空。</p>
      {transitions.map((t,i)=><div className="mech-row" key={i}>
        <label>前置职阶<select value={t.from_stage} onChange={e=>change(d=>{
          const edge=d.transitions[i]
          edge.from_stage=e.target.value
          if(edge.to_stage===edge.from_stage) edge.to_stage=t.from_stage
          edge.required_level=stage(edge.from_stage)!.max_level
        },true)}>{options(stages)}</select></label>
        <label>最低等级<input type="number" min={1} required max={stage(t.from_stage)?.max_level} value={t.required_level||''} onChange={e=>change(d=>d.transitions[i].required_level=+e.target.value)}/></label>
        <label>目标职阶<select value={t.to_stage} onChange={e=>change(d=>d.transitions[i].to_stage=e.target.value,true)}>{options(stages.filter(s=>s.stage_key!==t.from_stage))}</select></label>
        <label>互斥组<input pattern={keyPattern} title="小写字母开头，可用小写字母、数字和下划线" value={t.choice_group||''} onChange={e=>change(d=>d.transitions[i].choice_group=e.target.value||null)}/></label>
        <button type="button" className="light" onClick={()=>change(d=>d.transitions.splice(i,1),true)}>移除分支</button>
      </div>)}
      <button disabled={!dirty} value="save">保存成长配置</button>
      <div className="inset">
        <h3>成长路线预览</h3>
        <div className="mech-row">
          <label>起始职阶<select value={path[0]?.stage_key||''} onChange={e=>route(e.target.value?[{stage_key:e.target.value,level:1}]:[])}>
            <option value="">选择起点</option>{options(roots)}
          </select></label>
          {path.map((step,i)=><label key={step.stage_key}>{label(step.stage_key)}（上限 {stage(step.stage_key)?.max_level}）
            <input type="number" form="route-preview" min={1} max={stage(step.stage_key)?.max_level} value={step.level||''} onChange={e=>route([...path.slice(0,i),{...step,level:+e.target.value}])}/>
          </label>)}
          {path.length>1 && <button type="button" className="light" onClick={()=>preview(path.slice(0,-1))}>退回上一阶</button>}
          <button value="preview" disabled={!path.length}>预览成长</button>
        </div>
        {result && <>
          <h3>累计职业等级 {result.total_level}</h3>
          <div className="mech-row">{Object.entries(result.known_growth).map(([key,n])=><strong key={key}>{attr(key)?.name} {signed(n)}{attr(key)?.unit}</strong>)}</div>
          {!!result.levels_without_growth_data.length && <p>成长待核实 · {result.levels_without_growth_data.map(x=>label(x.stage_key)+' Lv.'+x.level).join('、')}</p>}
          <div className="mech-row">{result.next_transitions.map(t=><button key={t.to_stage} type="button" disabled={!t.eligible} onClick={()=>preview([...path,{stage_key:t.to_stage,level:1}])}>
            进阶至{label(t.to_stage)} · 需 Lv.{t.required_level}{!t.eligible && path[path.length-1].level>=t.required_level?'（互斥）':''}
          </button>)}</div>
          {!!result.trace.length && <div className="tablewrap"><table><thead><tr><th>职阶</th><th>等级</th><th>属性</th><th>增量</th><th>来源</th></tr></thead>
            <tbody>{result.trace.map((r,i)=><tr key={i}><td>{label(r.stage_key)}</td><td>{r.level}</td><td>{attr(r.attribute_id)?.name}</td><td>{signed(r.amount)}</td><td>{source(r.source_id)}</td></tr>)}</tbody>
          </table></div>}
        </>}
      </div>
      </fieldset>
    </form>
    {error && <div role="alert" className="notice error">{error}</div>}
    {message && <div role="status" className="notice">{message}</div>}
  </section>
}
