import {useEffect, useState, useMemo, useCallback, useRef} from 'react';
import {stringifyLossless, parseLossless, LosslessNumber} from './losslessJson';
import {
  DISPOSITION, BUSINESS_CATEGORY_LABELS, KIND_LABELS, businessEntries, businessMap, displayName, kindLabel,
  dispositionLabel, sourceTypeLabel, verificationLabel, formatDisplayValue, fieldLabel,
  collectChapters, formatChapters, deriveAssociations, collectSourceRefs, locatorSummary,
  stableCanonical, cloneLossless, diffValues, diffStatusLabel, isPlainObject, isTechnicalKey,
} from './stagingReviewModel';
import './stagingReview.css';

type Api = (path: string, method?: string, body?: unknown) => Promise<any>;
type Row = Record<string, any>;
type Msg = {type: 'info' | 'success' | 'error' | 'conflict'; text: string};
type DetailTab = 'overview' | 'evidence' | 'versions' | 'review';
type VersionView = 'diff' | 'original' | 'candidate' | 'history';
type FieldType = 'text' | 'number' | 'boolean' | 'null' | 'json';
type EditorField = {fid: string; key: string; value: any; type: FieldType; path: string[]};

const MULTILINE_FIELD_KEYS = new Set([
  'description', 'notes', 'summary', 'background', 'biography', 'raw_text_excerpt',
  'evidence_text', 'evidence', 'quote', 'raw_value', 'effect', 'effects', 'restrictions',
  'trigger_conditions', 'applicable_scope', 'exceptions', 'review_notes',
]);

const FIELD_TYPE_OPTIONS: Row = {text: '文本', number: '数字', boolean: '布尔', null: '空值', json: 'JSON'};
const DETAIL_TABS: {key: DetailTab; label: string}[] = [
  {key: 'overview', label: '结构化资料'},
  {key: 'evidence', label: '来源与证据'},
  {key: 'versions', label: '原始与修订'},
  {key: 'review', label: '审核编辑'},
];
let _fidSeq = 0;
function nextFid(): string { return `wf${++_fidSeq}_${Date.now().toString(36)}`; }
function localTime(value: string): string {
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? value : d.toLocaleString('zh-CN', {hour12: false});
}
function emptyEvidence() {
  return {loading: false, loaded: false, items: [] as EvidenceItem[], unresolved: [] as {source_id: string; reason: string}[], error: ''};
}

function detectFieldType(v: any): FieldType {
  if (v === null || v === undefined) return 'null';
  if (v instanceof LosslessNumber) return 'number';
  const t = typeof v;
  if (t === 'string') return 'text';
  if (t === 'number' || t === 'bigint') return 'number';
  if (t === 'boolean') return 'boolean';
  return 'json';
}
function fieldToRaw(v: any, t: FieldType): string {
  if (t === 'null') return v === null || v === undefined ? 'null' : String(v);
  if (v === null || v === undefined) return '';
  if (t === 'json') return stringifyLossless(v, null, 2);
  if (t === 'boolean') return v ? 'true' : 'false';
  if (t === 'number') return stringifyLossless(v);
  return String(v);
}
function isMultilineField(key: string, value: any): boolean {
  if (typeof value === 'string' && value.includes('\n')) return true;
  return MULTILINE_FIELD_KEYS.has(key);
}
function coerceFieldValue(raw: string, t: FieldType): {ok: true; value: any} | {ok: false; error: string} {
  switch (t) {
    case 'text': return {ok: true, value: raw};
    case 'null': {
      const s = raw.trim().toLowerCase();
      if (s === '' || s === 'null') return {ok: true, value: null};
      return {ok: false, error: '空值类型只能填写 null 或留空'};
    }
    case 'boolean': {
      const s = raw.trim().toLowerCase();
      if (s === 'true') return {ok: true, value: true};
      if (s === 'false') return {ok: true, value: false};
      return {ok: false, error: '布尔类型只能填写 true 或 false'};
    }
    case 'number': {
      const s = raw.trim();
      if (s === '') return {ok: false, error: '数值不能为空'};
      let parsed: any;
      try { parsed = parseLossless(s); } catch { return {ok: false, error: '不是合法数值（仅支持整数与小数）'}; }
      if (typeof parsed === 'number') {
        if (!Number.isFinite(parsed)) return {ok: false, error: '数值超出可表示范围'};
        return {ok: true, value: parsed};
      }
      if (typeof parsed === 'bigint' || parsed instanceof LosslessNumber) return {ok: true, value: parsed};
      return {ok: false, error: '不是合法数值（仅支持整数与小数）'};
    }
    case 'json': {
      try { return {ok: true, value: parseLossless(raw)}; } catch { return {ok: false, error: 'JSON 解析失败，请检查格式'}; }
    }
  }
}

function buildCandidate(fields: EditorField[]): Row {
  const out: Row = {};
  for (const f of fields) {
    let target = out;
    for (const segment of f.path) {
      if (!isPlainObject(target[segment])) target[segment] = {};
      target = target[segment];
    }
    target[f.key] = f.value;
  }
  return out;
}

function Pager({offset, limit, total, onChange}: {offset: number; limit: number; total: number; onChange: (o: number) => void}) {
  const pages = Math.max(1, Math.ceil(total / limit));
  const page = Math.floor(offset / limit) + 1;
  const from = total ? offset + 1 : 0;
  const to = Math.min(offset + limit, total);
  return <div className="row">
    <span>{total ? `第 ${from}–${to} 条 / 共 ${total} 条 · 第 ${page}/${pages} 页` : '共 0 条'}</span>
    <span>
      <button className="light" disabled={offset <= 0} onClick={() => onChange(Math.max(0, offset - limit))}>上一页</button>{' '}
      <button className="light" disabled={offset + limit >= total} onClick={() => onChange(offset + limit)}>下一页</button>
    </span>
  </div>;
}

function ValueCell({value}: {value: any}) {
  if (value === null || value === undefined) return <span className="review-unknown">未知</span>;
  if (isPlainObject(value) || Array.isArray(value)) {
    const summary = Array.isArray(value) ? `数组（${value.length} 项）` : `对象（${Object.keys(value).length} 个字段）`;
    return <details><summary>{summary}</summary><pre>{stringifyLossless(value, null, 2)}</pre></details>;
  }
  return <>{formatDisplayValue(value)}</>;
}

function valueText(value: any): string {
  if (value === undefined) return '—';
  if (value === null) return '未知';
  if (isPlainObject(value) || Array.isArray(value)) return stringifyLossless(value, null, 2);
  return formatDisplayValue(value);
}

type EvidenceItem = {
  source_id: string; title: string; source_type_label?: string; chapter?: string | number | null;
  chapter_title?: string | null; locator?: string; quote?: string; summary?: string;
  verification?: string; raw: any;
};
type EvidenceResolution = ReturnType<typeof emptyEvidence>;

