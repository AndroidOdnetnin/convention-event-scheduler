from preference_changes import build_rows
"""Disposable local prototype: catalog import and recorded registrations."""
from quick_avoid import defaults as quick_avoid_defaults, remember as remember_avoid, annotate as annotate_quick_avoid
import argparse
import csv
import io
import json
import os
import re
import secrets
import sqlite3
import webbrowser
import uuid
from visit_planner import validate_visit, stamp
from deadline_planner import plan, deadline_times
from availability import ticket_count, annotate as annotate_availability
from preferences import annotate, defaults as preference_defaults, validate as validate_preferences
from day_rules import ZONE
from day_rules import defaults, validate
from live import LiveSession
from plans import PlanLibrary
from session_limits import validate as validate_session_limits
from schedule_build import calculate
from tournaments import annotate as annotate_tournaments, defaults as tournament_defaults, suggest as tournament_suggestions, validate_changes as validate_tournament_changes
from session_rules import annotate as annotate_sessions, priorities as session_priorities, defaults as session_defaults, title_key, validate_rule
from families import annotate as annotate_families, suggest, validate_family, priorities as family_priorities
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
LOCAL_ZONE = ZoneInfo('America/Chicago')
MAX_BYTES = 25 * 1024 * 1024


def parse_export(text):
    reader = csv.DictReader(io.StringIO(text.lstrip('\ufeff')))
    required = {'Event Number', 'Event Name', 'Start Date (UTC)', 'Duration (minutes)', 'View URI'}
    if not required.issubset(reader.fieldnames or []):
        raise ValueError('Missing required Tabletop.events columns.')
    events, seen, edition = [], set(), None
    for index, row in enumerate(reader, 2):
        try:
            event_id = row['Event Number'].strip()
            title = row['Event Name'].strip()
            match = re.search(r'/conventions/([^/]+)/schedule/([^/?#]+)', row['View URI'])
            if not event_id or not title or not match or match[2] != event_id:
                raise ValueError('Invalid event identity, title, or View URI.')
            if event_id in seen:
                raise ValueError('Duplicate event number.')
            if edition and edition != match[1]:
                raise ValueError('The export contains multiple convention editions.')
            edition = match[1]
            start = datetime.fromisoformat(row['Start Date (UTC)'].replace('Z', '+00:00'))
            if start.tzinfo is None:
                start = start.replace(tzinfo=timezone.utc)
            duration = int(row['Duration (minutes)'])
            if duration <= 0 or duration > 10080:
                raise ValueError('Duration must be between 1 and 10080 minutes.')
            end = start + timedelta(minutes=duration)
            local = start.astimezone(LOCAL_ZONE)
            day = (local - timedelta(hours=4)).date().isoformat()
            events.append(dict(id=event_id, edition=edition, title=title,
                activity=' '.join(title.casefold().split()), type=row.get('Event Type') or 'Uncategorized',
                start=start.isoformat(), end=end.isoformat(), day=day,
                location=' · '.join(filter(None, [row.get('Room'), row.get('Space')])),
                host=row.get('Host Names') or '', description=row.get('Description') or '',
                price=row.get('Price') or '', duration=duration, age_range=(row.get('Age Range') or '').strip(),
                max_tickets=ticket_count(row.get('Max Tickets')), sold_count=ticket_count(row.get('Sold Count')),
                wait_count=ticket_count(row.get('Wait Count'))))
            seen.add(event_id)
        except (ValueError, TypeError, AttributeError, OverflowError) as exc:
            raise ValueError(f'Row {index}: {exc}') from exc
    if not events:
        raise ValueError('The export contains no events.')
    return events


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS events (id TEXT PRIMARY KEY, data TEXT NOT NULL, registered INTEGER NOT NULL DEFAULT 0, present INTEGER NOT NULL DEFAULT 1)')
            db.execute('CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS activity_groups (id TEXT PRIMARY KEY, name TEXT NOT NULL, default_key TEXT UNIQUE, priority INTEGER NOT NULL DEFAULT 0)')
            db.execute('CREATE TABLE IF NOT EXISTS event_groups (event_id TEXT PRIMARY KEY, group_id TEXT NOT NULL)')
            self._default_groups(db)

    def _default_groups(self, db):
        rows = db.execute('SELECT id,data FROM events WHERE id NOT IN (SELECT event_id FROM event_groups)').fetchall()
        for event_id, data in rows:
            event = json.loads(data)
            group = db.execute('SELECT id FROM activity_groups WHERE default_key=?', (event['activity'],)).fetchone()
            group_id = group[0] if group else str(uuid.uuid4())
            if not group:
                db.execute('INSERT INTO activity_groups(id,name,default_key) VALUES(?,?,?)', (group_id,event['title'],event['activity']))
            db.execute('INSERT INTO event_groups VALUES(?,?)', (event_id,group_id))

    def _bump(self, db):
        db.execute("INSERT INTO settings VALUES('revision','1') ON CONFLICT(key) DO UPDATE SET value=CAST(value AS INTEGER)+1")

    @contextmanager
    def connect(self):
        connection = sqlite3.connect(self.path, timeout=10)
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def state(self):
        with self.connect() as db:
            db.execute('BEGIN')
            events = [dict(json.loads(data), registered=bool(reg), present=bool(present), group_id=group_id)
                      for data, reg, present, group_id in db.execute('SELECT e.data,e.registered,e.present,g.group_id FROM events e JOIN event_groups g ON e.id=g.event_id')]
            settings = dict(db.execute('SELECT key, value FROM settings'))
            group_rows = db.execute("""
                SELECT id, name, priority FROM activity_groups
                WHERE priority=1 OR id IN (SELECT group_id FROM event_groups)
                    OR id IN (SELECT value FROM json_each(?))
                ORDER BY name, id
            """, (settings.get('review_activity_ids','[]'),))
            groups = [dict(id=id,name=name,priority=bool(priority)) for id,name,priority in group_rows]
        preferences=json.loads(settings.get('preferences',json.dumps(preference_defaults())))
        preferences.setdefault('ages',{})
        events=annotate_availability(annotate(events,preferences),json.loads(settings.get('availability_overrides','{}')))
        session_rules=json.loads(settings.get('session_rules',json.dumps(session_defaults())))
        families=json.loads(settings.get('families','{}'))
        dismissed=json.loads(settings.get('dismissed_matches','[]'))
        different_games=json.loads(settings.get('different_games','[]'))
        quick_avoid=json.loads(settings.get('quick_avoid',json.dumps(quick_avoid_defaults())))
        quick_avoid.setdefault('sessions',[])
        events=annotate_sessions(annotate_families(events,families),session_rules,families)
        tournaments=json.loads(settings.get('tournaments',json.dumps(tournament_defaults())))
        events=annotate_tournaments(annotate_quick_avoid(events,quick_avoid,families),tournaments,families)
        tournament_candidates=tournament_suggestions(events)
        matches=suggest(groups,events,different_games)
        membership={g:id for id,f in families.items() for g in f['members']}
        matches=[m for m in matches if not (all(g in membership for g in m['groups']) and len({membership[g] for g in m['groups']})==1)]
        schedule = json.loads(settings.get('schedule','null'))
        revision = int(settings.get('revision',0))
        exclude_waitlists=json.loads(settings.get('exclude_waitlists','false'))
        participation=json.loads(settings.get('visit_configs','{}'))
        waitlists=json.loads(settings.get('waitlists','{}'))
        for e in events:
            e.update(waitlisted=e['id'] in waitlists,waitlist_mode=waitlists.get(e['id'],'strict'))
            e['waitlist_excluded']=bool(exclude_waitlists and (e.get('wait_count') or 0)>0 and participation.get(e['group_id'],{}).get('mode','fixed')=='fixed')
            e['waitlist_active']=e['waitlisted'] and not e['registered'] and json.loads(settings.get('visit_configs','{}')).get(e['group_id'],{}).get('mode','fixed')=='fixed'
        result = dict(favor_guest_sessions=json.loads(settings.get('favor_guest_sessions','true')),exclude_waitlists=exclude_waitlists,waitlists=waitlists,session_limits=validate_session_limits(json.loads(settings.get("session_limits","null"))),tournaments=tournaments,tournament_candidates=tournament_candidates,session_rules=session_rules,families=families,family_matches=matches,different_games=different_games,quick_avoid=quick_avoid,dismissed_matches=dismissed,preferences=preferences,events=sorted(events, key=lambda e: (e['start'], e['title'], e['id'])),
                    edition=settings.get('edition', ''), catalog_source=settings.get('catalog_source', 'csv'), imported_at=settings.get('imported_at', ''),
                    visit_configs=json.loads(settings.get('visit_configs','{}')), visit_locks=json.loads(settings.get('visit_locks','{}')), time_rules=validate(json.loads(settings.get('time_rules',json.dumps(defaults())))), timezone='America/Chicago', groups=groups, revision=revision, schedule=schedule,
                    schedule_stale=bool(schedule and (schedule['revision'] != revision or schedule.get('quality_version') not in (1,2) or schedule.get('availability_version') != 3 or schedule.get('age_rules_version') != 2 or schedule.get('attendance_version') != 1 or schedule.get('drop_in_version') != 2 or schedule.get('deadline_version') != 1 or schedule.get('family_version') != 1 or schedule.get('session_rules_version') != 2 or schedule.get('tournament_version') != 1)))

        if 'activity_expansions' in settings:
            result['activity_expansions']=json.loads(settings['activity_expansions'])
        result["preference_changes"] = build_rows(result)
        return result

    def import_csv(self, text):
        return self.import_events(parse_export(text), "csv")

    def import_events(self, events, source):
        imported_at = datetime.now(timezone.utc).isoformat()
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            edition = db.execute("SELECT value FROM settings WHERE key='edition'").fetchone()
            if edition and edition[0] != events[0]['edition']:
                raise ValueError('This prototype holds one convention edition. This export is for a different edition.')
            old_events = {key: json.loads(data) for key, data in db.execute("SELECT id,data FROM events")}
            old_time = db.execute("SELECT value FROM settings WHERE key='imported_at'").fetchone()
            db.execute('UPDATE events SET present=0')
            for raw in events:
                event = raw.copy()
                old = old_events.get(event["id"], {})
                if source == "api":
                    event["api_imported_at"] = imported_at
                    event["api_wait_count"] = event["wait_count"]
                    for key in ("max_tickets", "sold_count", "csv_wait_count"):
                        event[key] = old.get(key)
                    if old and "api_id" not in old:
                        event["csv_wait_count"] = old.get("wait_count")
                    event["csv_imported_at"] = old.get("csv_imported_at")
                    if old and "api_id" not in old and old_time and not event["csv_imported_at"]:
                        event["csv_imported_at"] = old_time[0]
                else:
                    event["csv_wait_count"] = event.get("wait_count")
                    event["csv_imported_at"] = imported_at
                    # CSV has no reservation-aware count. Keep the last API observation dated.
                    if old.get("api_id"):
                        for key in ("api_id", "api_imported_at", "max_quantity", "unreserved_quantity",
                                    "available_quantity", "taken_count", "reserved_tickets", "api_wait_count"):
                            event[key] = old.get(key)
                db.execute('INSERT INTO events(id,data) VALUES(?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data,present=1',
                           (event['id'], json.dumps(event)))
            db.execute("INSERT OR REPLACE INTO settings VALUES('edition',?)", (events[0]['edition'],))
            db.execute("INSERT OR REPLACE INTO settings VALUES('imported_at',?)", (imported_at,))
            db.execute("INSERT OR REPLACE INTO settings VALUES('catalog_source',?)", (source,))
            row=db.execute("SELECT value FROM settings WHERE key='availability_overrides'").fetchone()
            overrides=json.loads(row[0]) if row else {}
            db.execute("INSERT OR REPLACE INTO settings VALUES('availability_overrides',?)",(json.dumps({k:v for k,v in overrides.items() if v!='full'}),))
            self._default_groups(db)
            self._bump(db)
        return self.state()

    def register(self, event_id, registered, visit_start=None, visit_minutes=None):
        if type(registered) is not bool:
            raise ValueError('Registered must be true or false.')
        state=self.state()
        event=next((e for e in state['events'] if e['id']==event_id),None)
        if event is None: raise ValueError('Unknown event.')
        if registered and state['visit_configs'].get(event['group_id'],{}).get('mode')=='deadline':
            raise ValueError('Deadline reminders and tasks cannot be recorded as registrations. Choose an attendance participation type to record a booking.')
        locks=state['visit_locks']
        if registered and state['visit_configs'].get(event['group_id'],{}).get('mode')=='flexible':
            if not isinstance(visit_start,str) or type(visit_minutes) is not int or visit_minutes<1:
                raise ValueError('Enter an explicit visit start and duration before recording this visit.')
            start=datetime.fromisoformat(visit_start)
            if start.tzinfo is None:
                if start.replace(tzinfo=ZONE).utcoffset()!=start.replace(tzinfo=ZONE,fold=1).utcoffset():
                    raise ValueError('The visit time is ambiguous or nonexistent because of daylight saving time.')
                start=start.replace(tzinfo=ZONE)
            end=start+timedelta(minutes=visit_minutes)
            if start.timestamp()<stamp(event['start']) or end.timestamp()>stamp(event['end']):
                raise ValueError('The recorded visit must fit within the opening window.')
            locks[event_id]=dict(start=start.isoformat(),end=end.isoformat())
        elif not registered: locks.pop(event_id,None)
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES('visit_locks',?)",(json.dumps(locks),))
            result = db.execute('UPDATE events SET registered=? WHERE id=?', (int(registered), event_id))
            if result.rowcount != 1:
                raise ValueError('Unknown event.')
            self._bump(db)
        return self.state()

    def assign_group(self, event_id, group_id=None, name=None):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            if not db.execute('SELECT 1 FROM events WHERE id=?',(event_id,)).fetchone():
                raise ValueError('Unknown event.')
            if group_id:
                if name or not db.execute('SELECT 1 FROM activity_groups WHERE id=?',(group_id,)).fetchone():
                    raise ValueError('Choose an existing group or enter a new name, not both.')
            else:
                if not isinstance(name,str) or not name.strip() or len(name.strip())>160:
                    raise ValueError('Enter an activity name between 1 and 160 characters.')
                name=' '.join(name.split())
                if any(n.casefold()==name.casefold() for (n,) in db.execute('SELECT name FROM activity_groups')):
                    raise ValueError('That activity group already exists. Choose it from the list.')
                group_id=str(uuid.uuid4())
                db.execute('INSERT INTO activity_groups(id,name) VALUES(?,?)',(group_id,name))
            db.execute('UPDATE event_groups SET group_id=? WHERE event_id=?',(group_id,event_id))
            self._bump(db)
        return self.state()

    def prioritize(self, group_id, priority):
        if type(priority) is not bool:
            raise ValueError('Priority must be true or false.')
        with self.connect() as db:
            result=db.execute('UPDATE activity_groups SET priority=? WHERE id=?',(int(priority),group_id))
            if result.rowcount!=1:
                raise ValueError('Unknown activity group.')
            self._bump(db)
        return self.state()

    def set_preference(self, scope, target, level):
        state=self.state()
        if scope not in ('types','activities','ages'): raise ValueError('Invalid preference scope.')
        valid=({g['id'] for g in state['groups']} if scope=='activities' else {e['type' if scope=='types' else 'age_range'] for e in state['events']})
        if target not in valid: raise ValueError('Unknown preference target.')
        preferences=state['preferences'];quick_avoid=state['quick_avoid']
        remember_avoid(quick_avoid,scope,target,preferences[scope].get(target),level)
        if level is None: preferences[scope].pop(target,None)
        else: preferences[scope][target]=level
        self._save_preferences(preferences,quick_avoid)

    def set_quick_avoid(self, scope, target, avoid):
        if type(avoid) is not bool or not isinstance(target,str):raise ValueError('Invalid Avoid choice.')
        state=self.state();settings=state['quick_avoid']
        if scope in ('families','sessions'):
            known=state['families'] if scope=='families' else {e['id'] for e in state['events']}
            if target not in known:raise ValueError('Unknown Avoid target.')
            ids=set(settings[scope])
            if avoid:ids.add(target)
            else:ids.discard(target)
            settings[scope]=sorted(ids)
            with self.connect() as db:
                db.execute("INSERT OR REPLACE INTO settings VALUES('quick_avoid',?)",(json.dumps(settings),));self._bump(db)
        elif scope in ('activities','types','ages'):
            level='avoid' if avoid else settings['previous'][scope].get(target)
            if not avoid and state['preferences'][scope].get(target)!='avoid':raise ValueError('Avoid is not set for this target.')
            self.set_preference(scope,target,level)
        else:raise ValueError('Invalid Avoid scope.')

    def rename_type(self, source_type, label):
        state=self.state();types={e['type'] for e in state['events']}
        if source_type not in types: raise ValueError('Unknown event type.')
        if not isinstance(label,str) or len(label)>160: raise ValueError('Type labels must contain at most 160 characters.')
        label=' '.join(label.split()) or source_type
        preferences=state['preferences']
        if any(preferences['type_labels'].get(t,t).casefold()==label.casefold() for t in types if t!=source_type):
            raise ValueError('Another event type already uses that label.')
        preferences['type_labels'][source_type]=label
        self._save_preferences(preferences)

    def _save_preferences(self, preferences, quick_avoid=None):
        validate_preferences(preferences)
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES('preferences',?)",(json.dumps(preferences),))
            if quick_avoid is not None:db.execute("INSERT OR REPLACE INTO settings VALUES('quick_avoid',?)",(json.dumps(quick_avoid),))
            self._bump(db)

    def set_favor_guest_sessions(self, enabled):
        if type(enabled) is not bool:
            raise ValueError('Favor Convention Guest Sessions requires a checkbox value.')
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES('favor_guest_sessions',?)", (json.dumps(enabled),))
            self._bump(db)

    def set_waitlist_filter(self, enabled):
        if type(enabled) is not bool:raise ValueError('Exclude Sessions With Waitlists must be true or false.')
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            db.execute("INSERT OR REPLACE INTO settings VALUES('exclude_waitlists',?)",(json.dumps(enabled),))
            self._bump(db)

    def set_waitlist(self, event_id, mode):
        if mode not in ('none','strict','priority'):raise ValueError('Choose a valid waitlist protection rule.')
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            if not db.execute('SELECT 1 FROM events WHERE id=?',(event_id,)).fetchone():raise ValueError('Unknown event.')
            row=db.execute("SELECT value FROM settings WHERE key='waitlists'").fetchone()
            choices=json.loads(row[0]) if row else {}
            if mode=='none':choices.pop(event_id,None)
            else:choices[event_id]=mode
            db.execute("INSERT OR REPLACE INTO settings VALUES('waitlists',?)",(json.dumps(choices),))
            self._bump(db)

    def set_availability(self, event_id, mode):
        if mode not in ('imported', 'no_registration', 'full'):
            raise ValueError('Choose a valid availability rule.')
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            if not db.execute('SELECT 1 FROM events WHERE id=?', (event_id,)).fetchone():
                raise ValueError('Unknown event.')
            row = db.execute("SELECT value FROM settings WHERE key='availability_overrides'").fetchone()
            overrides = json.loads(row[0]) if row else {}
            if mode == 'imported': overrides.pop(event_id, None)
            else: overrides[event_id] = mode
            db.execute("INSERT OR REPLACE INTO settings VALUES('availability_overrides',?)", (json.dumps(overrides),))
            self._bump(db)

    def set_visit(self, group_id, config):
        config=validate_visit(config)
        state=self.state()
        if not any(g['id']==group_id for g in state['groups']): raise ValueError('Unknown activity group.')
        old=state['visit_configs'].get(group_id,{}).get('mode','fixed')
        if old!=config['mode'] and any(e['registered'] and e['group_id']==group_id for e in state['events']):
            raise ValueError('This group has a recorded registration. Remove its local registration before changing participation, then record the intended interval again. Existing bookings are unchanged.')
        if config['mode']=='deadline':
            for event in state['events']:
                if event['group_id']==group_id and event['present']: deadline_times(event,config)
        configs=state['visit_configs'];configs[group_id]=config
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES('visit_configs',?)",(json.dumps(configs),))
            self._bump(db)

    def set_session_rule(self, event_id, scope, guest, policy):
        if scope not in ('session','title'): raise ValueError('Choose a valid session scope.')
        rule=validate_rule(guest,policy)
        state=self.state()
        event=next((e for e in state['events'] if e['id']==event_id),None)
        if event is None: raise ValueError('Unknown session.')
        key=event_id if scope=='session' else title_key(event['title'])
        rules=state['session_rules']
        if guest is None and policy is None: rules[scope].pop(key,None)
        else: rules[scope][key]=rule
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES('session_rules',?)",(json.dumps(rules),))
            self._bump(db)

    def set_tournaments(self, avoid, changes):
        state=self.state()
        settings=validate_tournament_changes(state['tournaments'],avoid,changes,state['groups'])
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES('tournaments',?)",(json.dumps(settings),))
            self._bump(db)

    def set_family(self, id, config, guest_changes=None, tournament_changes=None):
        state=self.state();families=state['families']
        if tournament_changes is not None:
            if config is None:raise ValueError('Cannot change tournament activities while removing a family.')
            validate_tournament_changes(state['tournaments'],None,tournament_changes,state['groups'])
        if guest_changes is not None and (not isinstance(guest_changes,list) or config is None):raise ValueError('Invalid guest changes.')
        if id is not None and id not in families:raise ValueError('Unknown family.')
        if config is None:
            if id is None:raise ValueError('Choose a family to remove.')
            del families[id]
        else:
            config=validate_family(config,state['groups'],families,id)
            for change in guest_changes or []:
                event=next((e for e in state['events'] if e['id']==change.get('id')),None)
                if event is None or event['group_id'] not in config['members']:raise ValueError('Guest edits must refer to a session in this family.')
                self.set_session_rule(change['id'],change['scope'],change.get('guest'),change.get('policy'))
            if tournament_changes:
                if any(c['group_id'] not in config['members'] for c in tournament_changes):raise ValueError('Tournament edits must refer to an activity in this family.')
                self.set_tournaments(None,tournament_changes)
            families[id or str(uuid.uuid4())]=config
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES('families',?)",(json.dumps(families),));self._bump(db)

    def set_different_games(self, groups, restore=False):
        state=self.state()
        if type(restore) is not bool or not isinstance(groups,list) or len(groups)!=2 or any(not isinstance(g,str) for g in groups) or groups[0]==groups[1]:
            raise ValueError('Choose two different activity groups.')
        pair=sorted(groups);decisions=state['different_games']
        if restore:
            if pair not in decisions:raise ValueError('Unknown different-games decision.')
            decisions.remove(pair)
        else:
            if not set(pair)<={g['id'] for g in state['groups']}:raise ValueError('Unknown activity group.')
            if pair not in decisions:decisions.append(pair)
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES('different_games',?)",(json.dumps(sorted(decisions)),));self._bump(db)

    def dismiss_match(self, key, restore=False):
        state=self.state();dismissed=set(state['dismissed_matches'])
        if type(restore) is not bool:raise ValueError('Invalid dismissal action.')
        if restore:dismissed.clear()
        else:
            if key not in {m['key'] for m in state['family_matches']}:raise ValueError('Unknown match suggestion.')
            dismissed.add(key)
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES('dismissed_matches',?)",(json.dumps(sorted(dismissed)),));self._bump(db)

    def set_session_limits(self,rules):
        rules=validate_session_limits(rules)
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES('session_limits',?)",(json.dumps(rules),))
            self._bump(db)

    def set_time_rules(self, rules):
        rules=validate(rules)
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES('time_rules',?)",(json.dumps(rules),))
            self._bump(db)

    def generate_schedule(self, gap_minutes, avoid_repeats):
        before=self.state()
        result=calculate(before,gap_minutes,avoid_repeats)
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row=db.execute("SELECT value FROM settings WHERE key='revision'").fetchone()
            if int(row[0] if row else 0)!=before['revision']:
                raise ValueError('Inputs changed during generation. Generate again using your latest choices.')
            db.execute("INSERT OR REPLACE INTO settings VALUES('schedule',?)",(json.dumps(result),))
        return self.state()


