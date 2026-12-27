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
    return {'chapter':chapter,'snapshot':snapshots[0] if snapshots else None,'professions':professions,'skills':filtered('skills'),'equipment':filtered('equipment'),'events':events,'reconstruction_complete':True}
