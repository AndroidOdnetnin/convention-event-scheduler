"""Session-only deeper searches; no database mutation until explicit apply."""
import copy,json,threading,time,uuid,math
from datetime import datetime,timezone
from search_policy import custom_budget,custom_pass,MAX_WIDTH
from search_progress import fingerprint,load as load_progress,save as save_progress
from schedule_build import calculate
from session_rules import game_identity
from session_limits import quality_key
from proposal_swaps import ProposalReview, catalog_alternatives

LABELS=['More Meals Placed','More Priorities Met','More Early Arrival Priorities Met','Fewer Sessions Above Soft Daily Limits','Less Time Above Soft Session Lengths','More Activities','Less Time Outside Soft Attendance Limits','Closer To Preferred Visit Durations','Better Activity Preferences','Better Guest Session Match','Better Variant Match','Earlier Preferred Visits','More Deadline Tasks','Longer Visits Without A Duration Target']

METRICS=['Meals Placed','Priorities Met','Early Arrival Priorities Met','Sessions Above Soft Daily Limits','Time Above Soft Session Lengths','Activities','Time Outside Soft Attendance Limits','Distance From Preferred Visit Durations','Activity Preference Score','Guest Session Score','Preferred Variant Matches','Early Visit Delay','Deadline Tasks','Visit Time Without A Duration Target']

def attendance(plan,events):
    by_id={e['id']:e for e in events};rows=[]
    for e in [*[by_id[id] for id in plan.get('ids',[]) if id in by_id],*plan.get('meals',[]),*plan.get('visits',[]),*plan.get('tasks',[])]:
        rows.append(dict(id=e['id'],title=e.get('title','Attendance'),start=e['start'],end=e['end'],registered=e.get('registered',False)))
    return rows

def occurrence_preferences(plan, events_by_id):
    profile = {}
    attendance = [events_by_id[id] for id in plan.get('ids', []) if id in events_by_id]
    attendance.extend(v for v in plan.get('visits', []) if not v.get('extra'))
    for event in attendance:
        count, guests, variants = profile.get(game_identity(event), (0, 0, 0))
        profile[game_identity(event)] = (count + 1, guests + event.get('session_score', 0),
                                         variants + event.get('variant_score', 0))
    return profile


def improvement_reason(current, candidate, events):
    old, new = quality_key(current), quality_key(candidate)
    if not old or len(old) != len(new):
        return None
    first = next((i for i, (a,b) in enumerate(zip(old,new)) if a != b), None)
    if first is None:
        return None
    if first == METRICS.index('Preferred Variant Matches') and not candidate.get('favor_guest_sessions', True):
        # If variant points are the deciding factor, check whether that variant belongs
        # to the same game as a preferred guest. Unrelated guest totals never rank plans.
        by_id = {e['id']:e for e in events}
        a = occurrence_preferences(current, by_id)
        b = occurrence_preferences(candidate, by_id)
        if a.keys() == b.keys() and all(a[k][0] == b[k][0] for k in a):
            tradeoff = any((b[k][1]-a[k][1]) * (b[k][2]-a[k][2]) < 0 for k in a)
            if tradeoff and all(b[k][1:] >= a[k][1:] for k in a):
                return 'Better Guest Match Within The Same Games'
            if tradeoff and all(b[k][1:] <= a[k][1:] for k in a):
                return None
    return LABELS[first] if new[first] < old[first] else None


def compare(current,candidate,events):
    a=quality_key(current);b=quality_key(candidate)
    reason=improvement_reason(current,candidate,events)
    before=attendance(current,events);after=attendance(candidate,events)
    key=lambda e:(e['id'],e['start'],e['end'])
    old={key(e) for e in before};new={key(e) for e in after}
    guest_attendance = None
    if candidate.get('favor_guest_sessions', True) is False:
        guests = {event['id'] for event in events if event.get('convention_guest')}
        def attended_guests(plan):
            return len(guests.intersection(plan.get('ids', []))) + sum(
                visit.get('source_id') in guests for visit in plan.get('visits', []))
        guest_attendance = dict(before=attended_guests(current), after=attended_guests(candidate))
    return dict(guest_attendance=guest_attendance,better=bool(reason),reason=reason or 'No Better Schedule Found',
        metrics=[dict(label=label,before=round((-x if i in (0,1,2,5,8,9,10,12,13) else x)/(60 if i in (4,6,7,11,13) else 1),2),after=round((-y if i in (0,1,2,5,8,9,10,12,13) else y)/(60 if i in (4,6,7,11,13) else 1),2),unit='minutes' if i in (4,6,7,11,13) else 'score' if i in (8,9) else '') for i,(label,x,y) in enumerate(zip(METRICS,a or [],b or [])) if x!=y],
        activity_before=current.get('activity_count',0),activity_after=candidate.get('activity_count',0),
        added=[e for e in after if key(e) not in old],removed=[e for e in before if key(e) not in new],
        unmet_before=current.get('unmet',[]),unmet_after=candidate.get('unmet',[]),warnings=candidate.get('warnings',[])+candidate.get('unmet_meals',[])+candidate.get('unmet_early',[]))

