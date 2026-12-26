export type EvidenceSource = {
  title: string;
  source_type: string;
  chapter?: number|null;
  source_locator?: string|null;
  quote?: string|null;
  summary?: string|null;
  grade: string;
  verification_status: string;
};

const sourceTypes: Record<string,string> = {
  novel_text:'原著正文', author_character_card:'作者人物卡（作品卡）',
  official_material:'官方资料', fan_work:'同人作品', manual_research:'人工研究整理', derived:'计算推导',
};
const verificationLabels: Record<string,string> = {
  unverified:'尚未核验', transcribed:'已转录，待核对原始来源', verified:'已核验',
  disputed:'存在争议，等待人工裁决', rejected:'已否决，禁止写入和计算',
};

export function EvidenceDetails({source,confirmed}: {source: EvidenceSource; confirmed?: boolean}){
  return <>
    <p>{sourceTypes[source.source_type]??'来源类型待核实'} · {source.title} · {source.grade} 级</p>
    <p>来源核验状态 {verificationLabels[source.verification_status]??'尚未核验'}</p>
    <p>{confirmed?'可作为已确认原著事实（其明确记载的数值）':'仅作候选参考，不能作为已确认原著事实'}</p>
    <p>来源章节 {source.chapter==null?'未提供':('第 '+source.chapter+' 章')}</p>
    {source.source_locator&&<p>来源定位 {source.source_locator}</p>}
    {source.quote&&<><p>{source.verification_status==='verified'?'原文引用':'引用（待核对）'}</p><blockquote>{source.quote}</blockquote></>}
    {source.summary&&<p>摘要 {source.summary}</p>}
  </>;
}


const fieldGrades: Record<string,string> = {
  A:'原著明确记载', B:'数学推导', C:'机制推测', D:'未知或缺少证据', E:'存在冲突',
};

export function fieldEvidenceLabel(grade?: string|null){
  return grade ? (fieldGrades[grade] ? grade+' 级 · '+fieldGrades[grade] : grade) : '等级未提供';
}
