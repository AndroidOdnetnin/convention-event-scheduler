"""Reset a cloned catalog's personal choices, preserving reviewed convention setup."""
import copy,json
from day_rules import defaults as time_defaults
from preferences import defaults as preference_defaults
from quick_avoid import defaults as avoid_defaults

def clear_personal_choices(store):
    with store.connect() as db:
        old=dict(db.execute('SELECT key,value FROM settings'))
        get=lambda key,default:json.loads(old.get(key,json.dumps(default)))
        families=copy.deepcopy(get('families',{}))
        for family in families.values():
            family.update(priority=False,preferred_variant=None,required_variants=[],guest_policy='none',repeat_rule='default')
        rules=copy.deepcopy(get('session_rules',{'session':{},'title':{}}))
        for entries in rules.values():
            for rule in entries.values():rule['policy']='none'
        visits=copy.deepcopy(get('visit_configs',{}))
        for visit in visits.values():
            if visit.get('mode')=='flexible':
                visit.update(timing='best',required_days=[],duration=30,minimum=None,maximum=60,arrival_minutes=30)
        prefs=preference_defaults();prefs['type_labels']=get('preferences',{}).get('type_labels',{})
        tournaments=get('tournaments',{'activities':{}});tournaments['avoid']=False
        settings=dict(families=families,session_rules=rules,visit_configs=visits,preferences=prefs,
            tournaments=tournaments,quick_avoid=avoid_defaults(),visit_locks={},time_rules=time_defaults(),revision=0)
        settings['availability_overrides']={k:v for k,v in get('availability_overrides',{}).items() if v!='full'}
        for key,default in [('dismissed_matches',[]),('different_games',[])]:settings[key]=get(key,default)
        db.execute('UPDATE events SET registered=0');db.execute('UPDATE activity_groups SET priority=0')
        db.execute('DELETE FROM settings')
        for key in ('edition','imported_at','catalog_source','activity_expansions','review_activity_ids'):
            if key in old:db.execute('INSERT INTO settings VALUES(?,?)',(key,old[key]))
        for key,value in settings.items():db.execute('INSERT INTO settings VALUES(?,?)',(key,json.dumps(value)))
