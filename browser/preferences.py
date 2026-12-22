"""Soft preferences score eligible activities; Avoid is an independent hard rule."""
LEVELS={'strongly_prefer':2,'prefer':1,'neutral':0,'prefer_less':-1,'avoid':0}
LABELS={'strongly_prefer':'Strongly Prefer','prefer':'Prefer','neutral':'Neutral','prefer_less':'Prefer Less','avoid':'Avoid'}

def defaults(): return dict(types={},activities={},type_labels={},ages={})

def validate(settings):
    if not isinstance(settings,dict) or set(settings) not in ({'types','activities','type_labels'}, {'types','activities','type_labels','ages'}):
        raise ValueError('Invalid preference settings.')
    for scope in settings:
        if not isinstance(settings[scope],dict): raise ValueError('Invalid preference map.')
        for key,value in settings[scope].items():
            if not isinstance(key,str) or (not key and scope!='ages'): raise ValueError('Invalid preference target.')
            if scope=='type_labels':
                if not isinstance(value,str) or not value.strip() or len(value)>160: raise ValueError('Type labels must contain 1–160 characters.')
            elif not isinstance(value,str) or value not in LEVELS: raise ValueError('Choose one of the five preference levels.')
    return settings

def annotate(events,settings):
    validate(settings)
    result=[]
    for e in events:
        age=e.get('age_range') or ''
        type_level=settings['types'].get(e.get('type','Uncategorized'),'neutral')
        age_level=settings.get('ages',{}).get(age,'neutral')
        activity_level=settings['activities'].get(e['group_id'])
        inherited_score=LEVELS[type_level]+LEVELS[age_level]
        # The slider shows a category; the solver retains the full combined score.
        inherited_level={-1:'prefer_less',0:'neutral',1:'prefer',2:'strongly_prefer'}[max(-1,min(2,inherited_score))]
        if 'avoid' in (type_level,age_level): inherited_level='avoid'
        level=activity_level or inherited_level
        score=LEVELS[activity_level] if activity_level else inherited_score
        avoided_by=[name for name,value in [('event type',type_level),('age range',age_level),('activity',activity_level)] if value=='avoid']
        reason=('Activity preference: '+LABELS[activity_level]+'.') if activity_level else ('Event type preference: '+LABELS[type_level]+'. Age range preference: '+LABELS[age_level]+'.')
        if avoided_by:
            level='avoid';score=0
            reason='Avoid is set for '+' and '.join(avoided_by)+'.'
        result.append(dict(e,age_range=age,excluded=bool(avoided_by),preference_score=score,
            inherited_preference_level=inherited_level,preference_level=level,
            preference_label=LABELS[level],preference_reason=reason))
    return result