function firstText(m: Row, keys: string[]): string {
  for (const k of keys) {
    const v = m[k];
    if (typeof v === 'string' && v.trim()) return v.trim();
    if (typeof v === 'number' || typeof v === 'bigint') return String(v);
  }
  return '';
}
function mergedBusinessFields(asset: Row): Row {
  const orig = businessMap(asset.original_payload);
  const cand = isPlainObject(asset.candidate) && Object.keys(asset.candidate).length ? businessMap(asset.candidate) : {};
  return {...orig, ...cand};
}
function buildEvidenceFromStagingAsset(ref: {source_id: string; target_asset_id?: string}, asset: Row): EvidenceItem {
  const m = mergedBusinessFields(asset);
  const candidateOrOriginal = isPlainObject(asset.candidate) && Object.keys(asset.candidate).length ? asset.candidate : asset.original_payload;
  const chapters = collectChapters(asset, candidateOrOriginal);
  const title = firstText(m, ['source_title', 'work_title', 'title', 'name']) || `来源证据（${kindLabel(asset.kind)}）`;
  const quote = firstText(m, ['evidence_text', 'quote', 'raw_text_excerpt', 'evidence', 'excerpt']);
  const summary = firstText(m, ['summary', 'description']);
  const locator = firstText(m, ['source_locator', 'location']) || locatorSummary(asset.locator);
  const chapter = m.chapter_number ?? m.chapter ?? chapters[0] ?? null;
  const chapterTitle = firstText(m, ['chapter_title']) || null;
  const srcType = typeof m.source_type === 'string' ? sourceTypeLabel(m.source_type) : '';
  const verification = verificationLabel(m.verification_status ?? m.review_status);
  return {
    source_id: ref.source_id, title,
    ...(srcType ? {source_type_label: srcType} : {}),
    chapter: chapter as any, chapter_title: chapterTitle,
    ...(locator ? {locator} : {}), ...(quote ? {quote} : {}), ...(summary ? {summary} : {}),
    ...(verification ? {verification} : {}),
    raw: m,
  };
}
function buildEvidenceFromSourceReference(ref: {source_id: string; target_asset_id?: string}, r: Row): EvidenceItem {
  const s = isPlainObject(r?.source) ? r.source : {};
  const ctx = isPlainObject(r?.context) ? r.context : {};
  const chapters = Array.isArray(r?.chapters) ? r.chapters : [];
  const chapter = s.chapter_number ?? ctx.chapter ?? (chapters[0]?.number ?? null);
  const title = (typeof s.title === 'string' && s.title.trim()) ? s.title.trim() : '未命名来源';
  const srcType = typeof s.source_type === 'string' && s.source_type.trim() ? sourceTypeLabel(s.source_type) : '';
  const locator = firstText(ctx, ['locator_short', 'location', 'source_locator']) || firstText(s, ['location']);
  const quote = firstText(s, ['quote']) || firstText(ctx, ['quote']);
  const summary = firstText(ctx, ['summary', 'notes']) || firstText(s, ['notes']);
  const verification = verificationLabel(ctx.verification_status ?? s.verification_status);
  const chapterTitle = (typeof s.chapter_title === 'string' && s.chapter_title.trim())
    ? s.chapter_title.trim()
    : (typeof ctx.chapter_title === 'string' && ctx.chapter_title.trim() ? ctx.chapter_title.trim() : null);
  return {
    source_id: ref.source_id, title,
    ...(srcType ? {source_type_label: srcType} : {}),
    chapter: chapter as any, chapter_title: chapterTitle,
    ...(locator ? {locator} : {}), ...(quote ? {quote} : {}), ...(summary ? {summary} : {}),
    ...(verification ? {verification} : {}),
    raw: {source: s, context: ctx, chapters},
  };
}

