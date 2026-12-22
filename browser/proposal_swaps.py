"""Find fixed-session exchanges that preserve the complete schedule rank."""
from copy import deepcopy
from datetime import datetime
from functools import lru_cache

from day_rules import owner, boundary
from families import repeat_key, requirement_keys
from schedule_build import planning_priorities
from scheduler import waitlist_conflict_message, soft_time_warnings
from session_limits import effective, fixed
from transitions import padding


@lru_cache(maxsize=8192)
def timestamp(value):
    return datetime.fromisoformat(value).timestamp()


def interval(event):
    return timestamp(event['start']), timestamp(event['end'])


def eligible(event, configs):
    return (fixed(event) and configs.get(event['group_id'], {}).get('mode', 'fixed') == 'fixed'
            and event['present'] and not event['registered'] and event.get('availability') != 'full'
            and not any(event.get(key) for key in ('excluded', 'waitlist_active', 'waitlist_excluded')))


def score_points(event, favor_guest_sessions):
    return (event.get('preference_score', 0),
            event.get('session_score', 0) if favor_guest_sessions else 0,
            event.get('variant_score', 0))


def conflicts(event, other, gap):
    start, end = interval(event)
    left, right = interval(other)
    wait = padding(event, other, gap)
    return start < right + wait and left < end + wait


class FixedSlot:
    """Freeze the rest of one convention day and compare only the terms a replacement can change."""

    def __init__(self, state, plan, source, attendance, priorities):
        self.source = source
        self.day = owner(source)
        self.configs = state['visit_configs']
        self.gap = plan.get('gap_minutes', 15)
        self.avoid = plan.get('avoid_repeats', True)
        self.holds = plan.get('waitlist_holds', [])
        self.priorities = priorities
        self.favor_guest_sessions = state.get('favor_guest_sessions', True)
        self.points = score_points(source, self.favor_guest_sessions)
        self.length = effective(plan.get('session_limits') or state['session_limits'], self.day)['length']
        rules = plan.get('time_rules') or state['time_rules']
        daily = rules['overrides'].get(self.day, rules['daily'])
        self.start_mode, self.arrival = daily['start_mode'], boundary(self.day, daily['start'])
        self.finish_mode, self.cutoff = daily['finish_mode'], boundary(self.day, daily['finish'])

        others = [e for e in attendance if e['id'] != source['id']]
        self.used_ids = {e['id'] for e in others}
        self.repeats = {repeat_key(e,self.avoid) for e in others if not e.get('meal')}
        covered = set().union(*(requirement_keys(e) for e in others if not e.get('meal') and not e.get('extra')))
        self.outstanding = priorities - covered
        self.fulfilled = requirement_keys(source) & self.outstanding

        start, end = interval(source)
        self.earliest, self.latest = float('-inf'), float('inf')
        self.other_early, self.other_late = 0, 0
        # Bounds keep the replacement between the same neighbors. Meals use a
        # zero buffer. Visits can override it; confirmed commitments always keep theirs.
        sequential = [e for e in others if not (e.get('meal') or e.get('registered') or e.get('extra'))]
        previous = max((e for e in sequential if interval(e)[1]<=start), key=interval, default=None)
        following = min((e for e in sequential if interval(e)[0]>=end), key=interval, default=None)
        for item in others:
            left, right = interval(item)
            needs_buffer = item is previous or item is following or item.get('registered') or item.get('extra')
            wait = padding(source,item,self.gap) if needs_buffer else 0
            if right <= start:
                self.earliest = max(self.earliest, right + wait)
            elif left >= end:
                self.latest = min(self.latest, left - wait)
            if owner(item) == self.day and not item.get('extra'):
                self.other_early = max(self.other_early, self.arrival-left)
                self.other_late = max(self.other_late, right-self.cutoff)
        self.time_score = self.time_penalties(start, end)

    def time_penalties(self, start, end):
        length_excess = max(0, end-start-self.length['value']*60) if self.length['mode']=='soft' else 0
        early = max(self.other_early, self.arrival-start) if self.start_mode=='soft' else 0
        late = max(self.other_late, end-self.cutoff) if self.finish_mode=='soft' else 0
        return length_excess, early + late

    def fits(self, event):
        if event['id'] == self.source['id'] or event['id'] in self.used_ids:
            return False
        if not eligible(event, self.configs) or score_points(event, self.favor_guest_sessions) != self.points:
            return False
        start, end = interval(event)
        if start >= end or owner(event) != self.day or start < self.earliest or end > self.latest:
            return False
        if self.start_mode=='hard' and start < self.arrival or self.finish_mode=='hard' and end > self.cutoff:
            return False
        if self.length['mode']=='hard' and end-start > self.length['value']*60:
            return False
        if self.time_penalties(start, end) != self.time_score:
            return False
        repeat = repeat_key(event, self.avoid)
        if repeat and repeat in self.repeats:
            return False
        keys = requirement_keys(event)
        if keys & self.outstanding != self.fulfilled:
            return False
        return all(not conflicts(event, h, self.gap) or
                   (h.get('waitlist_mode','strict') != 'strict' and keys & self.priorities) for h in self.holds)


