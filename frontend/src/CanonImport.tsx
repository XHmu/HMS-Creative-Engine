import {useState} from 'react';
import {EvidenceDetails, type EvidenceSource} from './CanonEvidence';

type ImportRecord = {
  index: number;
  status: string;
  incoming?: {
    original_name: string;
    source: EvidenceSource;
    confirmed_fact: boolean;
    snapshot: {chapter: number; name: string; total_level?: number|null; attributes: {attribute_id: string; original_name: string; value: number|null;
      current_value: number|null; maximum_value: number|null; evidence_level: string; status: string; formula_status?: string|null}[]};
  };
  existing?: unknown[];
  errors?: unknown[];
  relationships?: Record<string, string|string[]>;
};
type Report = {counts: Record<string,number>; records: ImportRecord[]; committed: boolean};

const labels: Record<string,string> = {new:'新增', updated:'更新', duplicate:'重复', conflict:'冲突', invalid:'无效'};

export default function CanonImport({api,onImport}:{
  api:(path:string,method:string,body:unknown)=>Promise<Report>;
  onImport:()=>Promise<unknown>;
}){
  const [candidate,setCandidate]=useState<unknown>();
  const [report,setReport]=useState<Report>();
  const [filename,setFilename]=useState('');
  const [error,setError]=useState('');
  const [busy,setBusy]=useState(false);

  async function execute(commit:boolean){
    setBusy(true);
    setError('');
    try {
      const result=await api(commit?'/canon/import?commit=true':'/canon/import','POST',candidate);
      setReport(result);
      if(result.committed) await onImport();
    } catch(err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return <section className="box">
    <h2>原著资料导入</h2>
    <label>候选 JSON <input type="file" accept=".json,application/json" disabled={busy} onChange={async e=>{
      const file=e.target.files?.[0];
      setCandidate(undefined);
      setReport(undefined);
      setFilename(file?.name??'');
      setError('');
      if(!file) return;
      setBusy(true);
      try { setCandidate(JSON.parse(await file.text())); }
      catch(err) { setError((err as Error).message); }
      finally { setBusy(false); }
    }}/></label>
    <p>{filename}</p>
    <button disabled={busy||!candidate} onClick={()=>void execute(false)}>预览导入</button>
    {report&&<>
      <p role="status">{report.committed?'已提交':'预览结果'} · {Object.entries(report.counts).map(([key,n])=>labels[key]+' '+n).join(' · ')}</p>
      {!report.committed&&!report.counts.invalid&&!report.counts.conflict&&report.counts.new>0&&
        <button disabled={busy} onClick={()=>{if(confirm('确认写入本批原著候选快照？')) void execute(true)}}>确认写入</button>}
      {report.records.map(record=><details key={record.index} open={record.status==='new'||record.status==='conflict'}>
        <summary>第 {record.index} 条 · {labels[record.status]} {record.incoming?.original_name}</summary>
        {record.incoming&&<>
          <p>人物快照 · {record.incoming.snapshot.name} · 面板时点 {record.incoming.snapshot.chapter} 章</p>
          <p>人物总等级 {record.incoming.snapshot.total_level??'未知'}</p>
          <EvidenceDetails source={record.incoming.source} confirmed={record.incoming.confirmed_fact}/>
          <ul>{record.incoming.snapshot.attributes.map(a=><li key={a.attribute_id}>
            {a.original_name} {a.current_value!=null||a.maximum_value!=null
              ? [a.current_value??'未知',a.maximum_value??'未知'].join('/') : (a.value??'未知')} · {a.evidence_level} 级 · {a.status==='derived'?'计算推导值':a.status==='known'||a.status==='explicit_zero'?'原始记录':'数值待核实'}
            {a.formula_status==='unverified'&&' · 公式待核实'}
          </li>)}</ul>
        </>}
        {record.relationships&&<pre>{JSON.stringify(record.relationships,null,2)}</pre>}
        {record.errors?.length?<pre>{JSON.stringify(record.errors,null,2)}</pre>:null}
        {record.status==='conflict'&&<><h3>已有证据</h3><pre>{JSON.stringify(record.existing,null,2)}</pre>
          <h3>候选证据</h3><pre>{JSON.stringify(record.incoming,null,2)}</pre></>}
      </details>)}
    </>}
    {error&&<p role="alert">{error}</p>}
  </section>;
}
