import {parseLossless, stringifyLossless} from './losslessJson';

export type Row = Record<string, any>;
export type RefEntry = {source_id: string; target_asset_id?: string};
export type DiffEntry = {path: string; status: 'added' | 'modified' | 'removed'; from: any; to: any};

export const DISPOSITION: Row = {
  unreviewed: '未审核', needs_review: '待人工审核', accepted: '已接受',
  duplicate: '重复', rejected: '已拒绝', unsupported: '不支持',
};

export const BUSINESS_CATEGORY_LABELS: Row = {
  character: '人物', profession: '职业', ability: '特殊能力', equipment: '装备', item: '物品',
  skill: '技能', specialty: '专长', talent: '天赋', profession_knowledge: '职业知识',
  growth: '成长/获得', observation: '观察资料', review: '审核问题', legacy: '遗留',
  entity_candidate: '候选实体', race: '种族', organization: '组织', faction: '势力',
  civilization: '文明', location: '地点', creature: '生物', technology: '科技',
  blueprint: '机械图纸', quest: '任务', mechanism: '机制', concept: '概念',
  technique: '技法', status: '状态资料', material: '材料', robot: '机械造物',
  consumable: '消耗品', other: '其他', rule: '规则', worldrule: '世界规则',
  worldevent: '世界事件', unknown: '未明确',
};

export const KIND_LABELS: Row = {
  raw_record: '原始记录', fact_observation: '事实观察', source_evidence: '来源证据',
  entity_candidate: '实体候选', growth_event: '成长事件', ability_candidate: '技能/能力候选',
  item_candidate: '装备/物品候选', character_snapshot: '人物快照', profession_candidate: '职业候选',
  acquisition_candidate: '获取事件候选', ability_instance_candidate: '技能/能力实例候选',
  item_instance_candidate: '装备/物品实例候选', mechanism_observation: '机制观察',
  review_issue: '审核问题', conflict: '冲突', processing_queue: '处理队列',
  legacy_ability_evidence: '旧版能力证据', legacy_item_evidence: '旧版物品证据',
  legacy_item_projection: '旧版物品投影', legacy_skill_projection: '旧版技能投影',
  candidate: '候选资料',
};

export const SOURCE_TYPE_LABELS: Row = {
  canon: '原著', derived: '原著推导', fanmade: '原创', modified: '原著改编',
  novel_text: '原著正文', author_character_card: '作者人物卡（作品卡）',
  official_material: '官方资料', fan_work: '同人作品', manual_research: '人工研究整理',
};

export const VERIFICATION_LABELS: Row = {
  verified: '已核验', unverified: '未核验', transcribed: '已转录，待核对',
  derived: '推导', disputed: '存在争议', rejected: '已否决',
};

export const FIELD_LABELS: Row = {
  name: '名称', canonical_name: '规范名称', description: '描述', notes: '备注',
  chapter_number: '章节编号', chapter_title: '章节标题', chapter: '章节',
  subject: '主体', holder: '持有者', owner: '所有者', target: '对象',
  event_type: '事件类型', quality: '品质', level: '等级', type: '类型',
  entity_type: '资料类型', category: '类别', effects: '效果', restrictions: '限制条件',
  status: '状态', confidence: '置信度', raw_value: '原始值', normalized_value: '标准化值',
  raw_text_excerpt: '原文摘录', evidence_text: '证据原文', quote: '原文引用',
  summary: '摘要', source_title: '来源名称', source_locator: '来源定位',
  verification_status: '核验状态', completeness: '完整度', panel: '面板',
};

const TECHNICAL_EXACT = new Set([
  'asset_id', 'local_id', 'unit', 'kind', 'chapters', 'source_refs',
  'reference_candidates', 'locator', 'original_payload', 'ingest_status',
  'package_sha256', 'row_sha256', 'source_book_sha256', 'batch_id',
  'source_batch', 'migration_source_file', 'inherited_source_id',
  'v2_layer_status', 'v2_unit', 'evidence_ids', 'source_evidence_ids',
  'source_record_ids', 'raw_record_id', 'record_id', 'source_id', 'id',
]);

