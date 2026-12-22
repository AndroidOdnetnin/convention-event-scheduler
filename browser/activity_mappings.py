"""Merge reviewed activity metadata into a plan using stable activity IDs."""
import copy
import json
import uuid
from collections import defaultdict

from families import bgg_id, validate_family
from session_rules import title_key

FIELDS = ('base','base_id','expansion','expansion_id','guest','tournament')


def activity_values(state):
    by_group = defaultdict(list)
    for event in state['events']:
        by_group[event['group_id']].append(event)
    membership = {group:family for family in state['families'].values() for group in family['members']}
    result = {}
    for group in state['groups']:
        id = group['id']
        family = membership.get(id,{})
        expansion = state.get('activity_expansions',{}).get(id,{})
        guests = {e['convention_guest'] for e in by_group[id]}
        if not guests:
            guests.add(bool(state['session_rules']['title'].get(title_key(group['name']),{}).get('guest')))
        result[id] = dict(base=family.get('name',''),base_id=family.get('bgg_id') or '',
                          expansion=expansion.get('name',''),expansion_id=expansion.get('id') or '',
                          guest=guests.pop() if len(guests)==1 else None,
                          tournament=state['tournaments']['activities'].get(id,family.get('tournament',False)))
    return result


def clean(field, value):
    if field in ('guest','tournament'):
        if value is None or type(value) is bool:
            return value
        if isinstance(value,str) and value.strip().upper() in ('TRUE','FALSE'):
            return value.strip().upper()=='TRUE'
        raise ValueError('Use TRUE or FALSE for guest and tournament flags.')
    if field.endswith('_id'):
        return bgg_id(value) or ''
    if value is None:
        return ''
    if not isinstance(value,str) or len(value.strip()) > (160 if field=='base' else 100):
        raise ValueError('Game and expansion names must fit the planner name fields.')
    return value.strip()


