from . import character_growth
from .storage import StorageError
def state_at(c,eid,chapter):
    if chapter<0: raise StorageError('章节必须为非负整数')
    current=character_growth.list_state(c,eid); events=[e for e in current['events'] if e['chapter']<=chapter]
    def filtered(key):
        out=[]
        for item in current[key]:
            if item['acquired_chapter']>chapter: continue
            related=[e for e in events if e.get('after',{}).get('id')==item['id'] or e.get('before',{}).get('id')==item['id']]
            if any(e['kind'].endswith('_removed') and e.get('after',{}).get('active')==0 for e in related): continue
            out.append(dict(item))
        return out
    professions=[dict(x) for x in current['professions'] if x['acquired_chapter']<=chapter]
    snapshots=[dict(x) for x in c.execute('SELECT * FROM character_snapshots WHERE character_id=? AND chapter<=? ORDER BY chapter DESC,created_at DESC',(eid,chapter))]
    snapshot=snapshots[0] if snapshots else None
    attributes=[]
    if snapshot:
        attributes=[dict(row) for row in c.execute('SELECT * FROM snapshot_attribute_values WHERE snapshot_id=?',(snapshot['id'],))]
    revisions=[event['revision'] for event in events]
    order_valid=revisions==sorted(revisions) and len(revisions)==len(set(revisions))
    source_ids=sorted({event['source_id'] for event in events if event.get('source_id')})
    return {'chapter':chapter,'snapshot':snapshot,'snapshot_attributes':attributes,'professions':professions,'skills':filtered('skills'),'equipment':filtered('equipment'),'events':events,'event_order_valid':order_valid,'source_ids':source_ids,'calculation_trace':{'base_attributes':attributes,'event_count':len(events),'note':'按章节保留原始快照和事件输入，未知公式不自动推导'},'reconstruction_complete':order_valid}
