import {useEffect,useState} from 'react';
import {Upload} from 'lucide-react';
import {EvidenceDetails, type EvidenceSource} from './CanonEvidence';
import {parseLossless,stringifyLossless} from './losslessJson';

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
type PilotPreview = {available:boolean; message?:string; preview?:{totals:Record<string,number>; duplicate_ids:Record<string,Record<string,string[]>>; profession_conflicts:string[]; field_structure_differences:Record<string,{status:string}>; resolution_policy:{safe_to_merge:string[];manual_review:string[];preserve_raw_records:boolean}; association_quality:Record<string,{status:string;reason:string}>; batches:Record<string,Record<string,number>>}};
type StagingItem = {asset_id:string; kind:string; local_id:string; unit?:string|null; revision?:number|null; disposition?:string|null; reason?:string|null; details?:unknown};
type StagingPreview = {available:boolean; message?:string; schema_version?:number; total?:number; page?:number; page_size?:number; pages?:number; status_counts?:Record<string,number>; kind_counts?:Record<string,number>; batch_counts?:Record<string,number>; conflict_count?:number; conflict_reasons?:{reason:string;count:number}[]; issues?:{id:string;asset_id:string;issue_code:string;severity:string;created_at:string;status:string;details?:unknown}[]; issue_page?:number; issue_page_size?:number; issue_pages?:number; issue_status_counts?:Record<string,number>; audit_summary?:{read_only:boolean;asset_count:number;revision_count:number;issue_count:number;conflict_count:number}; items?:StagingItem[]};
type AuditReportSnapshot = {report_type:string; read_only:boolean; generated_at:string; filters:Record<string,string>; audit_summary:{asset_count:number;revision_count:number;issue_count:number;conflict_count:number;issue_exported_count?:number}; issues:unknown[]; [key:string]:unknown};
type AuditHistory = {id:string; reportType?:string; downloadedAt:string; filters:Record<string,string>; snapshot:AuditReportSnapshot; audit_summary?:{asset_count:number;revision_count:number;issue_count:number;conflict_count:number;issue_exported_count?:number}; status_counts?:Record<string,number>; conflict_reasons?:{reason:string;count:number}[]};