def placed_items(plan, events):
    return ([events[id] for id in plan['ids'] if id in events] + plan.get('meals', [])
            + plan.get('visits', []) + plan.get('tasks', []))


def equivalent(state, candidate, outgoing, incoming):
    if outgoing['id'] not in candidate['ids'] or not eligible(outgoing,state['visit_configs']):
        return False
    events = {e['id']: e for e in state['events']}
    priorities, _ = planning_priorities(state)
    return FixedSlot(state,candidate,outgoing,placed_items(candidate,events),priorities).fits(incoming)


def catalog_alternatives(state, plan):
    if not plan or state.get('schedule_stale'):
        return {}
    events = {e['id']: e for e in state['events']}
    attendance = placed_items(plan,events)
    priorities, _ = planning_priorities(state)
    by_day = {}
    for e in events.values():
        if eligible(e,state['visit_configs']):
            by_day.setdefault(owner(e), []).append(e)
    alternatives = {}
    for id in plan['ids']:
        source = events.get(id)
        if source and eligible(source,state['visit_configs']):
            slot = FixedSlot(state,plan,source,attendance,priorities)
            fits = [e for e in by_day.get(slot.day, []) if slot.fits(e)]
            fits.sort(key=lambda e:(interval(e)!=interval(source), interval(e), e['title'].casefold(),e['id']))
            alternatives[id] = [e['id'] for e in fits]
    return alternatives


def substitute(state, candidate, outgoing, incoming, events):
    draft = deepcopy(candidate)
    old, new = outgoing['id'], incoming['id']
    draft['ids'][draft['ids'].index(old)] = new
    warnings = draft.get('warnings', [])
    for warning in warnings:
        if old in warning.get('ids', []):
            warning['ids'] = [new if id == old else id for id in warning['ids']]
            if warning['code'] == 'SOFT_SESSION_LENGTH':
                warning['message'] = incoming['title'] + warning['message'][len(outgoing['title']):]
    # Rebuild only time-sensitive warnings. A shifted session may end before a
    # soft cutoff even when a later registration still determines the day's score.
    rules = candidate.get('time_rules') or state['time_rules']
    day = owner(incoming)
    daily = rules['overrides'].get(day, rules['daily'])
    warnings[:] = [w for w in warnings if not (w['code'] in ('SOFT_START','SOFT_FINISH') and new in w['ids'])
                   and w['code'] != 'WAITLIST_CONFLICT']
    warnings.extend(soft_time_warnings(incoming, daily['start_mode'], boundary(day,daily['start']),
                                      daily['finish_mode'], boundary(day,daily['finish'])))
    holds = draft.get('waitlist_holds', [])
    if holds:
        items = [e for e in placed_items(draft,events) if not e.get('extra')] + holds
        draft['waitlist_conflicts'] = []
        for hold in holds:
            others = [e for e in items if e['id'] != hold['id'] and conflicts(e,hold,draft['gap_minutes'])]
            if others:
                ids = [e['id'] for e in others]
                draft['waitlist_conflicts'].append(dict(id=hold['id'],alternatives=ids))
                warnings.append(dict(code='WAITLIST_CONFLICT',ids=[hold['id'],*ids],
                                     message=waitlist_conflict_message(hold,others)))
        advisory = {'SOFT_START','SOFT_FINISH','SOFT_SESSION_COUNT','SOFT_SESSION_LENGTH','WAITLIST_FILTER_REGISTRATION','SOURCE_MISSING'}
        draft['incomplete'] = bool(draft.get('unmet') or draft.get('unmet_meals') or draft.get('unmet_early')
                                   or any(w['code'] not in advisory for w in warnings))
    return draft


class ProposalReview:
    def __init__(self, base):
        self.base = base
        self.candidate = base
        self.kept = {}
        self.moves = []

    def options(self, state, alternatives=None):
        events = {e['id']: e for e in state['events']}
        active = set(state['schedule']['ids'])
        removed = active - set(self.base['ids'])
        if alternatives is None:
            alternatives = catalog_alternatives(state, self.candidate)
        choices = []
        for base_id, current in zip(self.base['ids'], self.candidate['ids']):
            selected = current != base_id
            for target in alternatives.get(current, []):
                restore = selected and target == base_id
                if not restore and (selected or base_id in active or target not in removed):
                    continue
                e = events[target]
                choices.append(dict(from_id=current,to_id=target,from_title=events[current]['title'],to_title=e['title'],
                                    start=e['start'],end=e['end'],restore=restore))
        return choices

    def choose(self, state, source, target):
        events = {e['id']:e for e in state['events']}
        if (source not in events or target not in events or state.get('schedule_stale')
                or not equivalent(state,self.candidate,events[source],events[target])):
            raise ValueError('This exchange no longer fits the schedule. Review the current alternatives.')
        base_id = self.base['ids'][self.candidate['ids'].index(source)]
        self.candidate = substitute(state,self.candidate,events[source],events[target],events)
        if target == base_id:
            self.kept.pop(base_id,None)
        else:
            self.kept[base_id] = target
        self.moves.append((source,target))
        if not self.kept:
            self.moves.clear()
