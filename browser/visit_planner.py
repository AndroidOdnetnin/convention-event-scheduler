"""Expand opening windows into visit choices; fill genuine internal gaps afterward."""
from datetime import datetime
from day_rules import owner,prepare,ZONE,start_limit,validate,boundary
from scheduler import generate
from transitions import padding
from families import repeat_key, requirement_keys

def stamp(text): return datetime.fromisoformat(text).timestamp()
def iso(seconds): return datetime.fromtimestamp(seconds,ZONE).isoformat()

def validate_visit(config):
    if not isinstance(config,dict): raise ValueError('Invalid visit settings.')
    if config.get('mode')=='deadline':
        from deadline_planner import validate_deadline
        return validate_deadline(config)
    config=dict(config)
    config.setdefault('arrival_minutes',30);config.setdefault('gap_minutes',None)
    if set(config)!={'mode','timing','duration','minimum','maximum','required_days','arrival_minutes','gap_minutes'}:
        raise ValueError('Invalid visit settings.')
    if config['mode'] not in ('fixed','flexible') or config['timing'] not in ('best','early','early_priority','fill'):
        raise ValueError('Choose a valid participation and timing option.')
    for key in ('duration','maximum'):
        if config[key] is not None and (type(config[key]) is not int or not 1<=config[key]<=480): raise ValueError('Visit lengths must be 1–480 whole minutes.')
    if config['minimum'] is not None and (type(config['minimum']) is not int or not 1<=config['minimum']<=480): raise ValueError('Minimum length must be blank or 1-480 whole minutes.')
    if config['minimum'] is not None and config['maximum'] is not None and config['minimum']>config['maximum']: raise ValueError('Minimum visit length cannot exceed maximum.')
    if type(config['arrival_minutes']) is not int or not 0<=config['arrival_minutes']<=480: raise ValueError('Arrive Within must be 0-480 whole minutes.')
    if config['gap_minutes'] is not None and (type(config['gap_minutes']) is not int or not 0<=config['gap_minutes']<=180): raise ValueError('Session Buffer must be 0-180 whole minutes.')
    days=config['required_days']
    if not isinstance(days,list) or len(days)>366 or len(set(days))!=len(days): raise ValueError('Invalid required days.')
    for day in days:
        if not isinstance(day,str) or datetime.fromisoformat(day).date().isoformat()!=day: raise ValueError('Invalid required day.')
    return dict(config)