function isAuditHistory(value:unknown):value is AuditHistory{
  if(!value||typeof value!=='object')return false;
  const candidate=value as Partial<AuditHistory>;
  const snapshot=candidate.snapshot;
  return typeof candidate.id==='string'&&/^[0-9a-f]{8}-[0-9a-f-]{27,}$/i.test(candidate.id)&&typeof candidate.downloadedAt==='string'&&!Number.isNaN(Date.parse(candidate.downloadedAt))&&!!candidate.filters&&typeof candidate.filters==='object'&&!!snapshot&&typeof snapshot==='object'&&snapshot.report_type==='schema002-staging-audit'&&snapshot.read_only===true&&typeof snapshot.generated_at==='string'&&!Number.isNaN(Date.parse(snapshot.generated_at))&&!!snapshot.filters&&typeof snapshot.filters==='object'&&!!snapshot.audit_summary&&typeof snapshot.audit_summary==='object'&&Array.isArray(snapshot.issues);
}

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
  const [pilotPreview,setPilotPreview]=useState<PilotPreview>();
  const [schemaMode,setSchemaMode]=useState<string>();
  const [schemaDb,setSchemaDb]=useState<string>();
  const [staging,setStaging]=useState<StagingPreview>();
  const [stagingKind,setStagingKind]=useState('');
  const [stagingDisposition,setStagingDisposition]=useState('');
  const [stagingQuery,setStagingQuery]=useState('');
  const [stagingBatch,setStagingBatch]=useState('');
  const [stagingReason,setStagingReason]=useState('');
  const [issueSeverity,setIssueSeverity]=useState('');
  const [issueStatus,setIssueStatus]=useState('');
  const [issueBatch,setIssueBatch]=useState('');
  const [issuePage,setIssuePage]=useState(1);
  const [issuePageSize,setIssuePageSize]=useState(20);
  const [auditHistory,setAuditHistory]=useState<AuditHistory[]>([]);
  const [compareA,setCompareA]=useState('');
  const [compareB,setCompareB]=useState('');
  const [historyBatch,setHistoryBatch]=useState('');
  const [historyFrom,setHistoryFrom]=useState('');
  const [historyTo,setHistoryTo]=useState('');
  const [historyType,setHistoryType]=useState('');
  const [selectedHistory,setSelectedHistory]=useState<string[]>([]);
  useEffect(()=>{try{const saved=parseLossless(localStorage.getItem('hms-schema002-audit-history')??'[]');if(Array.isArray(saved))setAuditHistory(saved.filter(isAuditHistory).slice(0,20))}catch{setAuditHistory([])}},[]);
  const [stagingPage,setStagingPage]=useState(1);
  const [stagingSort,setStagingSort]=useState('conflict_first');
  useEffect(()=>{api('/pilot/preview','GET',undefined).then(value=>setPilotPreview(value as unknown as PilotPreview)).catch(()=>setPilotPreview({available:false,message:'临时预览不可用'}))},[]);
  useEffect(()=>{api('/v2/schema','GET',undefined).then(value=>{const s=value as {mode?:string;db_identity?:string};setSchemaMode(s.mode);setSchemaDb(s.db_identity)}).catch(()=>{})},[]);
  const isFormal=schemaMode==='formal';
  useEffect(()=>{
    const params=new URLSearchParams();
    if(stagingKind) params.set('kind',stagingKind);
    if(stagingDisposition) params.set('disposition',stagingDisposition);
    if(stagingQuery) params.set('q',stagingQuery);
    if(stagingBatch) params.set('batch',stagingBatch);
    if(stagingReason) params.set('reason',stagingReason);
    if(issueSeverity) params.set('issue_severity',issueSeverity);
    if(issueStatus) params.set('issue_status',issueStatus);
    if(issueBatch) params.set('issue_batch',issueBatch);
    params.set('issue_page',String(issuePage));
    params.set('issue_page_size',String(issuePageSize));
    params.set('page',String(stagingPage));
    params.set('page_size','50');
    params.set('sort',stagingSort);
    api(`/staging/preview?${params.toString()}`,'GET',undefined).then(value=>setStaging(value as unknown as StagingPreview)).catch(()=>setStaging({available:false,message:'Schema 002 staging 预览不可用'}));
  },[stagingKind,stagingDisposition,stagingQuery,stagingBatch,stagingReason,stagingPage,stagingSort,issueSeverity,issueStatus,issueBatch,issuePage,issuePageSize]);

  async function exportStaging(){
    const params=new URLSearchParams();
    if(stagingKind) params.set('kind',stagingKind);
    if(stagingDisposition) params.set('disposition',stagingDisposition);
    if(stagingQuery) params.set('q',stagingQuery);
    if(stagingBatch) params.set('batch',stagingBatch);
    if(stagingReason) params.set('reason',stagingReason);
    if(issueSeverity) params.set('issue_severity',issueSeverity);
    if(issueStatus) params.set('issue_status',issueStatus);
    if(issueBatch) params.set('issue_batch',issueBatch);
    params.set('format','csv');
    const response=await fetch(`/api/staging/export?${params.toString()}`);
    if(!response.ok) throw Error('导出失败');
    const blob=await response.blob();
    const url=URL.createObjectURL(blob); const link=document.createElement('a'); link.href=url; link.download='schema002-staging-review.csv'; link.click(); URL.revokeObjectURL(url);
  }
  async function exportAuditReport(){
    const params=new URLSearchParams();
    if(stagingKind) params.set('kind',stagingKind); if(stagingDisposition) params.set('disposition',stagingDisposition); if(stagingQuery) params.set('q',stagingQuery); if(stagingBatch) params.set('batch',stagingBatch); if(stagingReason) params.set('reason',stagingReason); if(issueSeverity) params.set('issue_severity',issueSeverity); if(issueStatus) params.set('issue_status',issueStatus); if(issueBatch) params.set('issue_batch',issueBatch);
    const response=await fetch(`/api/staging/audit-report?${params.toString()}`); if(!response.ok) throw Error('审计报告导出失败');
    const report=await response.json();
    const record:AuditHistory={id:crypto.randomUUID(),reportType:report.report_type??'schema002-staging-audit',downloadedAt:new Date().toISOString(),filters:report.filters??{},snapshot:report,audit_summary:report.audit_summary,status_counts:report.status_counts,conflict_reasons:report.conflict_reasons};
    const next=[record,...auditHistory].slice(0,20); setAuditHistory(next); localStorage.setItem('hms-schema002-audit-history',stringifyLossless(next));
    const blob=new Blob([stringifyLossless(report,null,2)],{type:'application/json;charset=utf-8'}); const url=URL.createObjectURL(blob); const link=document.createElement('a'); link.href=url; link.download='schema002-staging-audit-report.json'; link.click(); URL.revokeObjectURL(url);
  }
  async function redownloadAudit(report:AuditHistory){
    const blob=new Blob([stringifyLossless(report.snapshot,null,2)],{type:'application/json;charset=utf-8'}); const url=URL.createObjectURL(blob); const link=document.createElement('a'); link.href=url; link.download='schema002-staging-audit-report.json'; link.click(); URL.revokeObjectURL(url);
  }
  async function redownloadSelected(){for(const id of selectedHistory){const report=auditHistory.find(item=>item.id===id);if(report)await redownloadAudit(report)}}
  function exportAuditHistory(){const blob=new Blob([stringifyLossless(auditHistory,null,2)],{type:'application/json;charset=utf-8'});const url=URL.createObjectURL(blob);const link=document.createElement('a');link.href=url;link.download='schema002-audit-history.json';link.click();URL.revokeObjectURL(url)}
  function importAuditHistory(file:File|null){if(!file)return;void file.text().then(text=>{const parsed=parseLossless(text);if(!Array.isArray(parsed))throw Error('历史文件格式不正确');const valid=parsed.filter(isAuditHistory).map(item=>({...item,reportType:item.reportType??item.snapshot.report_type}));const merged=[...valid,...auditHistory].filter((item,index,all)=>all.findIndex(candidate=>candidate.id===item.id)===index);const cleaned=merged.slice(0,20);setAuditHistory(cleaned);localStorage.setItem('hms-schema002-audit-history',stringifyLossless(cleaned))}).catch(()=>setError('历史报告恢复失败，请选择有效的 JSON 文件'))}
  function deleteAudit(id:string){
    const next=auditHistory.filter(report=>report.id!==id); setAuditHistory(next); localStorage.setItem('hms-schema002-audit-history',stringifyLossless(next)); if(compareA===id)setCompareA(''); if(compareB===id)setCompareB('');
  }
  const visibleHistory=auditHistory.filter(report=>{const day=report.downloadedAt.slice(0,10);return (!historyBatch||report.filters.batch===historyBatch)&&(!historyType||report.reportType===historyType)&&(!historyFrom||day>=historyFrom)&&(!historyTo||day<=historyTo)});
  function deleteSelectedHistory(){const next=auditHistory.filter(report=>!selectedHistory.includes(report.id));setAuditHistory(next);localStorage.setItem('hms-schema002-audit-history',stringifyLossless(next));setSelectedHistory([]);}
  function clearAuditHistory(){setAuditHistory([]);setSelectedHistory([]);setCompareA('');setCompareB('');localStorage.removeItem('hms-schema002-audit-history');}
  const reportA=auditHistory.find(report=>report.id===compareA);
  const reportB=auditHistory.find(report=>report.id===compareB);
  const diff=(key:'asset_count'|'revision_count'|'issue_count'|'conflict_count')=>(reportB?.audit_summary?.[key]??0)-(reportA?.audit_summary?.[key]??0);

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
    <p>当前环境：{isFormal?'正式环境（仅预览，禁止写入）':schemaMode==='temp'?'临时环境（可预览与写入）':'环境检测中…'}{schemaDb?` · 数据库标识 ${schemaDb}`:''}</p>
    <div className="inset"><b>001—100 临时资料只读预览</b>{pilotPreview?.available&&pilotPreview.preview?<><p>该区域仅展示预览统计，不会执行正式导入。</p><p>{Object.entries(pilotPreview.preview.totals).map(([k,n])=>`${k} ${n}`).join(' · ')}</p><p>职业冲突 {pilotPreview.preview.profession_conflicts.length} · 重复记录 {Object.values(pilotPreview.preview.duplicate_ids).reduce((sum,group)=>sum+Object.keys(group).length,0)}</p><p>冲突 ID：{pilotPreview.preview.profession_conflicts.join('、')}。双方原始定义均保留，不会自动覆盖。</p><p>职业关联状态：技能 {pilotPreview.preview.association_quality.skill_profession.status}，装备 {pilotPreview.preview.association_quality.equipment_profession.status}。{pilotPreview.preview.association_quality.skill_profession.reason}，不计为冲突或否定事实。</p><p>技能/装备字段差异：{Object.entries(pilotPreview.preview.field_structure_differences).map(([kind,value])=>`${kind}（${value.status}）`).join('、')||'无'}。可安全合并仅限 {pilotPreview.preview.resolution_policy.safe_to_merge.join('、')}；其余需人工审核，原始记录保留。</p><p>{Object.entries(pilotPreview.preview.batches).map(([batch,data])=>`${batch}：证据缺失 ${Object.entries(data).filter(([key])=>key.endsWith('_missing_evidence')).reduce((sum,[,n])=>sum+n,0)} · 待审核 ${Object.entries(data).filter(([key])=>key.endsWith('_manual_review')).reduce((sum,[,n])=>sum+n,0)}`).join('；')}</p></>:<p>{pilotPreview?.message||'暂无临时导入预览'}</p>}</div>
    <div className="inset" aria-label="Schema 002 staging 只读审核">
      <b>Schema 002 staging 只读审核</b>
      {staging?.available ? <>
        <p>仅浏览临时库中的 001 映射结果，不会修改记录。筛选后 {staging.total??0} 条，第 {staging.page??1}/{staging.pages??1} 页，Schema {staging.schema_version??'未知'}。</p>
        <p>审核状态统计：{Object.entries(staging.status_counts??{}).map(([status,count])=><button key={status} className="light stat-button" onClick={()=>{setStagingDisposition(status==='unknown'?'':status);setStagingPage(1)}}>{status} {count}</button>)}。冲突汇总 {staging.conflict_count??0} 条。</p>
        <p>类型统计：{Object.entries(staging.kind_counts??{}).slice(0,12).map(([kind,count])=><button key={kind} className="light stat-button" onClick={()=>{setStagingKind(kind);setStagingPage(1)}}>{kind} {count}</button>)}</p>
        <p>批次统计：{Object.entries(staging.batch_counts??{}).map(([batch,count])=><button key={batch} className="light stat-button" onClick={()=>{setStagingBatch(batch);setStagingPage(1)}}>{batch} {count}</button>)}</p>
        {staging.audit_summary&&<p>审计摘要：只读 {staging.audit_summary.read_only?'是':'否'} · 资产 {staging.audit_summary.asset_count} · 修订 {staging.audit_summary.revision_count} · 问题 {staging.audit_summary.issue_count} · 冲突 {staging.audit_summary.conflict_count}。<button className="light stat-button" onClick={()=>void exportStaging()}>导出当前筛选结果</button><button className="light stat-button" onClick={()=>void exportAuditReport()}>导出审计报告</button></p>}
        {auditHistory.length>0&&<details><summary>审计报告历史与下载记录（{auditHistory.length}）</summary><p>历史容量：{auditHistory.length}/20 条 · 约 {stringifyLossless(auditHistory).length} 字节。{auditHistory.length>=16&&<b> 接近容量上限，请及时导出并清理。</b>}<button className="light stat-button" onClick={exportAuditHistory}>导出历史记录</button><label className="upload upload-sm">恢复历史<input aria-label="恢复历史" type="file" accept="application/json,.json" onChange={e=>importAuditHistory(e.target.files?.[0]??null)} /></label><button className="light stat-button" disabled={!selectedHistory.length} onClick={()=>void redownloadSelected()}>批量重新下载（{selectedHistory.length}）</button></p><div className="row"><label>按报告类型筛选 <select value={historyType} onChange={e=>setHistoryType(e.target.value)}><option value="">全部类型</option><option value="schema002-staging-audit">Schema 002 staging 审计</option></select></label><label>按批次筛选 <input value={historyBatch} onChange={e=>setHistoryBatch(e.target.value)} placeholder="如 all" /></label><label>开始日期 <input type="date" value={historyFrom} onChange={e=>setHistoryFrom(e.target.value)} /></label><label>结束日期 <input type="date" value={historyTo} onChange={e=>setHistoryTo(e.target.value)} /></label><button className="light stat-button" disabled={!selectedHistory.length} onClick={deleteSelectedHistory}>批量删除（{selectedHistory.length}）</button><button className="light stat-button" onClick={clearAuditHistory}>清空历史</button><label>报告 A <select value={compareA} onChange={e=>setCompareA(e.target.value)}><option value="">选择报告</option>{visibleHistory.map(report=><option key={report.id} value={report.id}>{new Date(report.downloadedAt).toLocaleString()}</option>)}</select></label><label>报告 B <select value={compareB} onChange={e=>setCompareB(e.target.value)}><option value="">选择报告</option>{visibleHistory.map(report=><option key={report.id} value={report.id}>{new Date(report.downloadedAt).toLocaleString()}</option>)}</select></label></div><ul>{visibleHistory.map(report=><li key={report.id}><input type="checkbox" checked={selectedHistory.includes(report.id)} onChange={e=>setSelectedHistory(current=>e.target.checked?[...current,report.id]:current.filter(id=>id!==report.id))} /> {new Date(report.downloadedAt).toLocaleString()} · {report.reportType??'未知类型'} · 批次 {report.filters.batch||'全部'} · 资产 {report.audit_summary?.asset_count??0} · 问题 {report.audit_summary?.issue_count??0} · 冲突 {report.audit_summary?.conflict_count??0} <button className="light stat-button" onClick={()=>void redownloadAudit(report)}>重新下载</button><button className="light stat-button" onClick={()=>deleteAudit(report.id)}>删除</button></li>)}</ul>{reportA&&reportB&&<p>报告 B 相对报告 A：资产 {diff('asset_count')>=0?'+':''}{diff('asset_count')} · 修订 {diff('revision_count')>=0?'+':''}{diff('revision_count')} · 问题 {diff('issue_count')>=0?'+':''}{diff('issue_count')} · 冲突 {diff('conflict_count')>=0?'+':''}{diff('conflict_count')}</p>}</details>}
        {(staging.conflict_reasons??[]).length>0&&<details><summary>展开冲突原因汇总（{staging.conflict_count??0} 条）</summary><ul>{(staging.conflict_reasons??[]).map(item=><li key={item.reason}><button className="light stat-button" onClick={()=>{setStagingReason(item.reason);setStagingPage(1)}}>{item.reason}（{item.count}）</button></li>)}</ul></details>}
        {(staging.audit_summary?.issue_count??0)>0&&<details open><summary>审核问题列表（{staging.audit_summary?.issue_count??0}）</summary><p>问题状态统计：{Object.entries(staging.issue_status_counts??{}).map(([status,count])=><button key={status} className="light stat-button" onClick={()=>{setIssueStatus(status==='unknown'?'':status);setIssuePage(1)}}>{status} {count}</button>)}</p><div className="row"><label>严重性 <select value={issueSeverity} onChange={e=>{setIssueSeverity(e.target.value);setIssuePage(1)}}><option value="">全部</option><option value="blocking">阻塞</option><option value="warning">警告</option><option value="info">提示</option></select></label><label>问题状态 <select value={issueStatus} onChange={e=>{setIssueStatus(e.target.value);setIssuePage(1)}}><option value="">全部</option><option value="open">开放</option><option value="resolved">已解决</option><option value="deferred">延后</option><option value="unknown">未知</option></select></label><label>问题批次 <input value={issueBatch} onChange={e=>{setIssueBatch(e.target.value);setIssuePage(1)}} placeholder="如 all" /></label><label>批量查看 <select value={issuePageSize} onChange={e=>{setIssuePageSize(Number(e.target.value));setIssuePage(1)}}><option value="20">20 条</option><option value="50">50 条</option><option value="100">100 条</option></select></label></div><p><button className="light stat-button" onClick={()=>void exportAuditReport()}>导出审计报告</button></p><div className="table-scroll"><table><thead><tr><th>严重性</th><th>问题代码</th><th>状态</th><th>资产</th><th>时间</th><th>详情</th></tr></thead><tbody>{(staging.issues??[]).map(issue=><tr key={issue.id}><td>{issue.severity}</td><td>{issue.issue_code}</td><td>{issue.status}</td><td>{issue.asset_id}</td><td>{issue.created_at}</td><td><details><summary>展开详情</summary><pre className="staging-details">{stringifyLossless(issue.details??{},null,2)}</pre></details></td></tr>)}</tbody></table></div><div className="row"><button className="light" disabled={(staging.issue_page??1)<=1} onClick={()=>setIssuePage(page=>Math.max(1,page-1))}>上一页</button><button className="light" disabled={(staging.issue_page??1)>=(staging.issue_pages??1)} onClick={()=>setIssuePage(page=>page+1)}>下一页</button><span>第 {staging.issue_page??1}/{staging.issue_pages??1} 页</span></div></details>}
        <div className="row">
          <label>类型 <input value={stagingKind} onChange={e=>setStagingKind(e.target.value)} placeholder="如 ability_candidate" /></label>
          <label>审核状态 <select value={stagingDisposition} onChange={e=>setStagingDisposition(e.target.value)}><option value="">全部</option><option value="unreviewed">未审核</option><option value="needs_review">待审核</option><option value="approved">已通过</option><option value="rejected">已拒绝</option></select></label>
          <label>批次 <input value={stagingBatch} onChange={e=>{setStagingBatch(e.target.value);setStagingPage(1)}} placeholder="如 all" /></label>
          <label>搜索 <input value={stagingQuery} onChange={e=>{setStagingQuery(e.target.value);setStagingPage(1)}} placeholder="local_id 或 asset_id" /></label>
          <label>排序 <select value={stagingSort} onChange={e=>{setStagingSort(e.target.value);setStagingPage(1)}}><option value="conflict_first">冲突优先</option><option value="kind">按类型</option></select></label>
        </div>
        <div className="table-scroll"><table><thead><tr><th>类型</th><th>本地 ID</th><th>单元</th><th>修订</th><th>审核状态</th><th>冲突/说明</th><th>详情</th></tr></thead><tbody>
          {(staging.items??[]).map(item=><tr key={item.asset_id}><td>{item.kind}</td><td>{item.local_id}</td><td>{item.unit??'未知'}</td><td>{item.revision??'未知'}</td><td>{item.disposition??'unknown'}</td><td>{item.kind==='conflict'||item.disposition==='needs_review'?'冲突或待人工审核':''}{item.reason?` ${item.reason}`:''}</td><td><details><summary>展开</summary><pre className="staging-details">{stringifyLossless(item.details??{},null,2)}</pre></details></td></tr>)}
        </tbody></table></div>
        <div className="row"><button className="light" disabled={(staging.page??1)<=1} onClick={()=>setStagingPage(page=>Math.max(1,page-1))}>上一页</button><button className="light" disabled={(staging.page??1)>=(staging.pages??1)} onClick={()=>setStagingPage(page=>page+1)}>下一页</button></div>
      </> : <p>{staging?.message||'暂无 Schema 002 staging 预览'}</p>}
    </div>
    <div className="file-picker"><label className="upload"><Upload size={16}/>候选 JSON<input aria-label="候选 JSON" type="file" accept=".json,application/json" disabled={busy} onChange={async e=>{
      const file=e.target.files?.[0];
      setCandidate(undefined);
      setReport(undefined);
      setFilename(file?.name??'');
      setError('');
      if(!file) return;
      setBusy(true);
      try { setCandidate(parseLossless(await file.text())); }
      catch(err) { setError((err as Error).message); }
      finally { setBusy(false); }
    }}/></label><p className={'file-name'+(filename?'':' empty')}>{filename||'尚未选择文件'}</p></div>
    <button disabled={busy||!candidate} onClick={()=>void execute(false)}>预览导入</button>
    {report&&<>
      <p role="status">{report.committed?'已提交':'预览结果'} · {Object.entries(report.counts).map(([key,n])=>labels[key]+' '+n).join(' · ')}</p>
      {!report.committed&&(report.counts.conflict>0||report.counts.invalid>0)&&
        <p role="alert">本批存在冲突或无效记录，不可写入。请先在临时环境处理冲突、修正无效记录后重新预览。</p>}
      {!report.committed&&!report.counts.invalid&&!report.counts.conflict&&report.counts.new>0&&!isFormal&&
        <button disabled={busy} onClick={()=>{if(confirm('确认写入本批原著候选快照？')) void execute(true)}}>确认写入</button>}
      {!report.committed&&!report.counts.invalid&&!report.counts.conflict&&report.counts.new>0&&isFormal&&
        <p role="status">正式环境禁止写入：已隐藏「确认写入」。请切换到临时环境后再写入本批候选。</p>}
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
        {record.relationships&&<pre>{stringifyLossless(record.relationships,null,2)}</pre>}
        {record.errors?.length?<pre>{stringifyLossless(record.errors,null,2)}</pre>:null}
        {record.status==='conflict'&&<><h3>已有证据</h3><pre>{stringifyLossless(record.existing,null,2)}</pre>
          <h3>候选证据</h3><pre>{stringifyLossless(record.incoming,null,2)}</pre></>}
      </details>)}
    </>}
    {error&&<p role="alert">{error}</p>}
  </section>;
}