class LocalHTTPServer(ThreadingHTTPServer):
    # Chrome can open many asset/API connections together after a reload.
    request_queue_size = 128


def create_server(store, port):
    token = secrets.token_urlsafe(32)
    library = PlanLibrary(store)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, status, data, kind='application/json'):
            body = data if isinstance(data, bytes) else json.dumps(data).encode()
            self.send_response(status)
            self.send_header('Content-Type', kind)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            try:
                self.end_headers()
                self.wfile.write(body)
            except (ConnectionError, TimeoutError):
                # Reload closes old requests; the saved plan is unaffected.
                self.close_connection = True

        def valid_host(self):
            return self.headers.get('Host') in {f'127.0.0.1:{self.server.server_port}', f'localhost:{self.server.server_port}'}

        def do_GET(self):
            if not self.valid_host():
                return self.reply(403, {'error': 'Invalid host.'})
            if self.path in ('/api/improve-status','/api/state'):
                try:
                    plan_id=self.headers.get('X-Plan-ID') or None
                    result=library.search_status(plan_id) if self.path=='/api/improve-status' else library.state(plan_id)
                    return self.reply(200,result)
                except ValueError as exc:return self.reply(400,{'error':str(exc)})
                except OSError:return self.reply(500,{'error':'Could not access saved plan files. Check the local data folder.'})
            if self.path in ('/waitlists.js','/preference-changes.js','/plans.js','/session-limits.js','/search-controls.js','/improvement.js','/families.js','/tournaments.js','/family-membership.js','/registration-queue.js','/registration.js','/quick-avoid.js'):
                return self.reply(200,(ROOT / self.path.lstrip('/')).read_bytes(),'application/javascript; charset=utf-8')
            if self.path == '/':
                page = (ROOT / 'index.html').read_text(encoding='utf-8').replace('__TOKEN__', token)
                if store.path.name == 'demo.db':
                    intro = (ROOT / 'demo-intro.html').read_text(encoding='utf-8')
                    page = page.replace('<main>', '<main class="tour">' + intro, 1)
                    page = page.replace('Prototype · Checkpoint 29', 'Demo · Changes are temporary')
                return self.reply(200, page.encode(), 'text/html; charset=utf-8')
            return self.reply(404, {'error': 'Not found.'})

        def do_POST(self):
            if not self.valid_host() or self.headers.get('X-Prototype-Token') != token:
                return self.reply(403, {'error': 'Reload the app and try again.'})
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if length <= 0 or length > MAX_BYTES:
                    raise ValueError('Choose an export smaller than 25 MB.')
                payload = json.loads(self.rfile.read(length))
                action = self.path.removeprefix('/api/')
                if not payload.get('plan_id') or self.headers.get('X-Plan-ID')!=payload['plan_id']:
                    raise ValueError('This request does not identify the current plan. Reload before editing.')
                result=library.command(action,payload)
                self.reply(200, result)
            except (ValueError, KeyError, TypeError, UnicodeError) as exc:
                self.reply(400, {'error': str(exc)})
            except OSError:
                self.reply(500, {'error': 'Could not save the plan list or copy its database. Existing plans remain available; check disk space and permissions.'})
            except sqlite3.Error:
                self.reply(500, {'error': 'Could not save local data. Close any other prototype instance and try again.'})

    return LocalHTTPServer(('127.0.0.1', port), Handler)


def serve(store, port, open_browser):
    server = create_server(store, port)
    url = f'http://127.0.0.1:{server.server_port}/'
    print(f'Convention Planner PROTOTYPE: {url}', flush=True)
    print(f'Local data: {store.path}', flush=True)
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, default=55810)
    parser.add_argument('--no-browser', action='store_true')
    parser.add_argument('--data-dir', type=Path, default=Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / 'ConventionEventScheduler')
    args = parser.parse_args()
    serve(Store(args.data_dir / 'prototype.db'), args.port, not args.no_browser)
