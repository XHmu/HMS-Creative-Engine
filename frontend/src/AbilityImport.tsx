import {useMemo,useState} from 'react';
type Api=(path:string,method?:string,body?:unknown)=>Promise<any>;
type Item=Record<string,any>;
const labels:Record<string,string>={new:'新增',update:'更新',duplicate:'重复',conflict:'冲突',invalid:'无效'};
const kinds={skill:'技能',perk:'专长',equipment:'装备'};
export default function AbilityImport({api,items,onSaved}:{api:Api;items:Item[];onSaved:()=>Promise<unknown>}){
 const [file,setFile]=useState<{format:'json'|'csv';content:string;name:string}>();const [report,setReport]=useState<any>();const [error,setError]=useState('');const [busy,setBusy]=useState(false);
 const [kind,setKind]=useState('skill');const [selected,setSelected]=useState('');const [query,setQuery]=useState('');const [name,setName]=useState('');const [detail,setDetail]=useState('{}');
 const abilities=useMemo(()=>items.filter(x=>{if(x.status!=='active')return false;if(kind==='equipment')return x.entity_type==='equipment';return x.entity_type==='skill'&&(kind==='perk'?x.detail?.skill_category==='perk':x.detail?.skill_category!=='perk')}).filter(x=>!query||x.name.includes(query)||x.id.includes(query)),[items,kind,query]);


 function choose(id:string){const item=items.find(x=>x.id===id);if(!item)return;setSelected(id);setName(item.name);setDetail(JSON.stringify(item.detail??{},null,2))}
 async function save(){setBusy(true);setError('');try{const body={id:selected||undefined,name,entity_type:kind==='equipment'?'equipment':'skill',source_type:'fanmade',canon_status:'proposed',detail:{...JSON.parse(detail),...(kind==='perk'?{skill_category:'perk'}:{})}};await api(selected?'/entities/'+selected:'/entities',selected?'PUT':'POST',selected?{...body,expected_version:items.find(x=>x.id===selected)?.current_version,expected_revision:items.find(x=>x.id===selected)?.revision_token}:body);await onSaved();setSelected('');setName('');setDetail('{}')}catch(e){setError((e as Error).message)}finally{setBusy(false)}}
 async function run(commit=false){if(!file)return;setBusy(true);setError('');try{const r=await api('/abilities/batch','POST',{...file,commit});setReport(r);if(r.committed)await onSaved()}catch(e){setError((e as Error).message)}finally{setBusy(false)}}
 return <><section className="box"><h2>技能、专长与装备编辑器</h2><div className="twocol"><label>类别<select value={kind} onChange={e=>{setKind(e.target.value);setSelected('')}}>{Object.entries(kinds).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></label><label>来源筛选<input placeholder="名称或 ID" value={query} onChange={e=>setQuery(e.target.value)}/></label></div><label>选择已有定义<select value={selected} onChange={e=>choose(e.target.value)}><option value="">新建定义</option>{abilities.map(x=><option key={x.id} value={x.id}>{x.name} · {x.id}</option>)}</select></label><div className="twocol"><label>名称<input required value={name} onChange={e=>setName(e.target.value)}/></label><label>结构化字段 JSON<textarea value={detail} onChange={e=>setDetail(e.target.value)}/></label></div><button disabled={busy||!name} onClick={()=>void save()}>{selected?'保存定义':'创建定义'}</button>{error&&<p role="alert">{error}</p>}</section><section className="box"><h2>能力批量导入与获取</h2><p>定义与人物获取记录共用批量模型。跨职业获取不会改变人物职业身份。</p><label>能力文件 <input aria-label="能力文件" type="file" accept=".json,.csv" disabled={busy} onChange={async e=>{const f=e.target.files?.[0];if(f)setFile({name:f.name,format:f.name.endsWith('.csv')?'csv':'json',content:await f.text()})}}/></label><p>{file?.name}</p><button disabled={busy||!file} onClick={()=>void run()}>预览能力导入</button>{report&&<><p role="status">{report.committed?'批次已写入':'批次预览'} · {Object.entries(report.counts).map(([k,v])=>labels[k]+' '+v).join(' · ')}</p>{!report.committed&&!report.counts.conflict&&!report.counts.invalid&&report.counts.new+report.counts.update>0&&<button onClick={()=>{if(confirm('确认写入能力批次？'))void run(true)}}>确认写入能力批次</button>}<ul>{report.records.map((r:any)=><li key={r.index}>第 {r.index} 条 · {labels[r.status]} {r.name||r.id} {r.message}</li>)}</ul></>}</section></>
}