export function isPlainObject(value: unknown): value is Row {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

export function isTechnicalKey(key: string): boolean {
  if (!key) return true;
  if (TECHNICAL_EXACT.has(key)) return true;
  if (/_sha256$/i.test(key)) return true;
  if (/_id$/i.test(key)) return true;
  return false;
}

/** Candidate fields shown as known business data: internal IDs/top-level
 * contract metadata are hidden, and a nested wrapper `payload` object is
 * unwrapped into its business fields. */
export function businessEntries(obj: unknown): {key: string; value: any; nested?: boolean}[] {
  if (!isPlainObject(obj)) return [];
  const out: {key: string; value: any; nested?: boolean}[] = [];
  const seen = new Set<string>();
  for (const [k, v] of Object.entries(obj)) {
    if (k === 'payload' && isPlainObject(v)) {
      for (const [pk, pv] of Object.entries(v)) {
        if (isTechnicalKey(pk) || seen.has(pk)) continue;
        seen.add(pk);
        out.push({key: pk, value: pv, nested: true});
      }
      continue;
    }
    if (isTechnicalKey(k) || seen.has(k)) continue;
    seen.add(k);
    out.push({key: k, value: v});
  }
  return out;
}

export function businessMap(obj: unknown): Row {
  const out: Row = {};
  for (const e of businessEntries(obj)) out[e.key] = e.value;
  return out;
}

/** Business map including ID-valued fields (used only to derive associations). */
function associationMap(obj: unknown): Row {
  if (!isPlainObject(obj)) return {};
  const out: Row = {};
  if (isPlainObject(obj.payload)) Object.assign(out, obj.payload);
  for (const [k, v] of Object.entries(obj)) {
    if (k === 'payload' && isPlainObject(v)) continue;
    out[k] = v;
  }
  return out;
}

function pickNameFrom(obj: unknown): string {
  if (!isPlainObject(obj)) return '';
  const m = businessMap(obj);
  const keys = [
    'canonical_name', 'canonical_name_candidate', 'normalized_name_candidate',
    'name', 'profession_name', 'skill_name', 'ability_name',
    'equipment_name', 'item_name', 'definition_name', 'character_name',
    'mechanism_name', 'chapter_title', 'title',
    'subject', 'holder', 'owner', 'target',
    'raw_name',
  ];
  for (const k of keys) {
    const v = m[k];
    if (typeof v === 'string' && v.trim()) return v.trim();
    if (typeof v === 'number' || typeof v === 'bigint') return String(v);
  }
  return '';
}

export function displayName(asset: Row | null | undefined): string {
  if (!asset) return '';
  const fromCandidate = pickNameFrom(asset.candidate);
  if (fromCandidate) return fromCandidate;
  const fromOriginal = pickNameFrom(asset.original_payload);
  if (fromOriginal) return fromOriginal;
  if (typeof asset.local_id === 'string' && asset.local_id.trim()) return asset.local_id.trim();
  return '未命名资料';
}

export function kindLabel(kind: unknown): string {
  if (typeof kind !== 'string' || !kind.trim()) return '未分类';
  return KIND_LABELS[kind] ?? kind;
}

export function dispositionLabel(value: unknown): string {
  if (typeof value !== 'string' || !value) return '未审核';
  return DISPOSITION[value] ?? value;
}

export function sourceTypeLabel(value: unknown): string {
  if (typeof value !== 'string' || !value.trim()) return '来源类型未提供';
  return SOURCE_TYPE_LABELS[value] ?? value;
}

export function verificationLabel(value: unknown): string {
  if (typeof value !== 'string' || !value.trim()) return '';
  return VERIFICATION_LABELS[value] ?? value;
}

export function formatDisplayValue(value: any): string {
  if (value === null || value === undefined) return '未知';
  if (typeof value === 'string') {
    if (!value.trim()) return '（空）';
    return value;
  }
  if (typeof value === 'number' || typeof value === 'bigint' || typeof value === 'boolean') return String(value);
  return stringifyLossless(value, null, 2);
}

export function fieldLabel(key: string): string {
  const label = FIELD_LABELS[key];
  return label ? `${label}（${key}）` : key;
}

export function collectChapters(asset: Row | null | undefined, obj?: unknown): (number | string)[] {
  const out: (number | string)[] = [];
  const seen = new Set<string>();
  const add = (v: any): void => {
    if (v === null || v === undefined) return;
    if (Array.isArray(v)) { v.forEach(add); return; }
    if (isPlainObject(v)) {
      const n = v.number ?? v.chapter ?? v.chapter_number;
      if (n !== undefined) add(n);
      return;
    }
    if (typeof v === 'number') {
      if (!Number.isFinite(v)) return;
    }
    if (typeof v === 'bigint') { v = v.toString(); }
    if (typeof v === 'string') {
      const s = v.trim();
      if (!s || seen.has(s)) return;
      seen.add(s); out.push(s); return;
    }
    if (typeof v === 'number') {
      const s = String(v);
      if (seen.has(s)) return;
      seen.add(s); out.push(v);
    }
  };
  if (asset) add(asset.chapters);
  const m = obj ? businessMap(obj) : {};
  for (const k of ['chapter_number', 'chapter', 'first_appearance_chapter']) add(m[k]);
  return out;
}

export function formatChapters(chapters: (number | string)[]): string {
  if (!chapters.length) return '未标明章节';
  return chapters.map((c) => `第 ${c} 章`).join('、');
}

function stringValue(value: any): string {
  if (typeof value === 'string') return value.trim();
  if (typeof value === 'number' || typeof value === 'bigint') return String(value);
  return '';
}

export function deriveAssociations(obj: unknown, kind: string): {
  person: string[]; profession: string[]; skill: string[]; equipment: string[]; other: string[];
} {
  const m = isPlainObject(obj) ? associationMap(obj) : {};
  const collect = (keys: string[]): string[] => {
    const out: string[] = [];
    const seen = new Set<string>();
    const add = (v: any): void => {
      if (v === null || v === undefined) return;
      if (Array.isArray(v)) { v.forEach(add); return; }
      if (isPlainObject(v)) {
        const nm = v.name ?? v.title ?? v.canonical_name;
        const id = v.id ?? v.entity_id ?? v.target_entity_id;
        if (nm !== undefined) add(nm);
        if (id !== undefined && String(id) !== String(nm)) add(id);
        return;
      }
      const s = stringValue(v) || (typeof v === 'boolean' ? String(v) : '');
      if (!s || seen.has(s)) return;
      seen.add(s); out.push(s);
    };
    for (const k of keys) {
      if (Object.prototype.hasOwnProperty.call(m, k)) add(m[k]);
    }
    return out;
  };
  const skillKeys = ['skill_name', 'skill_id', 'ability_name', 'ability_id'];
  const equipKeys = ['equipment_name', 'equipment_id', 'item_name', 'item_id'];
  if (kind.startsWith('ability')) skillKeys.push('definition_name', 'definition_id');
  if (kind.startsWith('item') || kind.startsWith('equipment')) equipKeys.push('definition_name', 'definition_id');
  const person = collect(['character_name', 'character_id', 'holder', 'owner', 'subject', 'character']);
  const profession = collect(['profession_name', 'profession_id', 'parent_profession_name', 'parent_profession_id', 'profession']);
  if (kind.startsWith('profession')) profession.push(...collect(['definition_name', 'definition_id']).filter((v) => !profession.includes(v)));
  const skill = collect(skillKeys);
  const equipment = collect(equipKeys);
  const other = collect(['related_entity_ids', 'related_entities', 'related_entity', 'related_entity_names', 'entity_name', 'entity_id']);
  return {person, profession, skill, equipment, other};
}

export function collectSourceRefs(asset: Row | null | undefined): RefEntry[] {
  if (!asset) return [];
  const rcMap = new Map<string, string>();
  const rcList = Array.isArray(asset.reference_candidates) ? asset.reference_candidates : [];
  for (const rc of rcList) {
    if (!isPlainObject(rc)) continue;
    const sid = stringValue(rc.source_id ?? rc.id);
    const tid = stringValue(rc.target_asset_id ?? rc.target);
    if (sid && tid) rcMap.set(sid, tid);
  }
  const out: RefEntry[] = [];
  const seen = new Set<string>();
  const add = (sidRaw: string, tidRaw?: string): void => {
    const sid = sidRaw.trim();
    if (!sid || seen.has(sid)) return;
    seen.add(sid);
    const tid = (tidRaw || rcMap.get(sid) || '').trim();
    out.push(tid ? {source_id: sid, target_asset_id: tid} : {source_id: sid});
  };
  const refs = Array.isArray(asset.source_refs) ? asset.source_refs : [];
  for (const ref of refs) {
    if (typeof ref === 'string' || typeof ref === 'number') add(String(ref));
    else if (isPlainObject(ref)) add(stringValue(ref.source_id ?? ref.id ?? ref.target_asset_id), stringValue(ref.target_asset_id));
  }
  for (const rc of rcList) {
    if (!isPlainObject(rc)) continue;
    add(stringValue(rc.source_id ?? rc.id), stringValue(rc.target_asset_id ?? rc.target));
  }
  return out;
}

export function locatorSummary(locator: unknown): string {
  if (!isPlainObject(locator)) return '';
  const parts: string[] = [];
  const archive = locator.archive ?? locator.source_archive;
  const member = locator.member ?? locator.member_path;
  const line = locator.line ?? locator.line_number;
  if (typeof archive === 'string' && archive.trim()) parts.push(`档案：${archive.trim()}`);
  if (typeof member === 'string' && member.trim()) parts.push(`成员：${member.trim()}`);
  if (line !== undefined && line !== null && String(line).trim()) parts.push(`第 ${line} 行`);
  if (parts.length) return parts.join(' · ');
  const keys = Object.keys(locator).filter((k) => !/_sha256$/i.test(k));
  return keys.slice(0, 3).map((k) => `${k}：${formatDisplayValue(locator[k])}`).join(' · ');
}

export function stableCanonical(value: any): string {
  if (value === null || value === undefined) return 'null';
  if (typeof value === 'bigint') return stringifyLossless(value);
  if (typeof value === 'number' || typeof value === 'boolean' || typeof value === 'string') {
    return stringifyLossless(value);
  }
  if (Array.isArray(value)) return '[' + value.map(stableCanonical).join(',') + ']';
  if (isPlainObject(value)) {
    return '{' + Object.keys(value).sort().map((k) => JSON.stringify(k) + ':' + stableCanonical(value[k])).join(',') + '}';
  }
  return stringifyLossless(value);
}

export function cloneLossless<T>(value: T): T {
  return parseLossless(stringifyLossless(value)) as T;
}

export function diffValues(original: unknown, candidate: unknown): DiffEntry[] {
  const out: DiffEntry[] = [];
  const walk = (a: any, b: any, path: string, hasA: boolean, hasB: boolean): void => {
    if (hasA && hasB && isPlainObject(a) && isPlainObject(b)) {
      const keys = new Set<string>([...Object.keys(a), ...Object.keys(b)]);
      for (const k of keys) {
        walk(a[k], b[k], path ? `${path}.${k}` : k,
          Object.prototype.hasOwnProperty.call(a, k), Object.prototype.hasOwnProperty.call(b, k));
      }
      return;
    }
    if (!hasA && hasB) { out.push({path, status: 'added', from: undefined, to: b}); return; }
    if (hasA && !hasB) { out.push({path, status: 'removed', from: a, to: undefined}); return; }
    if (stableCanonical(a) === stableCanonical(b)) return;
    out.push({path, status: 'modified', from: a, to: b});
  };
  walk(original, candidate, '', true, true);
  return out;
}

export function diffStatusLabel(status: DiffEntry['status']): string {
  if (status === 'added') return '新增';
  if (status === 'removed') return '删除';
  return '修改';
}
