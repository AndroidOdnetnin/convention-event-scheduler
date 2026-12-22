"""Personal fixed-session limits; independent overrides for each convention day."""
import copy
from datetime import date

def defaults():
 return {'daily':{'count':{'mode':'none','value':3},'length':{'mode':'none','value':120}},'overrides':{}}

def validate(value):
 if value is None:return defaults()
 if not isinstance(value,dict) or set(value)!={'daily','overrides'} or not isinstance(value['overrides'],dict) or len(value['overrides'])>366:raise ValueError('Invalid session limits.')
 if not isinstance(value['daily'],dict) or set(value['daily'])!={'count','length'}:raise ValueError('Both default session limits are required.')
 for day in value['overrides']:
  if not isinstance(day,str) or date.fromisoformat(day).isoformat()!=day:raise ValueError('Invalid session limit date.')
 for row in [value['daily'],*value['overrides'].values()]:
  if not isinstance(row,dict) or set(row)-{'count','length'}:raise ValueError('Invalid session limit override.')
  for kind,rule in row.items():
   if not isinstance(rule,dict) or set(rule)!={'mode','value'} or rule['mode'] not in ('none','soft','hard'):raise ValueError('Choose No Limit, Soft Preference or Hard Limit.')
   low,high=(0,100) if kind=='count' else (1,1440)
   if type(rule['value']) is not int or not low<=rule['value']<=high:raise ValueError('Session count must be 0–100; session length must be 1–1440 whole minutes.')
 return copy.deepcopy(value)

def effective(rules,day):
 return {**rules['daily'],**rules['overrides'].get(day,{})}

def fixed(event):
 return not any(event.get(k) for k in ('visit','meal','deadline_task','reminder','session_limit_exempt'))

def quality_key(plan):
 key=list(plan.get('quality_key') or [])
 # Checkpoint 22 keys predate the two soft session-limit criteria.
 if len(key)==12:key[3:3]=[0,0]
 # Checkpoint 25 inserted a waitlist penalty before ordinary preferences.
 if len(key)==15:del key[8]
 return key
