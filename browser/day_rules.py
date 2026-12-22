"""Local convention-day boundaries and flexible meal candidate intervals."""
import copy
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

ZONE=ZoneInfo('America/Chicago')


def defaults():
    return dict(daily=dict(start_mode='none',start='09:00',finish_mode='none',finish='00:00',
        lunch=dict(enabled=False,start='12:00',end='14:00',minutes=60),
        dinner=dict(enabled=False,start='18:00',end='20:00',minutes=60)),overrides={})


def clock_minutes(value):
    if not isinstance(value,str) or not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d|24:00',value):
        raise ValueError('Times must use HH:MM, including 00:00 or 24:00 for midnight.')
    hour,minute=map(int,value.split(':'))
    return hour*60+minute+(1440 if hour<4 else 0)


def boundary(day,clock):
    naive=datetime.fromisoformat(day)+timedelta(minutes=clock_minutes(clock))
    aware=naive.replace(tzinfo=ZONE)
    if aware.utcoffset()!=naive.replace(tzinfo=ZONE,fold=1).utcoffset():
        raise ValueError('This local boundary is ambiguous or nonexistent because of daylight saving time.')
    return aware.timestamp()


def owner(event):
    return (datetime.fromisoformat(event['start']).astimezone(ZONE)-timedelta(hours=4)).date().isoformat()


def validate(rules):
    if rules is None: return defaults()
    if not isinstance(rules,dict) or set(rules)!={'daily','overrides'} or not isinstance(rules['overrides'],dict):
        raise ValueError('Invalid daily settings.')
    if len(rules['overrides'])>366: raise ValueError('Too many day overrides.')
    for day in rules['overrides']:
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}',day): raise ValueError('Invalid override date.')
        datetime.fromisoformat(day)
    rules=copy.deepcopy(rules)
    for daily in [rules['daily'],*rules['overrides'].values()]:
        if isinstance(daily,dict) and set(daily)=={'finish_mode','finish','lunch','dinner'}:
            daily.update(start_mode='none',start='09:00')
        if not isinstance(daily,dict) or set(daily)!={'start_mode','start','finish_mode','finish','lunch','dinner'}:
            raise ValueError('Invalid daily settings.')
        if daily['finish_mode'] not in ('none','soft','hard'): raise ValueError('Invalid finish mode.')
        clock_minutes(daily['finish'])
        if daily['start_mode'] not in ('none','soft','hard'): raise ValueError('Invalid start mode.')
        clock_minutes(daily['start'])
        if daily['start_mode']==daily['finish_mode']=='hard' and clock_minutes(daily['start'])>=clock_minutes(daily['finish']):
            raise ValueError('Hard Start Time must be before hard Finish Time.')
        for name in ('lunch','dinner'):
            meal=daily[name]
            if not isinstance(meal,dict) or set(meal)!={'enabled','start','end','minutes'}: raise ValueError('Invalid meal settings.')
            if type(meal['enabled']) is not bool or type(meal['minutes']) is not int or not 1<=meal['minutes']<=360:
                raise ValueError('Meal duration must be 1–360 whole minutes.')
            if clock_minutes(meal['end'])-clock_minutes(meal['start'])<meal['minutes']:
                raise ValueError('The entire meal must fit within its window.')
    return copy.deepcopy(rules)


def prepare(events,rules):
    rules=validate(rules)
    days=sorted({owner(e) for e in events if e['present'] or e['registered']})
    limits={}
    meals=[]
    requirements={}
    for day in days:
        daily=rules['overrides'].get(day,rules['daily'])
        cutoff=boundary(day,daily['finish'])
        limits[day]=(daily['finish_mode'],cutoff)
        for name in ('lunch','dinner'):
            meal=daily[name]
            if not meal['enabled']: continue
            key=f'meal:{day}:{name}'
            requirements[key]=f'{name.title()} on {day}'
            start,end=boundary(day,meal['start']),boundary(day,meal['end'])
            if daily['finish_mode']=='hard': end=min(end,cutoff)
            if daily['start_mode']=='hard': start=max(start,boundary(day,daily['start']))
            duration=meal['minutes']*60
            # Bounded prototype: sample every 15 minutes plus event-end boundaries.
            starts={start+i*900 for i in range(max(0,int((end-start-duration)//900)+1))}
            starts.update(datetime.fromisoformat(e['end']).timestamp() for e in events)
            starts.add(end-duration)
            if daily['start_mode']!='none': starts.add(boundary(day,daily['start']))
            for candidate in sorted(t for t in starts if start<=t and t+duration<=end):
                meals.append(dict(id=f'{key}:{int(candidate)}',group_id=key,title=name.title(),day=day,
                    start=datetime.fromtimestamp(candidate,ZONE).isoformat(),
                    end=datetime.fromtimestamp(candidate+duration,ZONE).isoformat(),
                    registered=False,present=True,meal=True))
    return rules,days,limits,meals,requirements


def start_limit(day,rules):
    daily=rules['overrides'].get(day,rules['daily'])
    return daily['start_mode'],boundary(day,daily['start'])
