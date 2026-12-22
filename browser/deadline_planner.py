"""Deadline markers have no attendance; optional tasks use bounded candidate intervals."""
from day_rules import boundary, clock_minutes, owner, prepare
from transitions import padding
from visit_planner import plan as visit_plan, stamp, iso


def validate_deadline(config):
    config=dict(config)
    if set(config)!={'mode','behavior','reminder_time','deadline_time','earliest_time','task_minutes'}:
        raise ValueError('Invalid deadline settings.')
    if config['mode']!='deadline' or config['behavior'] not in ('reminder','task'):
        raise ValueError('Choose a valid deadline behavior.')
    for key in ('reminder_time','deadline_time','earliest_time'):
        if config[key] is not None: clock_minutes(config[key])
    if type(config['task_minutes']) is not int or not 1<=config['task_minutes']<=480:
        raise ValueError('Task Duration must be 1-480 whole minutes.')
    return config


def deadline_times(event,config):
    day=owner(event)
    def value(key,fallback):
        return boundary(day,config[key]) if config[key] is not None else stamp(event[fallback])
    reminder=value('reminder_time','start');deadline=value('deadline_time','end');earliest=value('earliest_time','start')
    if reminder>deadline: raise ValueError('Reminder Time must be at or before Deadline Time.')
    if config['behavior']=='task' and earliest+config['task_minutes']*60>deadline:
        raise ValueError('The entire task must fit between Earliest Start and Deadline Time.')
    return dict(reminder=iso(reminder),deadline=iso(deadline),earliest=iso(earliest))


def plan(events,priorities,gap_minutes,avoid_repeats,time_rules,configs,locks,**search_options):
    deadlines={g:validate_deadline(c) for g,c in configs.items() if c.get('mode')=='deadline'}
    if not deadlines:
        result=visit_plan(events,priorities,gap_minutes,avoid_repeats,time_rules,configs,locks,**search_options)
        result.update(reminders=[],tasks=[])
        return result
    required=set(priorities)-{g for g,c in deadlines.items() if c['behavior']=='reminder'}
    expanded=[];reminders=[];tasks=[];warnings=[]
    rules,_,_,meals,_=prepare(events,time_rules)
    boundaries=events+meals
    for e in events:
        if search_options.get('check'):search_options['check']()
        c=deadlines.get(e['group_id'])
        if not c or e['registered']:
            expanded.append(dict(e,session_limit_exempt=True) if c else e)
            if c and e['registered']:
                warnings.append(dict(code='DEADLINE_REGISTRATION',ids=[e['id']],message=e['title']+' retains its registered attendance interval despite the activity deadline setting.'))
            continue
        if not e['present']: continue
        try: times=deadline_times(e,c)
        except ValueError as exc:
            warnings.append(dict(code='DEADLINE_WINDOW',ids=[e['id']],message=e['title']+': '+str(exc)+' Review the deadline settings against the latest source window.'))
            continue
        if not e.get('excluded'):
            reminders.append(dict(e,id='reminder:'+e['id'],source_id=e['id'],reminder=True,deadline=times['deadline'],
                start=times['reminder'],end=times['reminder'],duration=0,day=owner(dict(start=times['reminder']))))
        if c['behavior']!='task': continue
        begin,end=stamp(times['earliest']),stamp(times['deadline']);duration=c['task_minutes']*60
        daily=rules['overrides'].get(owner(e),rules['daily'])
        starts={begin+i*900 for i in range(int((end-begin-duration)//900)+1)}|{end-duration}
        # Preserve exact adjacent-session/meal boundaries, not only the 15-minute grid.
        for x in boundaries:
            other=dict(x,visit=configs.get(x.get('group_id'),{}).get('mode')=='flexible',gap_minutes=configs.get(x.get('group_id'),{}).get('gap_minutes'))
            starts.add(stamp(x['end'])+padding(other,e,gap_minutes))
            starts.add(stamp(x['start'])-padding(e,other,gap_minutes)-duration)
        if daily['start_mode']!='none': starts.add(boundary(owner(e),daily['start']))
        if daily['finish_mode']!='none': starts.add(boundary(owner(e),daily['finish'])-duration)
        for t in sorted(t for t in starts if begin<=t and t+duration<=end):
            task=dict(e,id=f"task:{e['id']}:{int(t)}",source_id=e['id'],deadline_task=True,preference_score=0,deadline=times['deadline'],
                start=iso(t),end=iso(t+duration),duration=c['task_minutes'],day=owner(dict(start=iso(t))))
            tasks.append(task);expanded.append(task)
    result=visit_plan(expanded,required,gap_minutes,avoid_repeats,time_rules,configs,locks,calendar_events=events,**search_options)
    selected=set(result['ids']);result['tasks']=[e for e in tasks if e['id'] in selected]
    task_ids={e['id'] for e in result['tasks']};result['ids']=[id for id in result['ids'] if id not in task_ids]
    result['reminders']=reminders
    for group in result['unmet']:
        scoped=[e for e in events if group in e.get('session_keys',[]) and e['present']]
        if scoped and all(deadlines.get(e['group_id'],{}).get('behavior')=='reminder' for e in scoped):
            result['reasons'][group]='All matching sessions use Reminder Only, which reserves no attendance. Choose Reserve Time in Participation And Visits, or clear this attendance priority.'
        if group in deadlines:
            result['reasons'][group]='The deadline task was not placed. Check its allowed window, duration, hard attendance limits, meals, registrations, transition buffers, Avoid and imported availability. Other priorities may compete for this time; bounded search may miss a feasible placement.'
    result['warnings'].extend(warnings)
    result['incomplete']=result['incomplete'] or bool(warnings)
    if tasks:
        result['exhaustive']=False
        result['search_diagnostics']['limitations'].append('Deadline task starts are sampled.')
    return result
