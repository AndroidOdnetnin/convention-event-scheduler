"""Remember preference choices beneath Avoid; family exclusion stays independent."""
def defaults():
    return dict(sessions=[],families=[],previous=dict(activities={},types={},ages={}))


def remember(settings,scope,target,old,new):
    previous=settings['previous'][scope]
    if new=='avoid':
        if old!='avoid':previous[target]=old
    else:previous.pop(target,None)


def annotate(events,settings,families):
    result=[]
    for source in events:
        e=dict(source);fid=e.get('family_id')
        avoided=fid in settings['families'] and fid in families
        e['family_avoided']=avoided
        if avoided:
            e.update(excluded=True,preference_score=0,preference_level='avoid',preference_label='Avoid')
            e['preference_reason']=e.get('preference_reason','')+' Avoided through '+families[fid]['name']+'.'
        e['session_avoided']=e['id'] in settings.get('sessions',[])
        if e['session_avoided']:
            e.update(excluded=True,preference_score=0,preference_level='avoid',preference_label='Avoid')
            e['preference_reason']=e.get('preference_reason','')+' Avoid is set for this session only.'
        result.append(e)
    return result
