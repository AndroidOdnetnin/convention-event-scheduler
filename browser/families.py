"""Reviewed activity families, explainable title matches, and scheduling identities."""
import hashlib
import re
from collections import defaultdict
from difflib import SequenceMatcher
from functools import lru_cache


def base_title(title):
    title=re.split(r'\s+with\s+',title,flags=re.I)[0]
    title=re.sub(r'\b(deluxe|collector[’\']?s? edition|special edition)\b','',title,flags=re.I)
    return ' '.join(re.findall(r'\w+',title.casefold()))


def suggest(groups,events,different_games=()):
    by_group=defaultdict(list)
    for e in events:
        if e.get('present') or e.get('registered'):by_group[e['group_id']].append(e)
    data=tuple(sorted((g['id'],g['name'],len(by_group[g['id']]),tuple(sorted({e.get('type','') for e in by_group[g['id']]})),tuple(sorted({e.get('description','') for e in by_group[g['id']]}))) for g in groups if by_group[g['id']]))
    # Matching does not depend on slider settings or the current catalog filters.
    blocked={frozenset(pair) for pair in different_games}
    result=[]
    counts={row[0]:row[2] for row in data}
    for match in _suggest(data):
        ids=match['groups']
        pairs=[(a,b) for i,a in enumerate(ids) for b in ids[i+1:]]
        if not any(frozenset(pair) in blocked for pair in pairs):
            result.append(match);continue
        for pair in pairs:
            if frozenset(pair) in blocked:continue
            result.append(dict(match,groups=list(pair),key=hashlib.sha256('|'.join(pair).encode()).hexdigest()[:24],session_count=sum(counts[g] for g in pair)))
    return result


@lru_cache(maxsize=4)
def _suggest(data):
    bases=defaultdict(list);result=[];strong_pairs=set()
    for row in data:bases[base_title(row[1])].append(row)
    def add(rows,level,reasons,name):
        ids=sorted(r[0] for r in rows)
        result.append(dict(key=hashlib.sha256('|'.join(ids).encode()).hexdigest()[:24],name=name,confidence=level,groups=ids,session_count=sum(r[2] for r in rows),reasons=reasons))
    for base,rows in bases.items():
        if len(rows)<2 or len(base)<5:continue
        add(rows,'strong',['Same base title after ignoring punctuation, capitalization, host suffixes and edition qualifiers.','Check descriptions before confirming; an edition label does not prove identical rules.'],base.title())
        strong_pairs.update(frozenset((a[0],b[0])) for i,a in enumerate(rows) for b in rows[i+1:])
    stop={'the','a','an','of','and','with','to','for','in','game','games'}
    for i,a in enumerate(data):
        ta=set(base_title(a[1]).split())-stop
        for b in data[i+1:]:
            if frozenset((a[0],b[0])) in strong_pairs:continue
            tb=set(base_title(b[1]).split())-stop
            if not ta&tb:continue
            ratio=SequenceMatcher(None,base_title(a[1]),base_title(b[1])).ratio()
            words_a=set(re.findall(r'\w+',' '.join(a[4]).casefold()))-stop
            words_b=set(re.findall(r'\w+',' '.join(b[4]).casefold()))-stop
            overlap=len(words_a&words_b)/max(1,len(words_a|words_b))
            if ratio>=.82 or (min(len(words_a),len(words_b))>=20 and overlap>=.65):
                reasons=['Shared title words: '+', '.join(sorted(ta&tb))+'. Shared series, designer or organizer wording does not establish the same game.']
                if overlap>=.65 and min(len(words_a),len(words_b))>=20:reasons.append('Substantial overlap in imported descriptions.')
                if set(a[3])&set(b[3]):reasons.append('The listings share an event type.')
                add([a,b],'possible',reasons,a[1])
    return sorted(result,key=lambda m:(m['confidence']!='strong',m['name'],m['key']))


def bgg_id(value):
    if value is None or value=='':return None
    if type(value) not in (str,int) or not re.fullmatch(r'[0-9]{1,12}',str(value).strip()) or int(value)<=0:
        raise ValueError('BGG IDs must be positive whole numbers of up to 12 digits, or blank.')
    return str(int(value))


