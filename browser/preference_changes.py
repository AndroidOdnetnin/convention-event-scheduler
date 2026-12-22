"""Current personal overrides and field-specific reset previews; no stored history."""
import copy
from preferences import annotate, LABELS
from session_rules import annotate as guest_annotate, POLICIES, title_key

FAMILY_DEFAULTS=dict(priority=False,preferred_variant=None,required_variants=[],guest_policy='none',repeat_rule='default')
FAMILY_LABELS=dict(priority='Priority',preferred_variant='Preferred Variant',required_variants='Required Variants',guest_policy='Guest Session Preference',repeat_rule='Repeat Policy')
REPEATS={'default':'Use Convention Repeat Setting','family':'One Session Per Family','variant':'One Session Per Variant'}

def display(field,value):
    if field=='guest_policy' or field=='policy':return POLICIES[value] if value else 'Inherited'
    if field=='repeat_rule':return REPEATS[value]
    if type(value) is bool:return 'Yes' if value else 'No'
    if isinstance(value,list):return ', '.join(value) or 'None'
    return str(value) if value is not None else 'None'

def build_rows(state):
    rows=[];events=state['events'];prefs=state['preferences'];families=state['families']
    groups={g['id']:g for g in state['groups']};by_id={e['id']:e for e in events}
    def event_name(e):
        return e['title']+' · '+e['start']+' · Session '+e['id']+(' · Missing From Latest Import' if not e['present'] else '')
    def add(key,category,target,name,setting,value,current,reset_to,action,payload,editor,event_id=None):
        rows.append(dict(key=key,category=category,target=target,name=name,setting=setting,value=value,current=current,reset_to=reset_to,action=action,payload=payload,editor=editor,event_id=event_id))
    def inherited(es,settings):
        values=[]
        for e in annotate(es,settings):
            source='Event Type '+e.get('type','Uncategorized')+': '+LABELS[settings['types'].get(e.get('type','Uncategorized'),'neutral')]
            source+='; Age Range '+(e.get('age_range') or 'Not Supplied')+': '+LABELS[settings.get('ages',{}).get(e.get('age_range') or '','neutral')]
            text=e['preference_label']+' — '+source
            if e.get('family_avoided') or e.get('session_avoided'):text+='; another family/session Avoid still applies'
            if text not in values:values.append(text)
        return ' | '.join(values) or 'No imported sessions; inheritance applies when sessions are available'
    for scope,category in [('activities','Activities'),('types','Event Types'),('ages','Age Ranges')]:
        for target,value in prefs[scope].items():
            es=[e for e in events if (e['group_id'] if scope=='activities' else e.get('type') if scope=='types' else e.get('age_range') or '')==target]
            name=groups.get(target,{}).get('name','Missing Activity '+target) if scope=='activities' else target or 'Not Supplied'
            reset=copy.deepcopy(prefs);reset[scope].pop(target)
            preview=inherited(es,reset) if scope=='activities' else 'Neutral — default '+('event type' if scope=='types' else 'age range')+' preference; other preferences remain active'
            add('preference:'+scope+':'+target,category,target,name,'Activity Preference' if scope=='activities' else 'Preference',value,LABELS[value],preview,'preference',dict(scope=scope,target=target,level=None),'slider',es[0]['id'] if es else None)
    for gid,g in groups.items():
        if g['priority']:
            es=[e for e in events if e['group_id']==gid]
            add('priority:'+gid,'Activities',gid,g['name'],'Priority',True,'Prioritized','Not Prioritized — activity default; family and guest priorities remain active','priority',dict(group_id=gid,priority=False),'event',es[0]['id'] if es else None)
    for fid,f in families.items():
        for field,default in FAMILY_DEFAULTS.items():
            value=f.get(field,default)
            if value==default:continue
            config=copy.deepcopy(f);config[field]=copy.deepcopy(default)
            preview=display(field,default)+' — family default'
            if field=='repeat_rule':preview+=' ('+('Avoid Repeats' if (state.get('schedule') or {}).get('avoid_repeats',True) else 'Allow Repeats')+')'
            add('family:'+fid+':'+field,'Families',fid,f['name'],FAMILY_LABELS[field],value,display(field,value),preview,'family',dict(id=fid,config=config),'family')
    for scope in ('families','sessions'):
        for target in state['quick_avoid'].get(scope,[]):
            e=by_id.get(target);f=families.get(target)
            if scope=='families' and not f:continue
            name=f['name'] if scope=='families' else event_name(e) if e else 'Missing Session '+target
            es=[x for x in events if x.get('family_id')==target] if scope=='families' else [e] if e else []
            reasons=[]
            for x in es:
                remaining=[]
                if prefs['types'].get(x['type'])=='avoid':remaining.append('event type')
                if prefs['ages'].get(x.get('age_range') or '')=='avoid':remaining.append('age range')
                if prefs['activities'].get(x['group_id'])=='avoid':remaining.append('activity')
                if scope=='sessions' and x.get('family_avoided'):remaining.append('family')
                if scope=='families' and x.get('session_avoided'):remaining.append('session')
                if remaining:reasons.append(', '.join(remaining))
            preview='No '+('Family' if scope=='families' else 'Session')+' Avoid — default'
            if reasons:preview+='; still avoided by '+ '; '.join(sorted(set(reasons)))
            else:preview+='; other scheduling rules still apply'
            add('avoid:'+scope+':'+target,'Families' if scope=='families' else 'Sessions',target,name,'Avoid',True,'Avoid',preview,'quick-avoid',dict(scope=scope,target=target,avoid=False),'family' if scope=='families' else 'event',target if e else None)
    rules=state['session_rules']
    for scope in ('session','title'):
        for target,rule in rules.get(scope,{}).items():
            es=[e for e in events if (e['id'] if scope=='session' else title_key(e['title']))==target]
            if not es:continue
            name=event_name(es[0]) if scope=='session' else es[0]['title']+' · All Sessions With This Listing Title'
            for field in ('guest','policy'):
                value=rule.get(field)
                if value is None:continue
                reset=copy.deepcopy(rules);reset[scope][target][field]=None
                outcomes=[]
                for e in guest_annotate(es,reset,families):
                    text=display(field,e['convention_guest'] if field=='guest' else e['guest_policy'])
                    listing=reset.get('title',{}).get(title_key(e['title']),{})
                    source=('Listing Settings' if scope=='session' and listing.get(field) is not None else (e.get('family_name') or 'Family')+' Default' if field=='policy' else 'Default: Not A Convention Guest')
                    text+=' — '+source
                    if field=='policy' and not e['convention_guest']:text+=' (inactive: not marked Convention Guest)'
                    if text not in outcomes:outcomes.append(text)
                payload=dict(id=es[0]['id'],scope=scope,**reset[scope][target])
                add(scope+':'+target+':'+field,'Sessions',target,name,'Convention Guest' if field=='guest' else 'Guest Session Preference',value,display(field,value),' | '.join(outcomes),'session-rule',payload,'event',es[0]['id'])
    return sorted(rows,key=lambda r:(r['category'],r['name'].casefold(),r['setting'],r['key']))
