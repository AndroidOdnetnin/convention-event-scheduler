"""Bounded search with protected registrations and flexible meals."""
from datetime import datetime
import random
from search_policy import retain
from typing import NamedTuple
from session_rules import game_identity
from day_rules import prepare,owner,start_limit
from transitions import padding
from session_limits import validate as validate_session_limits, effective, fixed
from families import requirement_keys, repeat_key

def waitlist_conflict_message(hold, alternatives):
    titles = ', '.join(event['title'] for event in alternatives)
    return (hold['title'] + ' is waitlisted, not confirmed. Conflicts with ' + titles
            + '. Review your waitlist before choosing an alternative; registrations remain locked.')


def soft_time_warnings(event, start_mode, arrival, finish_mode, cutoff):
    result = []
    if finish_mode == 'soft' and datetime.fromisoformat(event['end']).timestamp() > cutoff:
        result.append(dict(code='SOFT_FINISH', ids=[event['id']], message=event['title']+' ends after your preferred finish on '+owner(event)+'.'))
    if start_mode == 'soft' and datetime.fromisoformat(event['start']).timestamp() < arrival:
        result.append(dict(code='SOFT_START', ids=[event['id']], message=event['title']+' starts before your preferred start on '+owner(event)+'.'))
    return result


class State(NamedTuple):
    last: float
    activity_end: float
    activity_id: str | None
    early_met: frozenset
    used: frozenset
    ids: tuple
    met: int
    meals: frozenset
    lateness: tuple
    early: float
    utility: int
    duration_loss: float
    tasks: int
    variants: int
    sessions: int
    free_duration: float = 0
    daily_counts: tuple = ()
    excess_count: int = 0
    excess_length: float = 0

