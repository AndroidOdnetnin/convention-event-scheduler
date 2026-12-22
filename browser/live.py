"""Session-scoped commands: serialized edits, recalculation, and reversible snapshots."""
import json
import sqlite3
import threading
import zlib
from activity_mappings import save as save_activity_mappings
from improvement import Improvement
from proposal_swaps import ProposalReview, catalog_alternatives
from catalog_import import edition_slug, fetch_catalog


class LiveSession:
    def __init__(self, store):
        self.store = store
        self.lock = threading.RLock()
        self.history = []
        self.alternative_revision = None
        self.alternative_ids = {}
        self.improvement=Improvement(self)

    def state(self):
        with self.lock:
            result = self.store.state()
            result['undo_count'] = len(self.history)
            result['undo_label'] = self.history[-1][0] if self.history else ''
            return result

    def alternatives(self, state):
        with self.lock:
            if state['revision'] != self.alternative_revision:
                self.alternative_ids = catalog_alternatives(state,state['schedule'])
                self.alternative_revision = state['revision']
            return self.alternative_ids

    def swap_session(self, before, payload):
        if not before['schedule'] or before['schedule_stale']:
            raise ValueError('Refresh the schedule before choosing an alternative.')
        review = ProposalReview(before['schedule'])
        review.choose(before,payload.get('from_id'),payload.get('to_id'))
        self.improvement._sync(before)
        snapshot = self.snapshot()
        schedule = review.candidate
        schedule['revision'] = before['revision'] + 1
        with self.store.connect() as db:
            self.store._bump(db)
            db.execute("INSERT OR REPLACE INTO settings VALUES('schedule',?)",(json.dumps(schedule),))
        self.history.append(('Swap Session',snapshot))
        self.history = self.history[-100:]
        self.improvement.active_swap(schedule,before['events'])
        return self.state()

    def snapshot(self):
        with self.store.connect() as db:
            return zlib.compress(db.serialize())

    def restore(self, snapshot):
        with sqlite3.connect(':memory:') as memory:
            memory.deserialize(zlib.decompress(snapshot))
            with self.store.connect() as db:
                memory.backup(db)

    def change(self, action, payload):
        if action == "import-api":
            edition = edition_slug(payload.get("edition"))
            before_fetch = self.state()
            if before_fetch["edition"] and edition != before_fetch["edition"]:
                raise ValueError("This plan belongs to a different convention edition.")
            if payload.get("revision") != before_fetch["revision"]:
                raise ValueError("This page is out of date. Reload before importing.")
            catalog = fetch_catalog(edition)
        # Every HTTP read and write uses this controller. The lock covers the
        # edit and solve, so another tab cannot observe a half-finished command.
        with self.lock:
            before = self.state()
            if type(payload.get('revision')) is not int or payload['revision'] != before['revision']:
                raise ValueError('This page is out of date. Reload before making another change.')
            if action == 'swap-session':
                return self.swap_session(before,payload)
            if action == 'undo':
                if not self.history:
                    raise ValueError('There is nothing to undo in this app session.')
                current = self.snapshot()
                try:
                    self.restore(self.history[-1][1])
                    with self.store.connect() as db:
                        revision = before['revision'] + 1
                        db.execute("INSERT OR REPLACE INTO settings VALUES('revision',?)", (str(revision),))
                        row = db.execute("SELECT value FROM settings WHERE key='schedule'").fetchone()
                        if row:
                            plan = json.loads(row[0])
                            plan['revision'] = revision
                            db.execute("UPDATE settings SET value=? WHERE key='schedule'", (json.dumps(plan),))
                except Exception:
                    self.restore(current)
                    raise
                label, _ = self.history.pop()
                if label == 'Swap Session' and row:
                    self.improvement.active_swap(plan,before['events'])
                else:
                    self.improvement.reset()
                return self.state()

            labels = {'favor-guest-sessions':'Change Convention Guest Ranking','activity-mappings':'Import Reviewed Activities','import-api':'Import From Tabletop.Events','waitlist-filter':'Change Waitlist Exclusion Rule','waitlist':'Change My Waitlist', 'session-limits':'Change Session Rules', 'quick-avoid': 'Change Avoid Choices', 'different-games': 'Change Different Games Decision', 'tournaments': 'Change Tournament Labels And Avoidance', 'session-rule': 'Change Convention Guest Preferences', 'family': 'Change Activity Family', 'dismiss-match': 'Review Match Suggestions', 'availability': 'Change Session Availability Rule', 'import': 'Import CSV', 'register': 'Change Recorded Registration',
                      'group': 'Change Activity Group', 'priority': 'Change Activity Priority',
                      'preference': 'Change Activity Preferences', 'type-label': 'Rename Event Type', 'visit': 'Change Participation Settings', 'time-rules': 'Change Meals And Attendance', 'settings': 'Change Planning Settings'}
            if action not in labels:
                raise ValueError('Unknown command.')
            snapshot = self.snapshot()
            plan = before['schedule'] or {}
            gap, repeats = plan.get('gap_minutes', 15), plan.get('avoid_repeats', True)
            try:
                if action == 'activity-mappings':
                    if payload.get('edition')!=before['edition']:
                        raise ValueError('This workbook belongs to a different convention.')
                    if not save_activity_mappings(self.store,before,payload['rows']):
                        return before
                elif action == 'import': self.store.import_csv(payload['csv'])
                elif action == "import-api": self.store.import_events(catalog, "api")
                elif action == 'tournaments': self.store.set_tournaments(payload.get('avoid'),payload.get('changes',[]))
                elif action == 'session-rule': self.store.set_session_rule(payload['id'],payload['scope'],payload.get('guest'),payload.get('policy'))
                elif action == 'family': self.store.set_family(payload.get('id'),payload.get('config'),payload.get('guest_changes'),payload.get('tournament_changes'))
                elif action == 'quick-avoid': self.store.set_quick_avoid(payload.get('scope'),payload.get('target'),payload.get('avoid'))
                elif action == 'different-games': self.store.set_different_games(payload.get('groups'),payload.get('restore',False))
                elif action == 'dismiss-match': self.store.dismiss_match(payload.get('key'),payload.get('restore',False))
                elif action == 'favor-guest-sessions':
                    self.store.set_favor_guest_sessions(payload['enabled'])
                elif action == 'waitlist-filter': self.store.set_waitlist_filter(payload['enabled'])
                elif action == 'waitlist': self.store.set_waitlist(payload['id'],payload['mode'])
                elif action == 'availability': self.store.set_availability(payload['id'], payload['mode'])
                elif action == 'register': self.store.register(payload['id'], payload['registered'],payload.get('visit_start'),payload.get('visit_minutes'))
                elif action == 'group': self.store.assign_group(payload['id'], payload.get('group_id'), payload.get('name'))
                elif action == 'priority': self.store.prioritize(payload['group_id'], payload['priority'])
                elif action == 'preference': self.store.set_preference(payload['scope'],payload['target'],payload.get('level'))
                elif action == 'type-label': self.store.rename_type(payload['source_type'],payload['label'])
                elif action == 'visit': self.store.set_visit(payload['group_id'],payload['config'])
                elif action == 'session-limits': self.store.set_session_limits(payload['session_limits'])
                elif action == 'time-rules': self.store.set_time_rules(payload['time_rules'])
                elif action == 'settings':
                    gap, repeats = payload['gap_minutes'], payload['avoid_repeats']
                    with self.store.connect() as db: self.store._bump(db)
                self.store.generate_schedule(gap, repeats)
            except Exception:
                self.restore(snapshot)
                raise
            self.improvement.reset()
            self.history.append((labels[action], snapshot))
            self.history = self.history[-100:]
            return self.state()
