"""Read-only, contract-based classification audit for Schema 9 canon assets."""
import argparse, json, zipfile
from collections import Counter, defaultdict
from pathlib import Path

MAPPING = {
    'entity_candidate': ('entities', 'entity_context'),
    'character_snapshot': ('character_profiles', 'character_snapshots'),
    'growth_event': ('growth_events',),
    'profession_candidate': ('professions', 'profession_stages', 'profession_stage_growth'),
    'ability_candidate': ('skills', 'ability_definition_context'),
    'ability_instance_candidate': ('character_skill_instances',),
    'acquisition_candidate': ('acquisition_events',),
    'item_candidate': ('equipment', 'item_definition_context', 'item_profiles'),
    'item_instance_candidate': ('character_equipment_instances',),
    'mechanism_observation': ('observations',),
    'fact_observation': ('observations',),
    'source_evidence': ('source_documents', 'document_chapters', 'source_reference_context'),
}
RAW_KINDS = {'raw_record'}
EVIDENCE_KINDS = {'legacy_item_projection', 'legacy_skill_projection', 'legacy_ability_evidence', 'legacy_item_evidence', 'source_evidence'}

def _rows(path):
    with zipfile.ZipFile(path) as archive:
        for name in sorted(n for n in archive.namelist() if n.endswith('.jsonl') and '/data/' in n):
            for line_no, line in enumerate(archive.read(name).decode('utf-8').splitlines(), 1):
                if line.strip(): yield name, line_no, json.loads(line)

def audit(path):
    counts, categories, examples, findings = Counter(), Counter(), defaultdict(list), []
    for file, line, row in _rows(path):
        kind, aid = row.get('kind'), row.get('asset_id') or row.get('local_id')
        counts[kind] += 1
        if kind in RAW_KINDS:
            category = '原始数据保留'
        elif kind in EVIDENCE_KINDS:
            category = '来源证据'
        elif kind in MAPPING:
            category = '结构可映射记录'
        elif kind in {'review_issue', 'conflict'}:
            category = '历史审核问题'
        else:
            category = '缺少设计依据的记录'
        categories[category] += 1
        if len(examples[category]) < 5: examples[category].append({'asset_id': aid, 'kind': kind, 'file': file, 'line': line})
        if kind not in RAW_KINDS and not isinstance(row.get('payload'), dict):
            findings.append({'asset_id': aid, 'kind': kind, 'category': '结构不合格记录', 'file': file, 'line': line, 'issue': 'payload is not an object'})
    return {'input': str(Path(path).resolve()), 'read_only': True, 'records': sum(counts.values()), 'kind_counts': dict(counts), 'classification_counts': dict(categories), 'classification_examples': dict(examples), 'mapping': MAPPING, 'findings': findings, 'pending_external_decisions': [{'kind': 'profession_candidate', 'question': 'profession stages and growth relationship semantics'}, {'kind': 'ability_instance_candidate', 'question': 'ability instance identity and field mapping'}, {'kind': 'item_instance_candidate', 'question': 'item instance identity and field mapping'}], 'summary': {'records': sum(counts.values()), 'finding_count': len(findings)}}

def main():
    parser = argparse.ArgumentParser(); parser.add_argument('input', type=Path); args = parser.parse_args(); report = audit(args.input); print(json.dumps(report, ensure_ascii=False, indent=2)); return 3 if report['findings'] else 0

if __name__ == '__main__': raise SystemExit(main())
