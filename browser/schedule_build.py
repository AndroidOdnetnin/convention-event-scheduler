"""Pure schedule calculation, shared by live edits and background search."""
from deadline_planner import plan
from families import priorities as family_priorities
from session_rules import priorities as session_priorities
from datetime import datetime,timezone

def planning_priorities(state):
    required,names=family_priorities(state['families'])
    session_required,session_names=session_priorities(state['session_rules'],state['families'])
    required |= session_required
    names.update(session_names)
    required.update(g['id'] for g in state['groups'] if g['priority'])
    return required,names

def calculate(state,gap_minutes=None,avoid_repeats=None,**search_options):
    previous=state.get('schedule') or {}
    if gap_minutes is None:gap_minutes=previous.get('gap_minutes',15)
    if avoid_repeats is None:avoid_repeats=previous.get('avoid_repeats',True)
    required,names=planning_priorities(state)
    holds=[e for e in state['events'] if e.get('waitlist_active')]
    result=plan(state['events'],required,gap_minutes,avoid_repeats,state['time_rules'],state['visit_configs'],state['visit_locks'],session_limits=state.get('session_limits'),waitlist_holds=holds,favor_guest_sessions=state.get('favor_guest_sessions',True),**search_options)
    result['priority_names'].update(names)
    result['tournament_version']=1
    result['session_rules_version']=2
    result['family_version']=1
    result['age_rules_version']=2
    result['attendance_version']=1
    result['deadline_version']=1
    result['drop_in_version']=2
    result['waitlist_holds']=holds
    result['availability_version']=3
    result['quality_version']=2
    result['revision']=state['revision']
    result['generated_at']=datetime.now(timezone.utc).isoformat()
    return result