def search_check(cancel, deadline):
    """Bound search work and periodically let HTTP/SQLite threads run."""
    next_yield = time.monotonic() + .01
    def check():
        nonlocal next_yield
        now = time.monotonic()
        if cancel.is_set() or now >= deadline:
            raise TimeoutError()
        if now >= next_yield:
            # Event.wait releases the GIL and wakes immediately on cancellation.
            cancel.wait(.001)
            next_yield = time.monotonic() + .01
            if cancel.is_set() or time.monotonic() >= deadline:
                raise TimeoutError()
    return check

class Improvement:
    def __init__(self,live,calculator=calculate,budgets=(5,15,30)):
        self.live=live;self.calculator=calculator;self.budgets=budgets
        self.revision=None;self.level=0;self.best=None;self.job=None
        self.custom_cursor=0;self.input_key=None;self.save_message='';self.saved_at=None;self.last_save=0
        self.review = None
        self.review_id = uuid.uuid4().hex
        self.catalog_candidate = None
        self.catalog_options = {}
        self.progress_path=live.store.path.with_suffix('.search.json')

    def reset(self,clear_saved=True):
        if self.job:self.job['cancel'].set()
        self.revision=None;self.level=0;self.best=None;self.job=None;self.custom_cursor=0;self.input_key=None
        self.saved_at=None;self.save_message=''
        self.review = None
        self.review_id = uuid.uuid4().hex
        if clear_saved:
            try:self.progress_path.unlink(missing_ok=True)
            except OSError:self.save_message='Could not remove old search checkpoint; revision checks will prevent stale recovery.'

    def _sync(self,state):
        if self.revision==state['revision']:
            if self.input_key is None:self.input_key=fingerprint(state)
            return
        first=self.revision is None
        self.reset(clear_saved=not first)
        self.revision=state['revision'];self.input_key=fingerprint(state);self.best=copy.deepcopy(state['schedule'])
        if not first or not self.progress_path.exists():return
        saved=load_progress(self.progress_path)
        if not saved or saved.get('fingerprint')!=self.input_key or saved.get('revision')!=self.revision:
            self.save_message='Saved search ignored: unreadable, outdated, or for different planning inputs.';return
        try:
            candidate=saved['best']
            if not isinstance(candidate,dict):raise ValueError()
            key=quality_key(candidate)
            if not isinstance(key,list) or len(key)!=len(LABELS) or not all(type(x) in (int,float) and math.isfinite(x) for x in key):raise ValueError()
            if not isinstance(candidate.get('ids'),list):raise ValueError()
            # Also validates the structures consumed by the comparison UI.
            if self.best and compare(self.best,candidate,state['events'])['better']:self.best=candidate
            self.level=max(0,min(len(self.budgets),int(saved.get('level',0))))
            self.custom_cursor=max(0,int(saved.get('custom_cursor',0)))
            data=saved.get('job') or {}
            if not isinstance(data,dict):raise ValueError()
            for field in ('budget','elapsed','last_improvement'):
                value=data.get(field)
                if value is not None and (type(value) not in (int,float) or not math.isfinite(value) or value<0):raise ValueError()
            if data.get('budget',0)>86400:raise ValueError()
            if data.get('width') is not None and (type(data['width']) is not int or not 1<=data['width']<=MAX_WIDTH):raise ValueError()
            self.job=dict(id=str(uuid.uuid4()),cancel=threading.Event(),status='recovered',started=time.monotonic(),
                mode=data.get('mode','quick'),budget=float(data.get('budget',0)),elapsed=float(data.get('elapsed',0)),
                width=data.get('width'),completed=int(data.get('completed',0)),last_improvement=data.get('last_improvement'),
                message='Recovered completed results. The previous search is stopped; review or start another search. Maximum not proven.')
            review_data = saved.get('review')
            if review_data:
                try:
                    review = ProposalReview(review_data['base'])
                    if not compare(state['schedule'], review.base, state['events'])['better']:
                        raise ValueError()
                    for source, target in review_data['moves'] if 'moves' in review_data else review_data['kept']:
                        review.choose(state, source, target)
                    if review.kept or bool(improvement_reason(review.base,self.best,state['events'])):
                        self.review = review
                except (KeyError, IndexError, TypeError, ValueError):
                    self.job['message'] += ' The saved session choices could not be recovered.'
            self.saved_at=saved.get('saved_at');self.save_message='Saved candidate recovered; no search was restarted.'
        except (KeyError,TypeError,ValueError,OverflowError):
            self.best=copy.deepcopy(state['schedule']);self.job=None;self.level=0;self.custom_cursor=0
            self.save_message='Saved search ignored: invalid checkpoint contents.'

    def elapsed(self,job):
        return time.monotonic()-job['started'] if job['status']=='running' else job.get('elapsed',0)

    def persist(self):
        # Caller holds the live lock: a superseded worker cannot save over newer inputs.
        if self.best is None or self.input_key is None:return
        job=self.job
        metadata={k:job.get(k) for k in ('mode','budget','width','completed','last_improvement')} if job else {}
        metadata['elapsed']=round(self.elapsed(job),2) if job else 0
        saved_at=datetime.now(timezone.utc).isoformat()
        try:
            save_progress(self.progress_path,dict(fingerprint=self.input_key,revision=self.revision,best=self.best,
                level=self.level,custom_cursor=self.custom_cursor,job=metadata,saved_at=saved_at,
                review=dict(base=self.review.base, moves=self.review.moves) if self.review else None))
            self.saved_at=saved_at;self.last_save=time.monotonic();self.save_message='Best completed result saved on this PC.'
        except (OSError,ValueError,TypeError):
            self.save_message='Could not save search progress. Keep the planner open to review the in-memory result.'

    def status(self):
        with self.live.lock:
            state=self.live.state();self._sync(state);job=self.job
            if job and job['status']=='running' and time.monotonic()-self.last_save>=30:self.persist()
            elapsed=round(self.elapsed(job),2) if job else 0
            result=dict(status=job['status'] if job else 'idle',mode=job.get('mode','quick') if job else 'quick',
                level=self.level,next_budget=self.budgets[self.level] if self.level<len(self.budgets) else None,
                job_id=job['id'] if job else None,elapsed=elapsed,remaining=max(0,round(job['budget']-elapsed,2)) if job else 0,
                budget=job['budget'] if job else None,width=job.get('width') if job else None,completed_passes=job.get('completed',0) if job else 0,
                last_improvement=job.get('last_improvement') if job else None,custom_cursor=self.custom_cursor,max_width=MAX_WIDTH,
                saved_at=self.saved_at,save_message=self.save_message,
                message=job.get('message','') if job else '',revision=state['revision'])
            result.update(review_id=self.review_id, newer_proposal=False, swaps=[], kept_count=0,
                          best_activity_count=(self.best or {}).get('activity_count', 0))
            if self.best and state['schedule']:
                review = self.review or ProposalReview(self.best)
                result['comparison'] = compare(state['schedule'], review.candidate, state['events'])
                if result['comparison']['better']:
                    if self.catalog_candidate is not review.candidate:
                        self.catalog_options = catalog_alternatives(state,review.candidate)
                        self.catalog_candidate = review.candidate
                    result['alternatives'] = self.catalog_options
                    result['swaps'] = review.options(state,self.catalog_options)
                    result['kept_count'] = len(review.kept)
                    result['newer_proposal'] = bool(improvement_reason(review.base,self.best,state['events']))
            return result

    def start(self,payload):
        with self.live.lock:
            is_custom='custom_seconds' in payload
            budget=custom_budget(payload['custom_seconds']) if is_custom else None
            state=self.live.state()
            if type(payload.get('revision')) is not int or payload['revision']!=state['revision']:raise ValueError('The plan changed. Reload before searching.')
            if not state['schedule'] or state['schedule_stale']:raise ValueError('Refresh the live schedule before improving it.')
            self._sync(state)
            if self.job and self.job['status']=='running':raise ValueError('A search is already running.')
            if is_custom:width=custom_pass(self.custom_cursor)[0]
            else:
                if self.level>=len(self.budgets):raise ValueError('Quick search budget reached. Try Custom Search; maximum not proven.')
                budget=self.budgets[self.level];width=(1024,2048,4096)[self.level];self.level+=1
            job=dict(id=str(uuid.uuid4()),cancel=threading.Event(),status='running',started=time.monotonic(),budget=budget,
                width=width,completed=0,mode='custom' if is_custom else 'quick',last_improvement=None)
            self.job=job;snapshot=copy.deepcopy(state);self.persist()
            threading.Thread(target=self._run,args=(job,snapshot),daemon=True).start()
            return self.status()

    def _run(self,job,state):
        deadline=job['started']+job['budget']
        check = search_check(job['cancel'], deadline)
        status='finished';message='Search completed within its budget. Maximum not proven.'
        pass_number=0
        try:
            while job['mode']=='custom' or pass_number<2:
                check()
                with self.live.lock:
                    if self.job is not job or job['cancel'].is_set():return
                    if job['mode']=='custom':width,seed=custom_pass(self.custom_cursor)
                    else:width,seed=(int(job['width']*.75) if pass_number==0 else job['width']),None
                    # Quick width is its target; custom width describes the current pass.
                    if job['mode']=='custom':job['width']=width
                candidate=self.calculator(state,max_states=width,check=check,exploration_seed=seed)
                with self.live.lock:
                    if self.job is not job or job['cancel'].is_set():return
                    job['completed']+=1;pass_number+=1
                    if job['mode']=='custom':self.custom_cursor+=1
                    better=compare(self.best,candidate,state['events'])['better']
                    if better:
                        if not self.review:
                            self.review_id = uuid.uuid4().hex
                        self.best=candidate;job['last_improvement']=round(time.monotonic()-job['started'],2)
                    if better or time.monotonic()-self.last_save>=30:self.persist()
                    if job['mode']=='custom' and candidate.get('search_diagnostics',{}).get('discarded')==0:
                        message='No search alternatives were pruned in the completed pass. Further width or seed changes add no exploration for these sampled times. Maximum not proven.'
                        break
        except TimeoutError:
            status='cancelled' if job['cancel'].is_set() else 'budget_reached'
            message='Search stopped; active schedule unchanged. Review the best completed result.' if status=='cancelled' else 'Search budget reached. Only completed passes were compared; maximum not proven.'
        except Exception as exc:
            status='error';message='Search failed; active schedule unchanged. '+str(exc)
        with self.live.lock:
            if self.job is job and job['status']=='running':
                job.update(status=status,message=message,elapsed=round(time.monotonic()-job['started'],2));self.persist()

    def cancel(self,payload):
        with self.live.lock:
            if self.job and payload.get('job_id')==self.job['id'] and self.job['status']=='running':
                self.job['cancel'].set();self.job.update(status='cancelled',message='Search stopped; active schedule unchanged. Review the best completed result.',elapsed=round(time.monotonic()-self.job['started'],2));self.persist()
            return self.status()

    def active_swap(self, schedule, events):
        # The active result changed, but its rank and all search inputs are the same.
        self.revision = schedule['revision']
        if not self.best or not improvement_reason(schedule,self.best,events):
            self.best = schedule
            self.review = None
        self.catalog_candidate = None
        self.review_id = uuid.uuid4().hex
        if self.job:
            self.persist()

    def swap(self, payload):
        with self.live.lock:
            state = self.live.state()
            self._sync(state)
            if (not self.job or payload.get('job_id') != self.job['id']
                    or payload.get('revision') != self.revision or payload.get('review_id') != self.review_id):
                raise ValueError('The proposal changed. Review the latest choices before continuing.')
            if payload.get('latest') is True:
                self.review = None
            else:
                review = self.review or ProposalReview(self.best)
                if not compare(state['schedule'], review.candidate, state['events'])['better']:
                    raise ValueError('There is no improved proposal to review.')
                review.choose(state, payload.get('from_id'), payload.get('to_id'))
                pinned = review.kept or bool(improvement_reason(review.base,self.best,state['events']))
                self.review = review if pinned else None
            self.review_id = uuid.uuid4().hex
            self.persist()
            return self.status()

    def apply(self,payload):
        with self.live.lock:
            state=self.live.state()
            if type(payload.get('revision')) is not int or payload['revision']!=state['revision'] or self.revision!=state['revision']:raise ValueError('The plan changed. Search again before applying.')
            if not self.job or payload.get('job_id')!=self.job['id'] or self.job['status']=='running':raise ValueError('Wait for the search result before applying.')
            if ('review_id' in payload or self.review) and payload.get('review_id') != self.review_id:
                raise ValueError('The proposal changed. Review the latest choices before applying.')
            reviewed = self.review.candidate if self.review else self.best
            if not reviewed or not compare(state['schedule'],reviewed,state['events'])['better']:raise ValueError('There is no better candidate to apply.')
            snapshot=self.live.snapshot();candidate=copy.deepcopy(reviewed)
            try:
                with self.live.store.connect() as db:
                    self.live.store._bump(db);candidate['revision']=state['revision']+1
                    db.execute("INSERT OR REPLACE INTO settings VALUES('schedule',?)",(json.dumps(candidate),))
            except Exception:
                self.live.restore(snapshot);raise
            self.live.history.append(('Apply Improved Schedule',snapshot));self.live.history=self.live.history[-100:]
            self.revision=candidate['revision']
            if not improvement_reason(candidate,self.best,state['events']):
                self.best=candidate
            self.review=None;self.review_id=uuid.uuid4().hex;self.persist()
            return self.live.state()