def plan(events,priorities,gap_minutes,avoid_repeats,time_rules,configs,locks,calendar_events=None,**search_options):
    time_rules=validate(time_rules)
    configs={g:validate_visit(c) for g,c in configs.items() if c.get('mode')=='flexible'}
    if not configs:
        result=generate(events,priorities,gap_minutes,avoid_repeats,time_rules=time_rules,calendar_events=calendar_events,**search_options)
        result.update(visits=[],priority_names={},unmet_early=[])
        return result
    required=set(priorities); names={}; expanded=[]; sources={e['id']:e for e in events}; extra_warnings=[]
    for group,c in configs.items():
        if c['required_days']:
            required.discard(group)
            title=next((e['title'] for e in events if e['group_id']==group),group)
            for day in c['required_days']:
                key=f'visit-day:{group}:{day}';required.add(key);names[key]=title+' on '+day
    def visit(e,start,end,key,extra=False,registered=False):
        return dict(e,id=f"visit:{e['id']}:{int(start)}:{int(end)}",source_id=e['id'],original_group=e['group_id'],
            group_id=key,start=iso(start),end=iso(end),day=owner(dict(start=iso(start))),
            duration=(end-start)/60,visit=True,extra=extra,registered=registered,
            gap_minutes=configs[e['group_id']]['gap_minutes'],
            duration_loss=abs(end-start-configs[e['group_id']]['duration']*60) if configs[e['group_id']]['duration'] is not None else 0,
            free_duration=end-start if configs[e['group_id']]['duration'] is None else 0,
            early_eligible=configs[e['group_id']]['timing']=='early_priority' and start<=stamp(e['start'])+configs[e['group_id']]['arrival_minutes']*60,
            early_penalty=start-stamp(e['start']) if configs[e['group_id']]['timing'] in ('early','early_priority') else 0)
    for e in events:
        if search_options.get('check'):search_options['check']()
        c=configs.get(e['group_id'])
        if not c: expanded.append(e);continue
        day=owner(e);key=f"visit-day:{e['group_id']}:{day}" if c['required_days'] else e['group_id']
        if e['registered']:
            interval=locks.get(e['id'])
            if interval is None: raise ValueError('A registered flexible visit requires an explicit attendance interval.')
            locked=visit(e,stamp(interval['start']),stamp(interval['end']),key,registered=True)
            expanded.append(locked)
            if stamp(locked['start'])<stamp(e['start']) or stamp(locked['end'])>stamp(e['end']):
                extra_warnings.append(dict(code='VISIT_WINDOW_CHANGED',ids=[locked['id']],message=e['title']+' has a locked visit outside its latest opening window. The attendance interval was retained.'))
            continue
        if not e['present']: continue
        if c['required_days'] and day not in c['required_days']: continue
        if c['timing']=='fill' and key not in required and not (requirement_keys(e)&required): continue
        start,end=stamp(e['start']),stamp(e['end'])
        minimum=(c['minimum'] if c['minimum'] is not None else 1)*60
        ceiling=min(end-start,c['maximum']*60) if c['maximum'] is not None else end-start
        maximum=max(minimum,min(c['duration']*60,ceiling)) if c['duration'] is not None else ceiling
        if end-start<minimum: continue
        daily=time_rules['overrides'].get(day,time_rules['daily'])
        prototype=visit(e,start,start+min(maximum,end-start),key)
        starts={start+i*900 for i in range(int((end-start)//900)+1)}|{start,end-minimum,end-maximum}
        finish_points={end}
        for x in events:
            other=dict(x,visit=x['group_id'] in configs,gap_minutes=configs.get(x['group_id'],{}).get('gap_minutes'))
            starts.add(stamp(x['end'])+padding(other,prototype,gap_minutes))
            finish_points.add(stamp(x['start'])-padding(prototype,other,gap_minutes))
        if daily['start_mode']!='none': starts.add(boundary(day,daily['start']))
        if daily['finish_mode']!='none': finish_points.add(boundary(day,daily['finish']))
        if c['timing']=='early_priority': starts.add(start+c['arrival_minutes']*60)
        starts.update(t-maximum for t in finish_points)
        for t in sorted(t for t in starts if start<=t and t+minimum<=end):
            if search_options.get('check'):search_options['check']()
            if owner(dict(start=iso(t)))!=day: continue
            upper=min(maximum,end-t)
            lengths={minimum,upper}|{d for d in range(900,int(upper)+1,900) if d>=minimum}
            lengths.update(stop-t for stop in finish_points if minimum<=stop-t<=upper)
            for duration in sorted(lengths): expanded.append(visit(e,t,t+duration,key))
    result=generate(expanded,required,gap_minutes,avoid_repeats,time_rules=time_rules,calendar_events=events+(calendar_events or []),**search_options)
    chosen=[e for e in expanded if e['id'] in result['ids']]
    visits=[e for e in chosen if e.get('visit')]
    result['ids']=[e['id'] for e in chosen if not e.get('visit')]
    # Extras fill only gaps between existing planned items on the same day.
    # At most one visit to a given activity per original gap prevents slicing
    # a long gap into artificial repeat visits just to fill the clock.
    _,_,limits,_,_=prepare(events+(calendar_events or []),time_rules)
    items=chosen+result['meals']+search_options.get('waitlist_holds',[])
    for day in sorted({owner(e) for e in items}):
        ordered=sorted([e for e in items if owner(e)==day],key=lambda e:stamp(e['start']))
        for left,right in zip(ordered,ordered[1:]):
            cursor=stamp(left['end']);previous=left
            stop=stamp(right['start'])
            mode,cutoff=limits[day]
            if mode!='none': stop=min(stop,cutoff)
            start_mode,arrival=start_limit(day,time_rules)
            if start_mode!='none': cursor=max(cursor,arrival)
            eligible=[e for e in events if e['present'] and not e.get('excluded') and e.get('availability') != 'full' and owner(e)==day]
            def extra_rank(pair):
                scores=[e.get('preference_score',0) for e in eligible if e['group_id']==pair[0] and min(stop,stamp(e['end']))-max(cursor,stamp(e['start']))>=(pair[1]['minimum'] if pair[1]['minimum'] is not None else 1)*60]
                return (-max(scores,default=0),pair[0])
            for group,c in sorted(configs.items(),key=extra_rank):
                if c['timing']!='fill':continue
                options=sorted([e for e in events if e['group_id']==group and e['present'] and not e.get('excluded') and e.get('availability') != 'full' and owner(e)==day],key=lambda e:(-e.get('preference_score',0),e['start'],e['id']))
                for e in options:
                    key=repeat_key(e,avoid_repeats)
                    if e.get('family_id') and key and any(repeat_key(x,avoid_repeats)==key for x in items+visits):continue
                    prototype=visit(e,stamp(e['start']),stamp(e['end']),group,extra=True)
                    begin=max(cursor,stamp(previous['end'])+padding(previous,prototype,gap_minutes),stamp(e['start']))
                    end=min(stop,stamp(right['start'])-padding(prototype,right,gap_minutes),stamp(e['end']),begin+c['maximum']*60 if c['maximum'] is not None else stamp(e['end']))
                    if end-begin<(c['minimum'] if c['minimum'] is not None else 1)*60:continue
                    # Check all planned items, including overlapping registrations
                    # and intervals owned by a neighboring convention day.
                    if any(not(end+padding(prototype,x,gap_minutes)<=stamp(x['start']) or stamp(x['end'])+padding(x,prototype,gap_minutes)<=begin) for x in items+visits):continue
                    v=visit(e,begin,end,group,extra=True);visits.append(v);cursor=end;previous=v;break
    unmet_early=[]
    for group,c in configs.items():
        if c['timing']!='early_priority': continue
        keys=[f'visit-day:{group}:{day}' for day in c['required_days']] or [group]
        for key in keys:
            if any(v['group_id']==key and v.get('early_eligible') for v in chosen): continue
            offered=[e for e in events if e['group_id']==group and e['present'] and (not c['required_days'] or key.endswith(':'+owner(e)))]
            title=names.get(key,offered[0]['title'] if offered else group)
            early_options=[e for e in expanded if e['group_id']==key and e.get('early_eligible')]
            if not offered: reason='No opening is present in the latest import.'
            elif all(e.get('excluded') or e.get('availability')=='full' for e in offered): reason='Avoid or imported seat availability excludes the offered sessions.'
            elif not early_options: reason='No full visit fits inside the opening with a start in the requested arrival window.'
            else: reason='Check hard attendance limits, registered commitments, meals, other priorities and transition buffers. The bounded search may miss a feasible combination.'
            unmet_early.append(dict(group_id=key,message=title+': arrival within '+str(c['arrival_minutes'])+' minutes of opening was not placed. '+reason+' A later visit, if shown, does not meet this arrival preference.'))
    result['search_diagnostics']['limitations'].append('Flexible visit starts and lengths are sampled; gap-filling extras are added afterward.')
    result.update(visits=visits,priority_names=names,unmet_early=unmet_early,exhaustive=False)
    result['warnings'].extend(extra_warnings)
    result['incomplete']=result['incomplete'] or bool(extra_warnings) or bool(unmet_early)
    return result