def validate_family(config,groups,families,id):
    if not isinstance(config,dict):raise ValueError('Invalid family settings.')
    c=dict(config);c.setdefault('bgg_id',None);c.setdefault('variant_bgg_ids',{});c.setdefault('guest_policy','prefer');c.setdefault('tournament',False)
    if set(c)!={'name','repeat_rule','priority','preferred_variant','required_variants','members','bgg_id','variant_bgg_ids','guest_policy','tournament'}:raise ValueError('Invalid family settings.')
    if not isinstance(c['name'],str) or not 1<=len(c['name'].strip())<=160:raise ValueError('Enter a family name of 1-160 characters.')
    if c['guest_policy'] not in ('none','prefer','prioritize'):raise ValueError('Choose a valid family guest preference.')
    if type(c['tournament']) is not bool:raise ValueError('Tournament must be true or false.')
    c['name']=c['name'].strip()
    if any(f['name'].casefold()==c['name'].casefold() for key,f in families.items() if key!=id):raise ValueError('Another family already uses that name.')
    if c['repeat_rule'] not in ('default','family','variant') or type(c['priority']) is not bool:raise ValueError('Invalid family repeat rule or priority.')
    if not isinstance(c['members'],dict) or not c['members']:raise ValueError('Select at least one activity group.')
    available={g['id'] for g in groups};occupied={g for key,f in families.items() if key!=id for g in f['members']}
    canonical={};members={}
    for group,variant in c['members'].items():
        if group not in available:raise ValueError('Unknown activity group.')
        if group in occupied:raise ValueError('An activity group already belongs to another family. Edit that family first.')
        if not isinstance(variant,str) or not 1<=len(variant.strip())<=100:raise ValueError('Each selected group needs a variant name of 1-100 characters.')
        name=variant.strip();members[group]=canonical.setdefault(name.casefold(),name)
    c['members']=members;variants=set(members.values())
    if c['preferred_variant'] is not None and c['preferred_variant'] not in variants:raise ValueError('Choose a preferred variant from this family.')
    if not isinstance(c['required_variants'],list) or any(not isinstance(v,str) or v not in variants for v in c['required_variants']):raise ValueError('Choose required variants from this family.')
    c['required_variants']=sorted(set(c['required_variants']))
    c['bgg_id']=bgg_id(c['bgg_id'])
    if not isinstance(c['variant_bgg_ids'],dict) or any(v not in variants for v in c['variant_bgg_ids']):raise ValueError('BGG variant references must belong to this family.')
    c['variant_bgg_ids']={v:bgg_id(value) for v,value in c['variant_bgg_ids'].items() if value is not None and value!=''}
    return c


def priorities(families):
    required=set();names={}
    for id,f in families.items():
        key='family:'+id;names[key]=f['name']
        if f['priority']:required.add(key)
        for v in set(f['members'].values()):
            key='variant:'+id+':'+v;names[key]=f['name']+' — '+v
            if v in f['required_variants']:required.add(key)
    return required,names


def annotate(events,families):
    membership={g:(id,f,v) for id,f in families.items() for g,v in f['members'].items()}
    result=[]
    for e in events:
        e=dict(e);member=membership.get(e['group_id'])
        if member:
            id,f,v=member
            e.update(family_id=id,family_name=f['name'],variant=v,family_rule=f['repeat_rule'],variant_score=int(v==f['preferred_variant']),family_keys=['family:'+id,'variant:'+id+':'+v])
        result.append(e)
    return result


def requirement_keys(event):
    return frozenset([event['group_id'],*event.get('family_keys',[]),*event.get('session_keys',[])])


def repeat_key(event,avoid_repeats):
    if event.get('family_id'):
        rule=event['family_rule']
        if rule=='family' or (rule=='default' and avoid_repeats):return 'repeat-family:'+event['family_id']
        if rule=='variant':return 'repeat-variant:'+event['family_id']+':'+event['variant']
        return None
    return 'repeat-group:'+event['group_id'] if avoid_repeats else None
