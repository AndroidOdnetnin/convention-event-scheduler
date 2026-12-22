"""Reviewed tournament labels; suggestions never classify imported data by themselves."""
import re
from collections import defaultdict


def defaults():
    return dict(avoid=True,activities={})


def validate_changes(settings,avoid,changes,groups):
    if avoid is not None and type(avoid) is not bool:raise ValueError('Avoid Tournaments must be true or false.')
    if not isinstance(changes,list):raise ValueError('Invalid tournament changes.')
    result=dict(avoid=settings['avoid'] if avoid is None else avoid,activities=dict(settings['activities']))
    known={g['id'] for g in groups}
    for change in changes:
        if not isinstance(change,dict) or set(change)!={'group_id','value'}:raise ValueError('Invalid activity classification.')
        group,value=change['group_id'],change['value']
        if not isinstance(group,str) or group not in known:raise ValueError('Unknown activity group.')
        if value is not None and type(value) is not bool:raise ValueError('Tournament must be true, false, or inherited.')
        if value is None:result['activities'].pop(group,None)
        else:result['activities'][group]=value
    return result


def annotate(events,settings,families):
    result=[]
    for source in events:
        e=dict(source);family=bool(families.get(e.get('family_id'),{}).get('tournament',False))
        override=settings['activities'].get(e['group_id'])
        tournament=family if override is None else override
        excluded=bool(tournament and settings['avoid'])
        e.update(tournament=tournament,tournament_family=family,tournament_override=override,tournament_excluded=excluded,excluded=bool(e.get('excluded') or excluded))
        if excluded:e['preference_reason']=e.get('preference_reason','')+' Avoid Tournaments excludes this tournament activity.'
        result.append(e)
    return result


def classify(event):
    title=event['title'];description=event.get('description','')
    tournament=bool(re.search(r'\btournaments?\b',title,re.I))
    teaching=bool(re.search(r'\blearn[ -]+to[ -]+play\b',title,re.I))
    signal=bool(re.search(r'\b(tournaments?|championships?|qualifiers?)\b',title+' '+description,re.I))
    if teaching and not tournament and signal:
        return False,'strong','Standalone Learn To Play title; its tournament reference does not establish tournament participation.'
    if tournament:return True,'strong','The imported title explicitly includes Tournament.'
    if not teaching and re.search(r'\b(championships?|qualifiers?)\b',title,re.I):
        return True,'strong','The imported title explicitly identifies a Championship or Qualifier.'
    if signal:return None,'possible','The description mentions tournament play; this may describe a scenario or another event. Review before labeling.'
    return None,None,None


def suggest(events):
    groups=defaultdict(list)
    for e in events:
        if e['present']:groups[e['group_id']].append(e)
    result=[]
    for group,rows in groups.items():
        findings=[classify(e) for e in rows]
        if not any(confidence for value,confidence,reason in findings):continue
        values={value for value,confidence,reason in findings}
        consistent=len(values)==1 and all(confidence=='strong' for value,confidence,reason in findings)
        result.append(dict(group_id=group,session_count=len(rows),event_ids=[e['id'] for e in rows],titles=sorted({e['title'] for e in rows}),suggested=next(iter(values)) if consistent else None,confidence='strong' if consistent else 'possible',reasons=list(dict.fromkeys(reason for value,confidence,reason in findings if reason))+([] if consistent else ['Apply a group label only if it describes every session in this activity.'])))
    return sorted(result,key=lambda c:(c['confidence']!='strong',c['titles'][0].casefold(),c['group_id']))