def prepare(state, rows):
    """Validate the entire batch before a database write. Omitted rows are untouched."""
    if not isinstance(rows,list):
        raise ValueError('Expected a list of reviewed activities.')
    values = activity_values(state)
    groups = {g['id']:g['name'] for g in state['groups']}
    by_name = defaultdict(list)
    for id,name in groups.items():
        by_name[title_key(name)].append(id)
    families = copy.deepcopy(state['families'])
    rules = copy.deepcopy(state['session_rules'])
    tournaments = copy.deepcopy(state['tournaments'])
    expansions = copy.deepcopy(state.get('activity_expansions',{}))
    membership = {g:id for id,f in families.items() for g in f['members']}
    new_groups, changed, seen = {}, [], set()
    requested = {}
    for row in rows:
        if (not isinstance(row,dict) or not isinstance(row.get('id'),str)
                or not isinstance(row.get('name'),str) or not isinstance(row.get('before'),dict)
                or not isinstance(row.get('after'),dict)):
            raise ValueError('Invalid activity mapping row.')
        id, name = row['id'], row['name'].strip()
        if not name or len(name)>300: raise ValueError('Each activity needs a name of 1–300 characters.')
        new = not id
        if new:
            matches = by_name[title_key(name)]
            if len(matches)>1: raise ValueError('Match this activity by its ID: '+name)
            id = matches[0] if matches else str(uuid.uuid5(uuid.NAMESPACE_URL,state['edition']+'/activity/'+title_key(name)))
            if id not in groups:
                groups[id]=name
                matches.append(id)
                new_groups[id]=name
        elif id not in groups:
            raise ValueError('Activity ID no longer exists: '+name)
        if id in seen: raise ValueError('Repeated activity row: '+name)
        seen.add(id)
        before, after = row['before'], row['after']
        if not set(after)<=set(FIELDS) or (not new and set(before)!=set(after)):
            raise ValueError('Invalid edited columns for '+name)
        current = values.get(id,dict(base='',base_id='',expansion='',expansion_id='',guest=False,tournament=False))
        edits = {}
        for key,value in after.items():
            wanted=clean(key,value)
            if not new and clean(key,before[key])==wanted: continue
            if current[key]==wanted and not (new and id in new_groups and key=='tournament'): continue
            if not new and current[key]!=clean(key,before[key]):
                raise ValueError(f'{name}: {key} changed in the planner after export. Review this row.')
            if new and id in values and current[key] not in ('',None,False):
                raise ValueError('The new row matches an already mapped activity. Use its exported ID: '+name)
            edits[key]=wanted
        if not edits and id not in new_groups: continue
        desired = dict(current,**edits)
        changed.append(name)
        if set(edits) & {'base','base_id','expansion','expansion_id'}:
            base, number = desired['base'], desired['base_id']
            exp, exp_id = desired['expansion'], desired['expansion_id']
            if not base and (number or exp or exp_id) or exp_id and not exp:
                raise ValueError('Supply the corresponding game name for '+name)
            old_id = membership.get(id)
            old = families.get(old_id,{})
            variant = old.get('members',{}).get(id,'Standard')
            variant_id = old.get('variant_bgg_ids',{}).get(variant)
            dest = None
            if base:
                named=[fid for fid,f in families.items() if f['name'].casefold()==base.casefold()]
                numbered=[fid for fid,f in families.items() if number and f.get('bgg_id')==number]
                if not {'base','base_id'} & edits.keys() and old_id:
                    named,numbered=[old_id],[]
                matches=set(named+numbered)
                if len(matches)>1: raise ValueError('Conflicting family name and BGG ID for '+name)
                dest=next(iter(matches),None)
                if dest is None and old_id and set(old['members'])=={id}:
                    dest=old_id
                if dest is None:
                    dest=str(uuid.uuid5(uuid.NAMESPACE_URL,state['edition']+'/family/'+(number or base.casefold())))
                    if dest in families:
                        raise ValueError('Review the existing family with a conflicting identity for '+name)
                    families[dest]=dict(name=base,bgg_id=number or None,members={},variant_bgg_ids={},preferred_variant=None,
                                        required_variants=[],priority=False,repeat_rule='family',guest_policy='prefer',tournament=False)
                family=families[dest]
                if dest!=old_id and number and family.get('bgg_id') not in (None,number):
                    raise ValueError('Conflicting BGG IDs for '+base)
                if ('base_id' in edits and dest==old_id) or (dest!=old_id and number and not family.get('bgg_id')):
                    family['bgg_id']=number or None
                if 'base' in edits:
                    if dest!=old_id and family['name'].casefold()!=base.casefold():
                        raise ValueError('The base game name disagrees with its existing BGG ID for '+name)
                    family['name']=base
                requested[id]={k:desired[k] for k in ('base','base_id') if k in edits}
                if exp and (variant=='Standard' or variant==current['expansion']):
                    variant,variant_id=exp,exp_id or None
                elif current['expansion'] and variant==current['expansion'] and not exp:
                    variant,variant_id='Standard',None
                family['members'][id]=variant
                if variant_id:
                    existing=family['variant_bgg_ids'].get(variant)
                    if existing and existing!=variant_id and current['expansion_id']!=existing:
                        raise ValueError('Conflicting variant BGG IDs for '+variant)
                    family['variant_bgg_ids'][variant]=variant_id
                elif exp and variant==exp and 'expansion_id' in edits:
                    family['variant_bgg_ids'].pop(variant,None)
            if old_id and old_id!=dest: old['members'].pop(id,None)
            if dest: membership[id]=dest
            else: membership.pop(id,None)
            if exp: expansions[id]=dict(name=exp,id=exp_id or None)
            else: expansions.pop(id,None)
        if 'tournament' in edits:
            if type(edits['tournament']) is not bool: raise ValueError('Choose TRUE or FALSE for '+name)
            tournaments['activities'][id]=edits['tournament']
        if 'guest' in edits:
            value=edits['guest']
            if type(value) is not bool: raise ValueError('Choose TRUE or FALSE for '+name)
            events=[e for e in state['events'] if e['group_id']==id]
            for key in {title_key(e['title']) for e in events} or {title_key(name)}:
                shared=any(title_key(e['title'])==key and e['group_id']!=id for e in state['events'])
                if not shared:
                    rule=rules['title'].setdefault(key,{'policy':None})
                    rule['guest']=value
            for e in events:
                listing=rules['title'].get(title_key(e['title']),{})
                if e['id'] in rules['session'] or listing.get('guest',False)!=value:
                    rules['session'].setdefault(e['id'],{'policy':None})['guest']=value
    if not changed: return {},{},[]
    for fid,family in list(families.items()):
        if not family['members']:
            if (family['priority'] or family['required_variants'] or family['preferred_variant']
                    or family.get('guest_policy')=='prioritize' or fid in state.get('quick_avoid',{}).get('families',[])):
                raise ValueError('Moving every member would remove preferences for '+family['name']+'. Review that family first.')
            del families[fid]
            continue
        variants=set(family['members'].values())
        family['variant_bgg_ids']={k:v for k,v in family.get('variant_bgg_ids',{}).items() if k in variants}
        # Protect existing preferences if the workbook would remove their last variant.
        families[fid]=validate_family(family,[{'id':g} for g in groups],families,fid)
    for group,fields in requested.items():
        family=families[membership[group]]
        resolved={'base':family['name'],'base_id':family['bgg_id'] or ''}
        if any(resolved[k]!=value for k,value in fields.items()):
            raise ValueError('Conflicting edits to the same base game for '+groups[group])
    return dict(families=families,session_rules=rules,tournaments=tournaments,activity_expansions=expansions),new_groups,changed


def save(store, state, rows):
    settings, added, changed=prepare(state,rows)
    if not changed: return False
    with store.connect() as db:
        for id,name in added.items():
            db.execute('INSERT INTO activity_groups(id,name,default_key) VALUES(?,?,?)',(id,name,title_key(name)))
        if added:
            old=db.execute("SELECT value FROM settings WHERE key='review_activity_ids'").fetchone()
            settings['review_activity_ids']=sorted(set(json.loads(old[0]) if old else [])|set(added))
        db.executemany('INSERT OR REPLACE INTO settings VALUES(?,?)',[(k,json.dumps(v)) for k,v in settings.items()])
        store._bump(db)
    return True