def generate(events, priorities, gap_minutes=15, avoid_repeats=True, max_states=512, time_rules=None, calendar_events=None,check=None,exploration_seed=None,session_limits=None,waitlist_holds=None,favor_guest_sessions=True):
    if type(gap_minutes) is not int or not 0<=gap_minutes<=180:
        raise ValueError('Between Sessions must be a whole number from 0 to 180.')
    if type(avoid_repeats) is not bool: raise ValueError('Avoid Repeats must be true or false.')
    if check:check()
    rng=random.Random(exploration_seed) if exploration_seed is not None else None
    pruned=0
    holds=waitlist_holds or []
    rules,days,limits,meal_options,requirements=prepare(events+(calendar_events or [])+holds,time_rules)
    priorities=frozenset(priorities); gap=gap_minutes*60
    all_items=events+meal_options
    by_id={e['id']:e for e in all_items+holds}
    timing={e['id']:(datetime.fromisoformat(e['start']).timestamp(),datetime.fromisoformat(e['end']).timestamp()) for e in all_items+holds}
    day_index={d:i for i,d in enumerate(days)}
    starts={day:start_limit(day,rules) for day in days}
    session_limits=validate_session_limits(session_limits)
    session_daily={day:effective(session_limits,day) for day in days}
    def long_seconds(e):
        rule=session_daily[owner(e)]['length']
        return max(0,timing[e['id']][1]-timing[e['id']][0]-rule['value']*60) if fixed(e) and rule['mode']!='none' else 0
    def too_long(e):return session_daily[owner(e)]['length']['mode']=='hard' and long_seconds(e)>0
    soft_counts=[(i,session_daily[d]['count']['value']) for d,i in day_index.items() if session_daily[d]['count']['mode']=='soft']
    def count_excess(counts):
        return sum(max(0,counts[i]-limit) for i,limit in soft_counts)
    def compatible(a,b):
        sa,ea=timing[a['id']]; sb,eb=timing[b['id']]
        wait=padding(a,b,gap_minutes)
        return ea+wait<=sb or eb+wait<=sa
    def past_hard(e):
        mode,cutoff=limits[owner(e)]
        return mode=='hard' and timing[e['id']][1]>cutoff
    def before_hard(e):
        mode,start=starts[owner(e)]
        return mode=='hard' and timing[e['id']][0]<start
    def held_out(e):
        return any(not compatible(e,h) and (h.get('waitlist_mode','strict')=='strict' or not requirement_keys(e)&priorities) for h in holds)
    locks=[e for e in events if e['registered']]
    lock_counts=tuple(sum(fixed(e) and owner(e)==d for e in locks) for d in days)
    locked_groups=frozenset(k for e in locks for k in requirement_keys(e)|({repeat_key(e,avoid_repeats)} if repeat_key(e,avoid_repeats) else set())); warnings=[]
    for i,e in enumerate(locks):
        if e.get('waitlist_excluded'):warnings.append(dict(code='WAITLIST_FILTER_REGISTRATION',ids=[e['id']],message=e['title']+' has a waitlist, but its confirmed registration stays locked despite Exclude Sessions With Waitlists.'))
        if e.get('excluded'): warnings.append(dict(code='AVOID_REGISTRATION',ids=[e['id']],message=e['title']+' is marked Avoid but its registration remains locked. '+e.get('preference_reason','')))
        if not e['present']: warnings.append(dict(code='SOURCE_MISSING',ids=[e['id']],message=e['title']+' is missing from the latest export; its registration remains locked.'))
        if before_hard(e): warnings.append(dict(code='ATTENDANCE_CONFLICT',ids=[e['id']],message=e['title']+' starts before the hard attendance start. Its registration remains locked.'))
        if past_hard(e): warnings.append(dict(code='ATTENDANCE_CONFLICT',ids=[e['id']],message=e['title']+' ends after the hard attendance cutoff. Its registration remains locked.'))
        for other in locks[i+1:]:
            if e.get('family_id') and repeat_key(e,avoid_repeats) and repeat_key(e,avoid_repeats)==repeat_key(other,avoid_repeats):
                warnings.append(dict(code='FAMILY_REGISTRATIONS',ids=[e['id'],other['id']],message=e['family_name']+' exceeds its family repeat rule through recorded registrations. Both registrations remain locked.'))
            if not compatible(e,other): warnings.append(dict(code='LOCK_CONFLICT',ids=[e['id'],other['id']],message=e['title']+' and '+other['title']+' overlap or leave less than the requested gap. Both registrations remain.'))
    for e in locks:
        if long_seconds(e):warnings.append(dict(code='SESSION_LIMIT_REGISTRATION',ids=[e['id']],message=e['title']+' exceeds the maximum session length on '+owner(e)+'. Its registration remains locked.'))
    for day,i in day_index.items():
        rule=session_daily[day]['count']
        if rule['mode']!='none' and lock_counts[i]>rule['value']:
            warnings.append(dict(code='SESSION_LIMIT_REGISTRATION',ids=[e['id'] for e in locks if fixed(e) and owner(e)==day],message=f"Recorded registrations exceed the maximum of {rule['value']} fixed sessions on {day}. All registrations remain locked."))
    candidates=[e for e in all_items if e['present'] and not e['registered'] and not e.get('waitlist_active') and not e.get('waitlist_excluded') and not held_out(e) and not e.get('excluded') and e.get('availability') != 'full' and not past_hard(e) and not before_hard(e) and not too_long(e)
                and (e.get('meal') or not repeat_key(e,avoid_repeats) or repeat_key(e,avoid_repeats) not in locked_groups)
                and all(compatible(e,lock) for lock in locks)]
    candidates.sort(key=lambda e:(*reversed(timing[e['id']]),e['id']))
    def rank(s): return (-len(s.meals),-s.met,-len(s.early_met),s.excess_count,s.excess_length,-(len(s.ids)-len(s.meals)-s.tasks),sum(s.lateness),s.duration_loss,-s.utility,-s.sessions if favor_guest_sessions else 0,-s.variants,s.early,-s.tasks,-s.free_duration,s.last,s.ids)
    def lineup(state):
        # Count repeated games separately, while treating a family's versions as the same game.
        return tuple(sorted(lineup_names[id] for id in state.ids if id in lineup_names))

    if not favor_guest_sessions:
        lineup_names = {e['id']:game_identity(e) for e in candidates
                        if not e.get('meal') and not e.get('deadline_task')}

    initial_lateness=[0]*(2*len(days))
    for e in locks:
        mode,cutoff=limits[owner(e)]
        if mode=='soft': initial_lateness[day_index[owner(e)]]=max(initial_lateness[day_index[owner(e)]],timing[e['id']][1]-cutoff)
        start_mode,arrival=starts[owner(e)]
        if start_mode=='soft': initial_lateness[len(days)+day_index[owner(e)]]=max(initial_lateness[len(days)+day_index[owner(e)]],arrival-timing[e['id']][0])
    states=[State(float('-inf'),float('-inf'),None,frozenset(e['group_id'] for e in locks if e.get('early_eligible')),locked_groups,(),len(priorities&locked_groups),frozenset(),tuple(initial_lateness),0,0,0,0,0,0,0,lock_counts,count_excess(lock_counts),sum(long_seconds(e) for e in locks if session_daily[owner(e)]["length"]["mode"]=="soft"))]
    exhaustive=not bool(requirements)
    capacity_limits=any(r['count']['mode']!='none' for r in session_daily.values())
    early_candidates=[(i,e) for i,e in enumerate(candidates) if e.get('early_eligible') or (e.get('deadline_task') and e['group_id'] in priorities) or (capacity_limits and requirement_keys(e)&priorities)]
    for event_index,event in enumerate(candidates):
        if check:check()
        start,end=timing[event['id']]; group=event['group_id']; meal=bool(event.get('meal'))
        mode,cutoff=limits[owner(event)]; index=day_index[owner(event)]; additions=[]
        start_mode,arrival=starts[owner(event)]
        is_fixed=fixed(event);count_rule=session_daily[owner(event)]['count']
        length_penalty=long_seconds(event) if session_daily[owner(event)]['length']['mode']=='soft' else 0
        for state_index,s in enumerate(states):
            if check and state_index%128==0:check()
            if s.last>start or (not meal and s.activity_id is not None and s.activity_end+padding(by_id[s.activity_id],event,gap_minutes)>start): continue
            if meal and group in s.meals: continue
            if not meal and repeat_key(event,avoid_repeats) in s.used: continue
            if not meal and (event.get('visit') or event.get('deadline_task')) and group in s.used: continue
            counts=list(s.daily_counts)
            if is_fixed:
                if count_rule['mode']=='hard' and counts[index]>=count_rule['value']:continue
                counts[index]+=1
            lateness=list(s.lateness)
            if mode=='soft': lateness[index]=max(lateness[index],end-cutoff)
            if start_mode=='soft': lateness[len(days)+index]=max(lateness[len(days)+index],arrival-start)
            additions.append(State(end,s.activity_end if meal else end,s.activity_id if meal else event['id'],s.early_met|{group} if event.get('early_eligible') else s.early_met,s.used if meal else s.used|requirement_keys(event)|({repeat_key(event,avoid_repeats)} if repeat_key(event,avoid_repeats) else set()),
                s.ids+(event['id'],),s.met+(len((requirement_keys(event)&priorities)-s.used) if not meal else 0),
                s.meals|{group} if meal else s.meals,tuple(lateness),s.early+event.get('early_penalty',0),s.utility+event.get('preference_score',0),s.duration_loss+event.get('duration_loss',0),s.tasks+int(bool(event.get('deadline_task'))),s.variants+(event.get('variant_score',0) if not event.get('deadline_task') else 0),s.sessions+(event.get('session_score',0) if not event.get('deadline_task') else 0),s.free_duration+event.get('free_duration',0),tuple(counts),count_excess(counts),s.excess_length+length_penalty))
        dedup={}
        for item_index,item in enumerate(states+additions):
            if check and item_index%128==0:check()
            key=(item.last,item.activity_end,by_id[item.activity_id].get("gap_minutes") if item.activity_id else None,item.early_met,item.used,item.meals,item.lateness,item.daily_counts if capacity_limits else ()); previous=dedup.get(key)
            if previous is None:
                dedup[key]=item
                continue
            candidate_rank, previous_rank = rank(item), rank(previous)
            if (not favor_guest_sessions and item.sessions != previous.sessions
                    and candidate_rank[:9] == previous_rank[:9] and lineup(item) == lineup(previous)):
                prefer_item = item.sessions > previous.sessions
            else:
                prefer_item = candidate_rank < previous_rank
            if prefer_item:
                dedup[key]=item
        states=sorted(dedup.values(),key=rank)
        if len(states)>max_states:
            pruned+=len(states)-max_states
            exhaustive=False; buckets={}
            # Preserve readiness for future high-priority windows. Ranking only
            # completed activities can discard every state free at their start.
            pending=[e for i,e in early_candidates if i>event_index]
            pending_groups={e['group_id'] for e in pending}
            readiness={}
            for item_index,item in enumerate(states):
                if check and item_index%128==0:check()
                signature=(item.last,item.activity_end,by_id[item.activity_id].get('gap_minutes') if item.activity_id else None,item.used&pending_groups,item.daily_counts if capacity_limits else ())
                if signature not in readiness:
                    readiness[signature]=frozenset(e['group_id'] for e in pending if e['group_id'] not in item.used and (not fixed(e) or session_daily[owner(e)]['count']['mode']=='none' or item.daily_counts[day_index[owner(e)]]<session_daily[owner(e)]['count']['value']) and item.last<=timing[e['id']][0] and (item.activity_id is None or item.activity_end+padding(by_id[item.activity_id],e,gap_minutes)<=timing[e['id']][0]))
                buckets.setdefault((item.used&priorities,item.meals,item.early_met,readiness[signature]),[]).append(item)
            retained=retain(list(buckets.values()),max_states,rng)
            states=sorted(retained,key=rank)
    best=states[0]
    if not favor_guest_sessions:
        # First select the games without a convention-wide bonus. Resolve which occurrences
        # to attend within that exact lineup, keeping all higher-ranked goals intact.
        chosen_lineup, goals = lineup(best), rank(best)[:9]
        for option in states:
            if check:check()
            if rank(option)[:9] != goals:break
            if option.sessions > best.sessions and lineup(option) == chosen_lineup:
                best=option
    selected=sorted([e for e in events if e['registered'] or e['id'] in best.ids],key=lambda e:(timing[e['id']][0],e['id']))
    meals=[e for e in meal_options if e['id'] in best.ids]
    for e in selected+meals:
        mode,cutoff=limits[owner(e)]
        start_mode,arrival=starts[owner(e)]
        warnings.extend(soft_time_warnings(e, start_mode, arrival, mode, cutoff))
    for day,i in day_index.items():
        rule=session_daily[day]['count']
        if rule['mode']=='soft' and best.daily_counts[i]>max(rule['value'],lock_counts[i]):
            warnings.append(dict(code='SOFT_SESSION_COUNT',ids=[e['id'] for e in selected if fixed(e) and owner(e)==day],message=f"{day}: {best.daily_counts[i]} fixed sessions exceed your soft preference of {rule['value']}. Explicit priorities can exceed soft preferences; registered sessions stay locked."))
    for e in selected:
        if not e['registered'] and session_daily[owner(e)]['length']['mode']=='soft' and long_seconds(e):
            warnings.append(dict(code='SOFT_SESSION_LENGTH',ids=[e['id']],message=e['title']+' exceeds your soft maximum session length on '+owner(e)+'. Explicit priorities can exceed soft preferences.'))
    conflicts=[]
    for h in holds:
        other=[e for e in selected+meals+holds if e['id']!=h['id'] and not compatible(e,h)]
        if other:
            conflicts.append(dict(id=h['id'],alternatives=[e['id'] for e in other]))
            warnings.append(dict(code='WAITLIST_CONFLICT',ids=[h['id']]+[e['id'] for e in other],message=waitlist_conflict_message(h, other)))
        if before_hard(h) or past_hard(h):warnings.append(dict(code='WAITLIST_ATTENDANCE',ids=[h['id']],message=h['title']+' has a waitlist reservation outside hard attendance limits. Review or clear the reservation; it is not confirmed attendance.'))
        if not h['present']:warnings.append(dict(code='WAITLIST_MISSING',ids=[h['id']],message=h['title']+' is missing from the latest import. Its waitlist reservation retains the last known time; verify or clear it.'))
    unmet=sorted(priorities-best.used); reasons={}
    for group in unmet:
        offered=[e for e in events if group in requirement_keys(e) and e['present']]
        if not offered: reasons[group]='No occurrences of this activity are present in the current export.'
        elif all(e.get('tournament_excluded') for e in offered): reasons[group]='Avoid Tournaments excludes every offered tournament session. Changing this setting does not establish qualification for later rounds; tournament advancement is not supported yet.'
        elif all(e.get('waitlist_excluded') for e in offered): reasons[group]='Exclude Sessions With Waitlists excludes every offered fixed session because its imported waitlist count is above zero. Priorities do not override this rule.'
        elif all(e.get('excluded') for e in offered): reasons[group]='Avoid excludes every offered occurrence. Clear the activity, event-type, or age-range Avoid rule to make this priority eligible.'
        elif all(e.get('availability') == 'full' for e in offered): reasons[group]='Every offered occurrence is full (at capacity), from imported counts or a manual override. Clear an override or import refreshed availability.'
        elif all(e.get('waitlist_active') for e in offered): reasons[group]='You are waitlisted, not confirmed. Reserved time does not fulfill an attendance priority.'
        elif all(held_out(e) for e in offered): reasons[group]='Your waitlist reservations protect this time, including transition buffers. Review My Waitlist or allow explicit priority alternatives.'
        elif all(too_long(e) for e in offered): reasons[group]='Every offered fixed session exceeds its hard maximum session length. Priorities cannot override Hard Limit.'
        elif all(before_hard(e) for e in offered): reasons[group]='Every offered occurrence starts before its hard attendance start. Change the start rule or choose another activity.'
        elif all(past_hard(e) for e in offered): reasons[group]='Every offered occurrence ends after its hard attendance cutoff. Change the cutoff or choose another activity.'
        elif not any(e in candidates for e in offered): reasons[group]='Offered occurrences are blocked by full sessions in the imported snapshot, Avoid, a hard start or cutoff, a registered event, or its transition gap.'
        elif any(fixed(e) and session_daily[owner(e)]['count']['mode']=='hard' and best.daily_counts[day_index[owner(e)]]>=session_daily[owner(e)]['count']['value'] for e in offered): reasons[group]='A hard maximum sessions per day limit is reached on an offered day. Other commitments may also block placement; priorities cannot override Hard Limit and bounded search may miss a feasible alternative.'
        elif exhaustive: reasons[group]='This priority cannot coexist with all other priorities under the current overlap, gap, and repeat rules.'
        else: reasons[group]='The bounded search did not place this priority alongside meals and other requirements. Another combination may fit; this is not proof of impossibility.'
    unmet_meals=[dict(id=k,message=v+' was not placed. Check its window, duration, hard start or cutoff, and registered commitments. The bounded search may miss a feasible placement.') for k,v in requirements.items() if k not in best.meals]
    limitations=[]
    if requirements:limitations.append('Meal starts are sampled at 15-minute intervals and event boundaries.')
    if pruned:limitations.append('Search width limit discarded candidate schedules.')
    return dict(favor_guest_sessions=favor_guest_sessions,waitlist_conflicts=conflicts,quality_key=list(rank(best)[:-2]),search_diagnostics=dict(width=max_states,seed=exploration_seed,discarded=pruned,candidates=len(candidates),limitations=limitations),ids=[e['id'] for e in selected],unmet=unmet,reasons=reasons,warnings=warnings,
        exhaustive=exhaustive,activity_count=sum(not e.get('deadline_task') for e in selected),priority_count=len(priorities)-len(unmet),priority_total=len(priorities),
        gap_minutes=gap_minutes,avoid_repeats=avoid_repeats,time_rules=rules,session_limits=session_limits,session_counts={d:best.daily_counts[i] for d,i in day_index.items()},meals=meals,unmet_meals=unmet_meals,
        incomplete=bool(unmet or unmet_meals or any(w['code'] in ('WAITLIST_CONFLICT','WAITLIST_MISSING','WAITLIST_ATTENDANCE','SESSION_LIMIT_REGISTRATION','LOCK_CONFLICT','ATTENDANCE_CONFLICT','AVOID_REGISTRATION','FAMILY_REGISTRATIONS') for w in warnings)))
