"""Guest metadata and attendance preferences, separate from game variants."""
POLICIES={'none':'No Preference','prefer':'Prefer Guest Sessions','prioritize':'Prioritize A Guest Session'}


def game_identity(event):
    if event.get('family_id'):
        return ('family', event['family_id'])
    return ('activity', event.get('original_group', event['group_id']))


def title_key(title):
    return ' '.join(title.casefold().split())


def defaults():
    return {'session':{},'title':{}}


def validate_rule(guest,policy):
    if guest is not None and type(guest) is not bool:raise ValueError('Convention Guest must be true, false, or inherited.')
    if policy is not None and (not isinstance(policy,str) or policy not in POLICIES):raise ValueError('Choose a valid guest preference.')
    return dict(guest=guest,policy=policy)


def priorities(rules,families):
    names={'guest-family:'+id:f['name']+' — Convention Guest' for id,f in families.items() if f.get('guest_policy','prefer')=='prioritize'}
    for scope in ('session','title'):
        for key,r in rules.get(scope,{}).items():
            if r.get('policy')=='prioritize' and r.get('guest') is not False:
                names['guest-'+scope+':'+key]='Convention Guest — '+('Session '+key if scope=='session' else key)
    return set(names),names


def annotate(events,rules,families):
    result=[]
    for source in events:
        e=dict(source);key=title_key(e['title']);fid=e.get('family_id')
        direct=rules.get('session',{}).get(e['id'],{});listing=rules.get('title',{}).get(key,{})
        guest=direct.get('guest') if direct.get('guest') is not None else listing.get('guest',False)
        default=families.get(fid,{}).get('guest_policy','prefer')
        policy=direct.get('policy') or listing.get('policy') or default
        keys=[]
        if guest:
            if fid:keys.append('guest-family:'+fid)
            if direct.get('policy')=='prioritize':keys.append('guest-session:'+e['id'])
            if listing.get('policy')=='prioritize':keys.append('guest-title:'+key)
        e.update(convention_guest=bool(guest),guest_policy=policy,guest_family_policy=default,
                 listing_key=key,session_keys=keys,session_score=int(bool(guest) and policy!='none'),
                 session_preference_label=POLICIES[policy] if guest else 'No Guest Preference',
                 session_prioritized=bool(guest and (default=='prioritize' or direct.get('policy')=='prioritize' or listing.get('policy')=='prioritize')))
        result.append(e)
    return result