export default function StagingReviewWorkbench({api, initialAssetId, onDirtyChange}: {
  api: Api; initialAssetId?: string | null; onDirtyChange?: (dirty: boolean) => void;
}) {
  const LIMIT = 20;
  const [schema, setSchema] = useState<Row | undefined>();
  const [schemaLoading, setSchemaLoading] = useState(true);
  const [schemaError, setSchemaError] = useState('');
  const [facets, setFacets] = useState<Row | null>(null);

  const [kindFilter, setKindFilter] = useState('');
  const [dispFilter, setDispFilter] = useState('');
  const [qInput, setQInput] = useState('');
  const [qDeb, setQDeb] = useState('');
  const [unitFilter, setUnitFilter] = useState('');
  const [businessCategoryFilter, setBusinessCategoryFilter] = useState('');
  const [chapterFilter, setChapterFilter] = useState('');
  const [offset, setOffset] = useState(0);
  const [items, setItems] = useState<Row[]>([]);
  const [total, setTotal] = useState(0);
  const [listLoading, setListLoading] = useState(false);
  const [listError, setListError] = useState('');
  const [listNonce, setListNonce] = useState(0);
  const listReqId = useRef(0);

  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [asset, setAsset] = useState<Row | null>(null);
  const [assetLoading, setAssetLoading] = useState(false);
  const [assetError, setAssetError] = useState('');
  const assetReqId = useRef(0);
  const detailRef = useRef<HTMLDivElement>(null);

  const [revisions, setRevisions] = useState<Row[]>([]);
  const [revisionsLoading, setRevisionsLoading] = useState(false);
  const [revisionsError, setRevisionsError] = useState('');
  const revisionsReqId = useRef(0);

  const [fields, setFields] = useState<EditorField[]>([]);
  const [keyDrafts, setKeyDrafts] = useState<Row>({});
  const [valDrafts, setValDrafts] = useState<Row>({});
  const [fieldErrors, setFieldErrors] = useState<Row>({});
  const [baseline, setBaseline] = useState<Row>({});
  const [assetReason, setAssetReason] = useState('');
  const [disposition, setDisposition] = useState('unreviewed');
  const [msg, setMsg] = useState<Msg | null>(null);
  const [saving, setSaving] = useState(false);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [conflict, setConflict] = useState<{baseRevision: number; serverRevision: number; serverCandidate: Row} | null>(null);

  const [detailTab, setDetailTab] = useState<DetailTab>('overview');
  const [versionView, setVersionView] = useState<VersionView>('diff');
  const [historyPick, setHistoryPick] = useState<number | null>(null);
  const [evidence, setEvidence] = useState<EvidenceResolution>(emptyEvidence());
  const evidenceReqId = useRef(0);

  const isTemp = schema?.mode === 'temp';
  const candidate = useMemo(() => buildCandidate(fields), [fields]);
  const activeData = useMemo(() => asset ? candidate : {}, [asset, candidate]);
  const shownName = useMemo(() => asset ? displayName({...asset, candidate}) : '', [asset, candidate]);
  const candidateValid = fields.every((f) => {
    const k = keyDrafts[f.fid] !== undefined ? keyDrafts[f.fid] : f.key;
    return k.trim() !== '' && !fieldErrors[f.fid];
  });
  const candidateDirty = !!asset && stableCanonical(candidate) !== stableCanonical(baseline);
  const dirty = !!asset && (
    candidateDirty ||
    assetReason !== (typeof asset.reason === 'string' ? asset.reason : '') ||
    disposition !== (typeof asset.disposition === 'string' ? asset.disposition : 'unreviewed')
  );
  const chapters = useMemo(() => collectChapters(asset, activeData), [asset, activeData]);
  const associations = useMemo(() => deriveAssociations(activeData, typeof asset?.kind === 'string' ? asset.kind : ''), [activeData, asset?.kind]);
  const refs = useMemo(() => collectSourceRefs(asset), [asset]);
  const originalPayload = isPlainObject(asset?.original_payload) ? asset!.original_payload : {};
  const originalDiff = useMemo(() => diffValues(originalPayload, candidate), [originalPayload, candidate]);
  const baselineDiff = useMemo(() => diffValues(baseline, candidate), [baseline, candidate]);
  const conflictDiff = useMemo(() => conflict ? diffValues(conflict.serverCandidate, candidate) : [], [conflict, candidate]);
  const latestRevision = revisions.length ? revisions[revisions.length - 1] : null;

  const loadFacets = useCallback(async () => {
    try { const f = await api('/v2/catalog/facets'); setFacets(f); } catch { /* kind fallback remains available */ }
  }, [api]);

  useEffect(() => { const t = setTimeout(() => setQDeb(qInput), 350); return () => clearTimeout(t); }, [qInput]);
  useEffect(() => { setOffset(0); }, [kindFilter, dispFilter, qDeb, unitFilter, businessCategoryFilter, chapterFilter]);

  useEffect(() => {
    if (!schema || !schema.staging_enabled) return;
    let active = true;
    const req = ++listReqId.current;
    setListLoading(true); setListError('');
    const p = new URLSearchParams();
    if (kindFilter) p.set('kind', kindFilter);
    if (dispFilter) p.set('disposition', dispFilter);
    if (qDeb) p.set('q', qDeb);
    if (unitFilter) p.set('unit', unitFilter);
    if (businessCategoryFilter) p.set('business_category', businessCategoryFilter);
    if (chapterFilter.trim()) p.set('chapter', chapterFilter.trim());
    p.set('limit', String(LIMIT)); p.set('offset', String(offset));
    api('/v2/staging/assets?' + p.toString())
      .then((r) => { if (active && req === listReqId.current) { setItems(r.items ?? []); setTotal(r.total ?? 0); } })
      .catch((e: any) => { if (active && req === listReqId.current) { setListError(String(e?.message ?? e)); setItems([]); setTotal(0); } })
      .finally(() => { if (active && req === listReqId.current) setListLoading(false); });
    return () => { active = false; };
  }, [api, schema, kindFilter, dispFilter, qDeb, unitFilter, businessCategoryFilter, chapterFilter, offset, listNonce]);

  const loadFacetsOnce = useCallback(() => { void loadFacets(); }, [loadFacets]);
  useEffect(() => {
    let active = true;
    setSchemaLoading(true); setSchemaError('');
    api('/v2/schema').then((s) => {
      if (!active) return;
      setSchema(s);
      if (s?.staging_enabled) loadFacetsOnce();
    }).catch((e: any) => {
      if (!active) return;
      setSchema(undefined); setFacets(null);
      setSchemaError(e?.status === 503 ? 'Schema 9 未就绪，请先完成数据迁移后重试。' : String(e?.message ?? e));
    }).finally(() => { if (active) setSchemaLoading(false); });
    return () => { active = false; };
  }, [api, loadFacetsOnce]);

  useEffect(() => {
    if (!dirty) return;
    const handler = (e: BeforeUnloadEvent) => { e.preventDefault(); e.returnValue = ''; };
    window.addEventListener('beforeunload', handler);
    return () => window.removeEventListener('beforeunload', handler);
  }, [dirty]);

  useEffect(() => { onDirtyChange?.(dirty); }, [dirty, onDirtyChange]);
  useEffect(() => () => { onDirtyChange?.(false); }, [onDirtyChange]);

  function fieldsFromCandidate(c: unknown) {
    const obj = isPlainObject(c) ? c : {};
    const next: EditorField[] = [];
    for (const [k, v] of Object.entries(obj)) {
      if (k === 'payload' && isPlainObject(v) && Object.keys(v).length > 0) {
        for (const [pk, pv] of Object.entries(v)) {
          next.push({fid: nextFid(), key: pk, value: pv, type: detectFieldType(pv), path: ['payload']});
        }
      } else {
        next.push({fid: nextFid(), key: k, value: v, type: detectFieldType(v), path: []});
      }
    }
    setFields(next);
    setKeyDrafts({}); setValDrafts({}); setFieldErrors({});
  }
  function applyAssetToForm(a: Row) {
    setAsset(a);
    fieldsFromCandidate(a.candidate ?? {});
    setBaseline(cloneLossless(isPlainObject(a.candidate) ? a.candidate : {}));
    setAssetReason(typeof a.reason === 'string' ? a.reason : '');
    setDisposition(typeof a.disposition === 'string' ? a.disposition : 'unreviewed');
    setConfirmOpen(false); setConflict(null); setHistoryPick(null);
    setEvidence(emptyEvidence()); evidenceReqId.current++;
  }

  const loadRevisions = useCallback(async (assetId: string) => {
    const req = ++revisionsReqId.current;
    setRevisionsLoading(true); setRevisionsError('');
    try {
      const r = await api('/v2/staging/assets/' + encodeURIComponent(assetId) + '/revisions');
      if (req !== revisionsReqId.current) return;
      setRevisions(r.revisions ?? []);
    } catch (e: any) {
      if (req === revisionsReqId.current) { setRevisions([]); setRevisionsError(String(e?.message ?? e)); }
    } finally {
      if (req === revisionsReqId.current) setRevisionsLoading(false);
    }
  }, [api]);

  async function openAsset(id: string, opts: {keepMessage?: boolean} = {}) {
    const req = ++assetReqId.current;
    setSelectedId(id);
    setAssetError(''); setAssetLoading(true);
    setAsset(null);
    setRevisions([]); setRevisionsError('');
    setConflict(null); setConfirmOpen(false); setHistoryPick(null);
    setDetailTab('overview'); setVersionView('diff');
    setEvidence(emptyEvidence()); evidenceReqId.current++;
    if (!opts.keepMessage) setMsg(null);
    try {
      const r = await api('/v2/staging/assets/' + encodeURIComponent(id));
      if (req !== assetReqId.current) return;
      applyAssetToForm(r.asset);
      void loadRevisions(id);
    } catch (e: any) {
      if (req === assetReqId.current) { setAsset(null); setAssetError(String(e?.message ?? e)); }
    } finally {
      if (req === assetReqId.current) setAssetLoading(false);
    }
  }

  useEffect(() => {
    if (initialAssetId) void openAsset(initialAssetId);
  }, [initialAssetId]);

  function selectAsset(id: string) {
    if (id === selectedId && asset) return;
    if (dirty && !window.confirm('当前资料有未保存修改，切换后修改将丢失。确认切换？')) return;
    void openAsset(id);
  }
  function closeDetail() {
    if (dirty && !window.confirm('当前资料有未保存修改，关闭后修改将丢失。确认关闭？')) return;
    assetReqId.current++; revisionsReqId.current++; evidenceReqId.current++;
    setSelectedId(null); setAsset(null); setMsg(null); setConflict(null);
    setEvidence(emptyEvidence());
  }
  function discardAndReload() {
    if (!asset) return;
    void openAsset(asset.asset_id);
  }
  function reloadWithConfirm() {
    if (!asset) return;
    if (dirty && !window.confirm('重新载入将放弃未保存修改，确认？')) return;
    void openAsset(asset.asset_id, {keepMessage: true});
  }

  function touchDraft() { setMsg(null); setConfirmOpen(false); }
  function changeFieldKey(fid: string, typed: string) {
    touchDraft();
    setKeyDrafts((d) => ({...d, [fid]: typed}));
    if (typed.trim() === '') { setFieldErrors((fe) => ({...fe, [fid]: '字段名不能为空'})); return; }
    const self = fields.find((x) => x.fid === fid);
    const samePath = (a: string[], b: string[]) => a.length === b.length && a.every((v, i) => v === b[i]);
    if (fields.some((f) => f.fid !== fid && f.key === typed && samePath(f.path, self?.path ?? []))) {
      setFieldErrors((fe) => ({...fe, [fid]: `字段名「${typed}」已存在，请勿重复`})); return;
    }
    setFields((fs) => fs.map((f) => f.fid === fid ? {...f, key: typed} : f));
    setFieldErrors((fe) => { const n = {...fe}; delete n[fid]; return n; });
  }
  function changeFieldValue(fid: string, raw: string) {
    touchDraft();
    setValDrafts((d) => ({...d, [fid]: raw}));
    const f = fields.find((x) => x.fid === fid);
    if (!f) return;
    const r = coerceFieldValue(raw, f.type);
    if (r.ok) {
      setFields((fs) => fs.map((x) => x.fid === fid ? {...x, value: r.value} : x));
      setFieldErrors((fe) => { const n = {...fe}; delete n[fid]; return n; });
    } else {
      setFieldErrors((fe) => ({...fe, [fid]: r.error}));
    }
  }
  function changeFieldType(fid: string, type: FieldType) {
    touchDraft();
    const f = fields.find((x) => x.fid === fid);
    if (!f) return;
    const raw = valDrafts[fid] !== undefined ? valDrafts[fid] : fieldToRaw(f.value, f.type);
    const r = coerceFieldValue(raw, type);
    setFields((fs) => fs.map((x) => x.fid === fid ? {...x, type, value: r.ok ? r.value : x.value} : x));
    if (r.ok) setFieldErrors((fe) => { const n = {...fe}; delete n[fid]; return n; });
    else setFieldErrors((fe) => ({...fe, [fid]: r.error}));
  }
  function removeField(fid: string) {
    touchDraft();
    setFields((fs) => fs.filter((f) => f.fid !== fid));
    setKeyDrafts((d) => { const n = {...d}; delete n[fid]; return n; });
    setValDrafts((d) => { const n = {...d}; delete n[fid]; return n; });
    setFieldErrors((fe) => { const n = {...fe}; delete n[fid]; return n; });
  }
  function addField() {
    touchDraft();
    const fid = nextFid();
    setFields((fs) => [...fs, {fid, key: '', value: '', type: 'text', path: []}]);
    setKeyDrafts((d) => ({...d, [fid]: ''}));
    setFieldErrors((fe) => ({...fe, [fid]: '字段名不能为空'}));
  }

  function requestSubmit() {
    if (!asset) return;
    if (!isTemp) { setMsg({type: 'error', text: '当前为正式环境，审核写入已禁用。'}); return; }
    if (disposition !== 'unreviewed' && !assetReason.trim()) {
      setMsg({type: 'error', text: '审核原因必填：除「未审核」外均需填写原因。'}); return;
    }
    if (!candidateValid) {
      setMsg({type: 'error', text: '候选字段存在错误（重名、空字段名或无效类型值），请修正后再提交。'}); return;
    }
    setMsg(null); setConfirmOpen(true);
  }

  async function refreshAfterSave(assetId: string) {
    void loadFacets();
    setListNonce((n) => n + 1);
    const req = ++assetReqId.current;
    const [r, rv] = await Promise.all([
      api('/v2/staging/assets/' + encodeURIComponent(assetId)),
      api('/v2/staging/assets/' + encodeURIComponent(assetId) + '/revisions').catch(() => null),
    ]);
    if (req !== assetReqId.current) return;
    const a = r.asset;
    applyAssetToForm(a);
    if (rv) { setRevisions(rv.revisions ?? []); setRevisionsLoading(false); setRevisionsError(''); }
    else void loadRevisions(assetId);
  }

  async function confirmSubmit() {
    if (!asset || saving) return;
    if (!isTemp) { setMsg({type: 'error', text: '当前为正式环境，审核写入已禁用。'}); return; }
    if (disposition !== 'unreviewed' && !assetReason.trim()) {
      setMsg({type: 'error', text: '审核原因必填：除「未审核」外均需填写原因。'}); setConfirmOpen(false); return;
    }
    if (!candidateValid) {
      setMsg({type: 'error', text: '候选字段存在错误（重名、空字段名或无效类型值），请修正后再提交。'}); setConfirmOpen(false); return;
    }
    const assetId = asset.asset_id;
    const expected = asset.revision ?? 0;
    const payload: Row = {expected_revision: expected, candidate: cloneLossless(candidate), disposition};
    if (assetReason.trim()) payload.reason = assetReason.trim();
    setSaving(true); setMsg(null);
    try {
      const res: Row = await api('/v2/staging/assets/' + encodeURIComponent(assetId), 'PATCH', payload);
      const savedRevision = res.revision ?? expected + 1;
      const savedDisposition = res.disposition ?? disposition;
      setConfirmOpen(false); setConflict(null);
      const savedText = `审核已保存：修订 v${savedRevision} · 状态 ${dispositionLabel(savedDisposition)}`;
      setMsg({type: 'success', text: savedText});
      void loadFacets();
      try { await refreshAfterSave(assetId); setMsg({type: 'success', text: `审核已保存：修订 v${savedRevision} · 状态 ${dispositionLabel(savedDisposition)}`}); }
      catch (refreshError: any) { setMsg({type: 'info', text: `${savedText}（刷新详情失败，请手动重新载入：${String(refreshError?.message ?? refreshError)}）`}); }
    } catch (e: any) {
      setConfirmOpen(false);
      if (e?.status === 409) {
        try {
          const latestRes = await api('/v2/staging/assets/' + encodeURIComponent(assetId));
          const latest = latestRes.asset;
          const latestCandidate = isPlainObject(latest.candidate) ? latest.candidate : {};
          setAsset((prev) => prev ? {...prev, ...latest} : latest);
          setBaseline(cloneLossless(latestCandidate));
          setConflict({baseRevision: expected, serverRevision: latest.revision ?? 0, serverCandidate: latestCandidate});
          void loadRevisions(assetId);
          void loadFacets();
          setListNonce((n) => n + 1);
          setMsg({type: 'conflict', text: `版本冲突：提交基于修订 v${expected}，服务器已更新到修订 v${latest.revision ?? '?'}。未自动覆盖其他修订，你的未保存修改已保留；请核对与最新版本的差异后再次确认提交。`});
        } catch (loadErr: any) {
          setMsg({type: 'error', text: `版本冲突，且载入最新版本失败：${String(loadErr?.message ?? loadErr)}。你的未保存修改已保留，未覆盖服务器修订。`});
        }
      } else {
        setMsg({type: 'error', text: String(e?.message ?? e)});
      }
    } finally {
      setSaving(false);
    }
  }

  async function resolveEvidence() {
    if (!asset) return;
    const req = ++evidenceReqId.current;
    const currentRefs = collectSourceRefs(asset);
    if (currentRefs.length === 0) {
      setEvidence({loading: false, loaded: true, items: [], unresolved: [], error: ''});
      return;
    }
    setEvidence((prev) => ({...prev, loading: true, error: ''}));
    try {
      const results = await Promise.all(currentRefs.map(async (ref) => {
        if (ref.target_asset_id) {
          try {
            const r = await api('/v2/staging/assets/' + encodeURIComponent(ref.target_asset_id));
            if (req !== evidenceReqId.current) return null;
            return {ok: true as const, item: buildEvidenceFromStagingAsset(ref, r.asset)};
          } catch (e: any) {
            if (e?.status !== 404) {
              if (req !== evidenceReqId.current) return null;
              return {ok: false as const, source_id: ref.source_id, reason: String(e?.message ?? e)};
            }
          }
        }
        try {
          const r = await api('/v2/sources/' + encodeURIComponent(ref.source_id));
          if (req !== evidenceReqId.current) return null;
          return {ok: true as const, item: buildEvidenceFromSourceReference(ref, r)};
        } catch (e: any) {
          if (req !== evidenceReqId.current) return null;
          return {ok: false as const, source_id: ref.source_id, reason: e?.status === 404 ? '未找到对应来源记录' : String(e?.message ?? e)};
        }
      }));
      if (req !== evidenceReqId.current) return;
      const items: EvidenceItem[] = [];
      const unresolved: {source_id: string; reason: string}[] = [];
      for (const r of results) {
        if (!r) continue;
        if (r.ok) items.push(r.item); else unresolved.push({source_id: r.source_id, reason: r.reason});
      }
      setEvidence({loading: false, loaded: true, items, unresolved, error: ''});
    } catch (e: any) {
      if (req === evidenceReqId.current) setEvidence({loading: false, loaded: true, items: [], unresolved: [], error: String(e?.message ?? e)});
    }
  }

  function renderValueCell(key: string, value: any) {
    if (value === null || value === undefined) return <span className="review-unknown">未知</span>;
    return <ValueCell value={value}/>;
  }

  const kindOptions = useMemo(() => {
    const list: {key: string; label: string}[] = [];
    const seen = new Set<string>();
    const add = (k: string) => { if (!k || seen.has(k)) return; seen.add(k); list.push({key: k, label: KIND_LABELS[k] ?? k}); };
    for (const k of Object.keys(KIND_LABELS)) add(k);
    for (const row of facets?.staging?.by_kind ?? []) add(row.key);
    for (const row of items) if (row.kind) add(row.kind);
    return list;
  }, [facets, items]);

  const businessFieldList = fields.filter((f) => {
    const eff = keyDrafts[f.fid] !== undefined ? keyDrafts[f.fid] : f.key;
    return eff.trim() === '' || !isTechnicalKey(eff);
  });
  const technicalFieldList = fields.filter((f) => {
    const eff = keyDrafts[f.fid] !== undefined ? keyDrafts[f.fid] : f.key;
    return eff.trim() !== '' && isTechnicalKey(eff);
  });

  function renderFieldRow(f: EditorField) {
    const keyText = keyDrafts[f.fid] !== undefined ? keyDrafts[f.fid] : f.key;
    const valText = valDrafts[f.fid] !== undefined ? valDrafts[f.fid] : fieldToRaw(f.value, f.type);
    const err = fieldErrors[f.fid];
    const complex = f.type === 'json';
    const multiline = !complex && f.type === 'text' && isMultilineField(keyText.trim(), f.value);
    return <div className="inlineform" key={f.fid} data-path={f.path.length ? f.path.join('.') : ''}>
      <input aria-label="字段名" value={keyText} onChange={(e) => changeFieldKey(f.fid, e.target.value)} placeholder="字段名" disabled={!isTemp || saving} title={f.path.length ? `路径：${f.path.join('.')}.${f.key}` : undefined}/>
      <select aria-label="字段类型" value={f.type} onChange={(e) => changeFieldType(f.fid, e.target.value as FieldType)} disabled={!isTemp || saving} title="显式选择类型，避免自动转换">
        {Object.entries(FIELD_TYPE_OPTIONS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
      </select>
      {complex || multiline
        ? <textarea rows={3} value={valText} onChange={(e) => changeFieldValue(f.fid, e.target.value)} placeholder={complex ? 'JSON' : '值'} disabled={!isTemp || saving} aria-label="字段值"/>
        : <input aria-label="字段值" value={valText} onChange={(e) => changeFieldValue(f.fid, e.target.value)} placeholder="值" disabled={!isTemp || saving}/>}
      <button type="button" className="light" onClick={() => removeField(f.fid)} disabled={!isTemp || saving}>删除</button>
      {err && <span className="notice error" style={{margin: 0}}>{err}</span>}
    </div>;
  }

  const selectedRevision = historyPick !== null ? revisions.find((r) => r.revision === historyPick) ?? null : null;

  return <section className="box review-workbench">
    <div className="heading">
      <div><h2>资料审核工作台</h2><p>核对候选资料、来源证据与历史修订，确认后提交审核；原始资料只读保留。</p></div>
      <button className="light" onClick={() => { void loadFacets(); setListNonce((n) => n + 1); }}>刷新</button>
    </div>
    {schemaError && <p className="notice error">{schemaError}</p>}
    {schemaLoading && <p className="notice">正在加载 Schema 9 审核环境…</p>}
    {schema && <>
      <div className="inset">
        <b className={'review-env ' + (isTemp ? 'temp' : 'formal')}>{isTemp ? '临时环境（可写审核）' : '正式环境（只读）'}</b>
        <span> · Schema {schema.schema_version} · 临时审核 {schema.staging_enabled ? '已启用' : '未启用'}</span>
        {!isTemp && <span> · 审核写入已禁用（仅临时环境可写）</span>}
      </div>
      {!schema.staging_enabled && <p className="notice">当前数据库未启用临时审核目录（staging_assets）。</p>}

      {schema.staging_enabled && <>
        <div className="row">
          <label>分类<select aria-label="资料分类" value={kindFilter} onChange={(e) => setKindFilter(e.target.value)}>
            <option value="">全部分类</option>
            {kindOptions.map((k) => <option key={k.key} value={k.key}>{k.label}</option>)}
          </select></label>
          <label>审核状态<select aria-label="列表审核状态" value={dispFilter} onChange={(e) => setDispFilter(e.target.value)}>
            <option value="">全部状态</option>
            {Object.entries(DISPOSITION).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select></label>
          <label>业务分类<select aria-label="业务分类" value={businessCategoryFilter} onChange={(e) => setBusinessCategoryFilter(e.target.value)}>
            <option value="">全部分类</option>
            {(facets?.staging?.by_business_category ?? []).map((x: Row) => <option key={x.key} value={x.key}>{BUSINESS_CATEGORY_LABELS[x.key] ?? x.key}（{x.count}）</option>)}
          </select></label>
          <label>章节<input aria-label="章节" type="number" min="0" value={chapterFilter} onChange={(e) => setChapterFilter(e.target.value)} placeholder="如 701"/></label>
          <label>批次 / 单元<input aria-label="批次单元" value={unitFilter} onChange={(e) => setUnitFilter(e.target.value)} placeholder="如 0701-0825"/></label>
          <label>搜索<input value={qInput} onChange={(e) => setQInput(e.target.value)} placeholder="资产 ID 或 local_id"/></label>
          <span>{listLoading ? '加载中…' : `共 ${total} 条审核资料`}</span>
        </div>
        {listError && <p role="alert" className="notice error">审核资料列表加载失败：{listError}</p>}
        <div className="tablewrap">
          <table>
            <thead><tr><th>名称</th><th>分类</th><th>所属章节</th><th>单元</th><th>当前审核状态</th><th>修订</th><th>操作</th></tr></thead>
            <tbody>
              {listLoading && items.length === 0 ? <tr><td colSpan={7}>加载中…</td></tr> :
                items.length === 0 ? <tr><td colSpan={7}>没有匹配的审核资料。</td></tr> :
                items.map((item) => {
                  const itemChapters = collectChapters(item, isPlainObject(item.candidate) && Object.keys(item.candidate).length ? item.candidate : item.original_payload);
                  const active = item.asset_id === selectedId;
                  return <tr key={item.asset_id} className={active ? 'review-row-active' : ''}>
                    <td><b>{displayName(item)}</b><small>{item.local_id ?? '—'}</small></td>
                    <td>{kindLabel(item.kind)} <small>{item.kind}</small></td>
                    <td>{formatChapters(itemChapters)}</td>
                    <td>{item.unit ?? '未提供'}</td>
                    <td><span className={'review-status st-' + (item.disposition ?? 'unreviewed')}>{dispositionLabel(item.disposition)}</span></td>
                    <td>v{item.revision ?? 0}</td>
                    <td><button className="light" onClick={() => selectAsset(item.asset_id)}>审核 / 查看</button></td>
                  </tr>;
                })}
            </tbody>
          </table>
        </div>
        <Pager offset={offset} limit={LIMIT} total={total} onChange={setOffset}/>

        {assetError && <p role="alert" className="notice error">审核资料详情加载失败：{assetError}</p>}
        {assetLoading && <p className="notice">正在加载审核资料详情…</p>}
        {selectedId && asset && <div className="inset review-detail" ref={detailRef}>
          <div className="review-detail-head">
            <div>
              <h3>{shownName} <span className={'review-status st-' + (asset.disposition ?? 'unreviewed')}>{dispositionLabel(asset.disposition)}</span></h3>
              <p>
                {kindLabel(asset.kind)} · 所属章节：{formatChapters(chapters)} · 当前修订 v{asset.revision ?? 0} · 单元：{asset.unit ?? '未提供'}
                {dirty && <span className="review-dirty" role="status"> · 有未保存修改</span>}
              </p>
            </div>
            <div className="row">
              {dirty && <button className="light" disabled={saving} onClick={discardAndReload}>放弃修改并重新载入</button>}
              <button className="light" disabled={saving} onClick={reloadWithConfirm}>重新载入</button>
              <button className="light" disabled={saving} onClick={closeDetail}>关闭</button>
            </div>
          </div>

          {dirty && <p className="notice review-dirty-banner" role="status">有未保存修改，尚未提交审核。保存前会再次确认；切换资料将提示放弃修改。</p>}
          {msg && <p role="status" className={'notice ' + (msg.type === 'error' ? 'error' : msg.type === 'conflict' ? 'review-notice-conflict' : '')}>
            {msg.text}
            {msg.type === 'conflict' && conflict && <button className="light" style={{marginLeft: 8}} onClick={() => setDetailTab('review')}>查看版本冲突</button>}
          </p>}

          <div className="review-tabs" role="tablist">
            {DETAIL_TABS.map((t) => <button key={t.key} type="button" role="tab" aria-selected={detailTab === t.key} className={detailTab === t.key ? '' : 'light'} onClick={() => setDetailTab(t.key)}>{t.label}</button>)}
          </div>

          {detailTab === 'overview' && <div className="review-panel" role="tabpanel" aria-label="结构化资料">
            <div className="review-grid">
              <div><span>名称</span><b>{shownName}</b></div>
              <div><span>分类</span><b>{kindLabel(asset.kind)}</b> <small>{asset.kind}</small></div>
              <div><span>所属章节</span><b>{formatChapters(chapters)}</b></div>
              <div><span>当前审核状态</span><b>{dispositionLabel(asset.disposition)}</b></div>
              <div><span>审核原因</span><b>{typeof asset.reason === 'string' && asset.reason.trim() ? asset.reason.trim() : '未填写'}</b></div>
              <div><span>当前修订</span><b>v{asset.revision ?? 0}</b></div>
              <div><span>所属批次 / 单元</span><b>{asset.unit ?? '未提供'}</b></div>
              <div><span>最近修订时间</span><b>{latestRevision?.edited_at ? localTime(String(latestRevision.edited_at)) : '未提供'}</b></div>
            </div>

            <h4>已知业务字段</h4>
            {businessEntries(activeData).length === 0
              ? <p className="notice">当前候选未提供已知业务字段；可在「原始与修订」中核对原始资料。</p>
              : <div className="tablewrap"><table className="review-fields">
                <thead><tr><th>字段</th><th>值</th></tr></thead>
                <tbody>{businessEntries(activeData).map(({key, value}) => <tr key={key}>
                  <td>{fieldLabel(key)}</td>
                  <td>{renderValueCell(key, value)}</td>
                </tr>)}</tbody>
              </table></div>}

            <h4>关联人物 / 职业 / 技能 / 装备</h4>
            <div className="tablewrap"><table className="review-fields">
              <thead><tr><th>关联类型</th><th>关联内容</th></tr></thead>
              <tbody>
                {([
                  ['人物', associations.person], ['职业', associations.profession],
                  ['技能', associations.skill], ['装备', associations.equipment],
                  ...(associations.other.length ? [['其他关联实体', associations.other] as [string, string[]]] : []),
                ] as [string, string[]][]).map(([label, values]) => <tr key={label}>
                  <td>{label}</td>
                  <td>{values.length ? values.map((v) => <span className="review-chip" key={v}>{v}</span>) : <span className="review-unknown">未提供关联信息</span>}</td>
                </tr>)}
              </tbody>
            </table></div>

            <details className="review-tech">
              <summary>内部标识、原始 JSON 与技术字段（默认折叠）</summary>
              <div className="tablewrap"><table className="review-fields">
                <thead><tr><th>技术字段</th><th>值</th></tr></thead>
                <tbody>
                  {[
                    ['资产 ID', asset.asset_id], ['本地 ID', asset.local_id ?? '未提供'], ['分类标识', asset.kind],
                    ['单元', asset.unit ?? '未提供'], ['包校验值', asset.package_sha256 ?? '未提供'],
                    ['行校验值', asset.row_sha256 ?? '未提供'], ['定位信息', asset.locator ?? {}],
                    ['章节列表', asset.chapters ?? []], ['来源引用', asset.source_refs ?? []],
                    ['引用候选', asset.reference_candidates ?? []],
                  ].map(([k, v]) => <tr key={String(k)}><td>{k}</td><td><ValueCell value={v}/></td></tr>)}
                </tbody>
              </table></div>
              <details><summary>完整资产记录 JSON</summary><pre>{stringifyLossless(asset, null, 2)}</pre></details>
            </details>
          </div>}

          {detailTab === 'evidence' && <div className="review-panel" role="tabpanel" aria-label="来源与证据">
            <div className="review-grid">
              <div><span>所属章节</span><b>{formatChapters(chapters)}</b></div>
              <div><span>来源引用数</span><b>{refs.length} 条</b></div>
              <div><span>资料定位</span><b>{locatorSummary(asset.locator) || '未提供定位信息'}</b></div>
              <div><span>证据展示原则</span><b>仅展示真实存在的来源记录</b></div>
            </div>
            {refs.length === 0
              ? <p className="notice">未提供来源证据引用。</p>
              : !evidence.loaded
                ? <div className="inset">
                  <p>共 {refs.length} 条来源引用。证据与定位字段默认折叠，展开后按需读取真实来源记录。</p>
                  <button type="button" disabled={evidence.loading} onClick={() => void resolveEvidence()}>{evidence.loading ? '加载来源证据…' : '展开来源与证据'}</button>
                </div>
                : <>
                  {evidence.error && <p className="notice error">来源证据加载失败：{evidence.error}</p>}
                  {evidence.items.length === 0
                    ? <p className="notice">未找到可展示的真实来源记录。</p>
                    : <div className="review-evidence-list">
                      {evidence.items.map((item) => <div className="inset review-evidence" key={item.source_id}>
                        <p><b>{item.title}</b>{item.source_type_label ? ` · ${item.source_type_label}` : ''}{item.chapter !== null && item.chapter !== undefined && item.chapter !== '' ? ` · 第 ${item.chapter} 章` : ''}{item.chapter_title ? ` · ${item.chapter_title}` : ''}</p>
                        {item.verification && <p>核验状态：{item.verification}</p>}
                        {item.locator && <p>来源定位：{item.locator}</p>}
                        {item.quote && <blockquote>{item.quote}</blockquote>}
                        {item.summary && <p>说明：{item.summary}</p>}
                        <details><summary>证据详细字段（默认折叠）</summary><pre>{stringifyLossless(item.raw, null, 2)}</pre></details>
                      </div>)}
                    </div>}
                  {evidence.unresolved.length > 0 && <div className="notice review-unresolved">
                    <b>未解析引用（不计为证据）</b>
                    <p>以下引用未找到对应来源记录：{evidence.unresolved.map((u) => u.source_id).join('、')}</p>
                    <details><summary>未解析详情</summary><ul>{evidence.unresolved.map((u) => <li key={u.source_id}>{u.source_id}：{u.reason}</li>)}</ul></details>
                  </div>}
                  <div className="row"><button type="button" className="light" disabled={evidence.loading} onClick={() => void resolveEvidence()}>重新加载来源证据</button></div>
                </>}
          </div>}

          {detailTab === 'versions' && <div className="review-panel" role="tabpanel" aria-label="原始与修订">
            <div className="row review-subtabs">
              {([
                ['diff', '字段差异'], ['original', '原始资料'], ['candidate', '当前候选修订'], ['history', '历史版本'],
              ] as [VersionView, string][]).map(([k, label]) => <button key={k} type="button" className={versionView === k ? '' : 'light'} onClick={() => setVersionView(k)}>{label}</button>)}
            </div>
            {dirty && <p className="notice review-dirty-banner" role="status">当前候选包含未保存修改（尚未提交审核）。</p>}

            {versionView === 'diff' && <>
              <h4>字段差异：原始资料（只读） → 当前候选修订{dirty ? '（含未保存修改）' : ''}</h4>
              <p className="quality-note">共 {originalDiff.length} 处字段差异。原始资料保持只读不变，候选修订保存后追加到修订历史。</p>
              {originalDiff.length === 0
                ? <p className="notice">原始资料与当前候选没有字段差异。</p>
                : <div className="tablewrap"><table className="review-diff-table">
                  <thead><tr><th>字段路径</th><th>变化</th><th>原始资料</th><th>当前候选</th></tr></thead>
                  <tbody>{originalDiff.map((d) => <tr key={d.path + d.status}>
                    <td><code>{d.path}</code></td>
                    <td><span className={'review-diff-badge diff-' + d.status}>{diffStatusLabel(d.status)}</span></td>
                    <td><pre className="review-diff-value">{d.status === 'added' ? '—' : valueText(d.from)}</pre></td>
                    <td><pre className="review-diff-value">{d.status === 'removed' ? '—' : valueText(d.to)}</pre></td>
                  </tr>)}</tbody>
                </table></div>}
            </>}

            {versionView === 'original' && <>
              <h4>原始资料（只读，不可修改）</h4>
              <p className="quality-note">原始资产内容保持不可变；审核编辑只作用于候选修订，不修改此处原始记录。</p>
              <pre>{stringifyLossless(originalPayload, null, 2)}</pre>
            </>}

            {versionView === 'candidate' && <>
              <h4>当前候选修订（v{asset.revision ?? 0}{dirty ? '，含未保存修改' : ''}）</h4>
              <p className="quality-note">以下为当前候选内容；未保存修改仅在确认提交后写入新的修订记录。</p>
              <pre>{stringifyLossless(candidate, null, 2)}</pre>
            </>}

            {versionView === 'history' && <>
              <h4>历史修订记录</h4>
              {revisionsLoading && revisions.length === 0 ? <p>加载修订历史…</p> :
                revisionsError ? <p role="alert" className="notice error">修订历史加载失败：{revisionsError}</p> :
                revisions.length === 0 ? <p className="notice">暂无修订记录。</p> :
                <div className="tablewrap"><table>
                  <thead><tr><th>修订</th><th>状态</th><th>原因</th><th>编辑者</th><th>编辑时间</th><th>操作</th></tr></thead>
                  <tbody>{[...revisions].reverse().map((r) => <tr key={r.revision}>
                    <td>#{r.revision}</td>
                    <td>{dispositionLabel(r.disposition)}</td>
                    <td>{r.reason ?? '—'}</td>
                    <td>{r.edited_by ?? '—'}</td>
                    <td>{r.edited_at ? localTime(String(r.edited_at)) : '—'}</td>
                    <td><button type="button" className="light" onClick={() => setHistoryPick(r.revision)}>查看此版本</button></td>
                  </tr>)}</tbody>
                </table></div>}
              {selectedRevision && <div className="inset review-history-view">
                <h4>历史版本 #{selectedRevision.revision}</h4>
                <p>状态：{dispositionLabel(selectedRevision.disposition)} · 原因：{selectedRevision.reason ?? '未填写'} · 编辑者：{selectedRevision.edited_by ?? '—'} · 时间：{selectedRevision.edited_at ? localTime(String(selectedRevision.edited_at)) : '—'}</p>
                <pre>{stringifyLossless(selectedRevision.candidate ?? {}, null, 2)}</pre>
              </div>}
            </>}
          </div>}

          {detailTab === 'review' && <div className="review-panel" role="tabpanel" aria-label="审核编辑">
            <div className="inset">
              <p>当前服务器状态：<b>{dispositionLabel(asset.disposition)}</b> · 服务器最新修订 v{asset.revision ?? 0} · 本次提交将基于修订 v{asset.revision ?? 0} 追加新修订。</p>
              {typeof asset.reason === 'string' && asset.reason.trim() && <p>服务器当前审核原因：{asset.reason.trim()}</p>}
              {!isTemp && <p className="notice">当前为正式环境，审核写入已禁用；仅可查看候选与原始记录。</p>}
            </div>

            {conflict && <div className="inset review-conflict" role="alert">
              <b>版本冲突：未自动覆盖其他修订</b>
              <p>你的提交基于修订 v{conflict.baseRevision}，服务器已更新到修订 v{conflict.serverRevision}。你的未保存修改已保留；请核对与最新服务器候选的差异后，再次点击「保存审核…」并确认提交。</p>
              <div className="row"><button type="button" className="light" disabled={saving} onClick={discardAndReload}>重新载入最新版本（放弃我的修改）</button></div>
              <details open><summary>我的候选与最新服务器候选的差异（{conflictDiff.length} 处）</summary>
                {conflictDiff.length === 0 ? <p>与最新服务器候选没有字段差异。</p> :
                  <div className="tablewrap"><table className="review-diff-table">
                    <thead><tr><th>字段路径</th><th>变化</th><th>最新服务器候选</th><th>我的候选</th></tr></thead>
                    <tbody>{conflictDiff.map((d) => <tr key={d.path + d.status}>
                      <td><code>{d.path}</code></td>
                      <td><span className={'review-diff-badge diff-' + d.status}>{diffStatusLabel(d.status)}</span></td>
                      <td><pre className="review-diff-value">{d.status === 'added' ? '—' : valueText(d.from)}</pre></td>
                      <td><pre className="review-diff-value">{d.status === 'removed' ? '—' : valueText(d.to)}</pre></td>
                    </tr>)}</tbody>
                  </table></div>}
              </details>
            </div>}

            <h4>审核状态与原因</h4>
            <div className="row">
              <label>审核状态<select aria-label="审核状态" value={disposition} disabled={!isTemp || saving} onChange={(e) => { touchDraft(); setDisposition(e.target.value); }}>
                {Object.entries(DISPOSITION).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              </select></label>
              <label>审核原因<input aria-label="审核原因" value={assetReason} disabled={!isTemp || saving} onChange={(e) => { touchDraft(); setAssetReason(e.target.value); }} placeholder="除「未审核」外均需填写原因"/></label>
            </div>
            <p className="quality-note">除「未审核」外均需填写审核原因（与数据库约束一致）。不新增审核状态，不批量自动审核。</p>

            <h4>候选字段{isTemp ? '（可编辑）' : '（只读）'}</h4>
            {!candidateValid && <p className="notice error">候选字段存在错误（重名、空字段名或类型值无效），修正后才能提交。</p>}
            <div className="form review-editor">
              {businessFieldList.map((f) => renderFieldRow(f))}
              {businessFieldList.length === 0 && technicalFieldList.length === 0 && <p className="notice">当前候选没有字段，可添加字段。</p>}
              {isTemp && <button type="button" className="light" disabled={saving} onClick={addField}>+ 添加字段</button>}
              {technicalFieldList.length > 0 && <details className="review-tech">
                <summary>内部标识与技术字段（{technicalFieldList.length} 项，默认折叠）</summary>
                {technicalFieldList.map((f) => renderFieldRow(f))}
              </details>}
            </div>

            {isTemp ? <>
              <div className="form-actions" style={{marginTop: 14}}>
                <button type="button" disabled={saving || assetLoading} onClick={requestSubmit}>保存审核…</button>
                <button type="button" className="light" disabled={saving} onClick={reloadWithConfirm}>重新载入最新版本</button>
              </div>
              {confirmOpen && <div className="inset review-confirm" role="dialog" aria-label="确认保存审核">
                <h4>保存前确认</h4>
                <p>资料：<b>{shownName}</b>（{asset.local_id ?? asset.asset_id}）· 基于服务器修订 v{asset.revision ?? 0} 提交。</p>
                <ul>
                  <li>审核状态：{dispositionLabel(disposition)}</li>
                  <li>审核原因：{assetReason.trim() || '（未填写）'}</li>
                  <li>候选字段变更：{baselineDiff.length ? `${baselineDiff.length} 处（与服务器当前候选比较）` : '无字段变更'}</li>
                </ul>
                <p className="quality-note">提交将追加到 staging_asset_revisions；原始资料不会被修改。若服务器已有更新修订，将提示版本冲突而不会自动覆盖。</p>
                <div className="form-actions">
                  <button type="button" disabled={saving} onClick={() => void confirmSubmit()}>{saving ? '提交中…' : '确认提交'}</button>
                  <button type="button" className="light" disabled={saving} onClick={() => setConfirmOpen(false)}>取消</button>
                </div>
              </div>}
            </> : <p className="notice">当前为正式环境，审核写入已禁用；仅可查看候选与原始记录。</p>}
          </div>}
        </div>}
      </>}
    </>}
  </section>;
}
