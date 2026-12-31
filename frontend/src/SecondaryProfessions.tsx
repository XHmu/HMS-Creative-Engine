import {useState, type FormEvent} from 'react';
import {Upload} from 'lucide-react';
import {parseLossless,stringifyLossless} from './losslessJson';

type Api = (path:string, method?:string, body?:unknown)=>Promise<any>;
type Item = {id:string; name:string};
type Profile = {
  max_level:number|null; stages:{name:string;max_level:number|null}[];
  requirements:string; effects:string; main_profession_id:string|null;
  source_id:string|null; evidence_grade:string;
};
type RecordData = {id:string;name:string;revision:number;profile:Profile};
type Row = {index:number;id?:string;name?:string;status:string;message?:string;profile?:Profile};
type Report = {counts:Record<string,number>;committed:boolean;records:Row[]};
const labels:Record<string,string> = {new:'新增',update:'更新',duplicate:'重复',conflict:'冲突',invalid:'无效'};
const blank = ():RecordData=>({
  id:'',name:'',revision:0,profile:{
    max_level:null,stages:[],requirements:'',effects:'',main_profession_id:null,source_id:null,evidence_grade:'D',
  },
});

export default function SecondaryProfessions({api,items,sources,onSaved}:{
  api:Api; items:Item[]; sources:{id:string;title:string}[]; onSaved:()=>Promise<void>;
}){
  const [data,setData]=useState<RecordData>(blank);
  const [existing,setExisting]=useState('');
  const [editable,setEditable]=useState(true);
  const [file,setFile]=useState<{format:'json'|'csv';content:string;name:string}>();
  const [report,setReport]=useState<Report>();
  const [error,setError]=useState('');
  const [notice,setNotice]=useState('');
  const [busy,setBusy]=useState(false);

  async function run(action:()=>Promise<void>){
    setBusy(true);setError('');setNotice('');
    try { await action(); } catch(err) { setError((err as Error).message); }
    finally { setBusy(false); }
  }

  async function load(id:string){
    const saved=await api('/professions/'+encodeURIComponent(id)+'/secondary');
    setExisting(id);setEditable(saved.editable);
    setData({id:saved.id,name:saved.name,revision:saved.revision,profile:saved.profile??blank().profile});
  }

  function field<K extends keyof Profile>(key:K,value:Profile[K]){
    setData(prev=>({...prev,profile:{...prev.profile,[key]:value}}));
  }

  async function submit(event:FormEvent){
    event.preventDefault();
    await run(async()=>{
      const result:Report=await api('/secondary-professions/batch','POST',{
        format:'json',content:stringifyLossless([data]),commit:true,
      });
      if(!result.committed) throw Error(result.records.map(row=>row.message).join('；'));
      await onSaved();await load(data.id);setNotice('副职业已保存');
    });
  }

  async function batch(commit:boolean){
    if(!file) return;
    await run(async()=>{
      const result:Report=await api('/secondary-professions/batch','POST',{format:file.format,content:file.content,commit});
      setReport(result);
      if(result.committed){await onSaved();if(existing)await load(existing);}
    });
  }

  function download(){
    const url=URL.createObjectURL(new Blob([stringifyLossless([data],null,2)],{type:'application/json'}));
    const link=document.createElement('a');link.href=url;link.download='secondary-professions.json';link.click();
    setTimeout(()=>URL.revokeObjectURL(url),1000);
  }

  return <>
    <section className="box form">
      <h2>副职业编辑</h2>
      <label>编辑已有职业<select disabled={busy} value={existing} onChange={e=>{
        const id=e.target.value;
        if(id) void run(()=>load(id));
        else {setExisting('');setData(blank());setEditable(true);setError('');setNotice('');}
      }}><option value="">新建副职业</option>{items.map(item=><option key={item.id} value={item.id}>{item.name} · {item.id}</option>)}</select></label>
      {notice&&<p role="status">{notice}</p>}
      {!editable&&<p>该职业资料只读或已配置主职业路线。</p>}
      <form className="form" onSubmit={submit}>
        <fieldset className="form-stack" disabled={busy||!editable}>
          <div className="twocol">
            <label>副职业 ID<input required value={data.id} disabled={Boolean(existing)} pattern="[a-zA-Z0-9_-]{2,64}"
              onChange={e=>setData({...data,id:e.target.value})}/></label>
            <label>副职业名称<input required maxLength={160} value={data.name} disabled={Boolean(existing)}
              onChange={e=>setData({...data,name:e.target.value})}/></label>
            <label>副职业等级上限<input type="number" min={1} max={10000} value={data.profile.max_level??''}
              onChange={e=>field('max_level',e.target.value===''?null:e.target.valueAsNumber)}/></label>
            <label>关联主职业<select value={data.profile.main_profession_id??''} onChange={e=>field('main_profession_id',e.target.value||null)}>
              <option value="">未关联</option>{items.filter(item=>item.id!==data.id).map(item=><option key={item.id} value={item.id}>{item.name}</option>)}
            </select></label>
            <label>来源<select value={data.profile.source_id??''} onChange={e=>field('source_id',e.target.value||null)}>
              <option value="">未提供</option>{sources.map(source=><option key={source.id} value={source.id}>{source.title}</option>)}
            </select></label>
            <label>证据等级<select value={data.profile.evidence_grade} onChange={e=>field('evidence_grade',e.target.value)}>
              {['A','B','C','D','E'].map(grade=><option key={grade}>{grade}</option>)}
            </select></label>
            <label>解锁条件<textarea rows={3} value={data.profile.requirements} onChange={e=>field('requirements',e.target.value)}/></label>
            <label>职业效果<textarea rows={3} value={data.profile.effects} onChange={e=>field('effects',e.target.value)}/></label>
          </div>
          {data.profile.stages.map((stage,index)=><div className="inlineform stage-row" key={index}>
            <label>成长阶段名称<input required value={stage.name} onChange={e=>field('stages',data.profile.stages.map((item,i)=>i===index?{...item,name:e.target.value}:item))}/></label>
            <label>阶段等级上限<input type="number" min={1} max={10000} value={stage.max_level??''} onChange={e=>{
              const cap=e.target.value===''?null:e.target.valueAsNumber;
              field('stages',data.profile.stages.map((item,i)=>i===index?{...item,max_level:cap}:item));
            }}/></label>
            <button type="button" className="light" onClick={()=>field('stages',data.profile.stages.filter((_,i)=>i!==index))}>移除成长阶段</button>
          </div>)}
          <div className="form-actions">
            <button type="button" className="light" disabled={data.profile.stages.length>=30}
              onClick={()=>field('stages',[...data.profile.stages,{name:'',max_level:null}])}>添加成长阶段</button>
            <button type="submit">保存副职业</button>
          </div>
        </fieldset>
      </form>
      {existing&&<div className="form-actions"><button className="light" disabled={busy||!editable} onClick={download}>导出当前表单 JSON</button></div>}
    </section>
    <section className="box">
      <h2>副职业批量导入</h2>
      <div className="file-picker"><label className="upload"><Upload size={16}/>副职业文件<input aria-label="副职业文件" type="file" accept=".json,.csv,application/json,text/csv" disabled={busy} onChange={e=>{
        const uploaded=e.target.files?.[0];
        setFile(undefined);setReport(undefined);setError('');
        if(uploaded) void run(async()=>setFile({name:uploaded.name,
          format:uploaded.name.toLowerCase().endsWith('.csv')?'csv':'json',content:await uploaded.text()}));
      }}/></label><p className={'file-name'+(file?'':' empty')}>{file?.name||'尚未选择文件'}</p></div>
      <div className="form-actions"><button disabled={busy||!file} onClick={()=>void batch(false)}>预览副职业导入</button></div>
      {report&&<>
        <p role="status">{report.committed?'批次已写入':'批次预览'} · {Object.entries(report.counts).map(([key,count])=>labels[key]+' '+count).join(' · ')}</p>
        {!report.committed&&!report.counts.invalid&&!report.counts.conflict&&report.counts.new+report.counts.update>0&&
          <div className="form-actions"><button disabled={busy} onClick={()=>{if(confirm('确认写入此副职业批次？'))void batch(true)}}>确认写入副职业批次</button></div>}
        <ul>{report.records.map(row=><li key={row.index}>
          第 {row.index} 条 · {labels[row.status]} {row.name||row.id} {row.message}
          {row.profile&&<details><summary>配置预览</summary><pre>{stringifyLossless(row.profile,null,2)}</pre></details>}
        </li>)}</ul>
      </>}
      {error&&<p role="alert">{error}</p>}
    </section>
  </>;
}
