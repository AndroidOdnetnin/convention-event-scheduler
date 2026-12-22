"""Independent plan databases and explicitly plan-bound requests."""
import copy,json,os,re,sqlite3,threading,uuid
from contextlib import closing
from live import LiveSession
from plan_defaults import clear_personal_choices

class PlanLibrary:
    def __init__(self,original):
        self.original=original;self.store_type=type(original);self.root=original.path.parent
        self.registry_path=self.root/'plans.json';self.lock=threading.RLock();self.sessions={'original':LiveSession(original)}
        if self.registry_path.exists():
            try:
                self.registry=json.loads(self.registry_path.read_text(encoding='utf-8'))
                r=self.registry
                if r.get('version')!=1 or not isinstance(r.get('plans'),dict) or 'original' not in r['plans'] or r.get('current') not in r['plans']:raise ValueError()
                for id,entry in r['plans'].items():
                    if id!='original' and not re.fullmatch('[a-f0-9]{32}',id):raise ValueError()
                    if not isinstance(entry,dict) or not isinstance(entry.get('name'),str) or not entry['name'].strip():raise ValueError()
            except (ValueError,TypeError,AttributeError):raise ValueError('Could not read the saved plan list. Restore plans.json from backup; existing databases were not changed.')
        else:
            edition=original.state()['edition']
            name='My Midwinter 2027 Plan' if edition=='midwinter-gaming-convention-2027' else 'My Convention Plan'
            self.registry=dict(version=1,current='original',plans={'original':{'name':name}});self._save(self.registry)

    def _save(self,registry):
        temporary=self.registry_path.with_suffix('.tmp')
        with temporary.open('w',encoding='utf-8') as stream:
            json.dump(registry,stream);stream.flush();os.fsync(stream.fileno())
        os.replace(temporary,self.registry_path)
        self.registry=registry

    def _name(self,name,except_id=None):
        if not isinstance(name,str) or not 1<=len(name.strip())<=100:raise ValueError('Enter a plan name of 1–100 characters.')
        name=name.strip()
        if any(p['name'].casefold()==name.casefold() for id,p in self.registry['plans'].items() if id!=except_id):raise ValueError('Another plan already uses that name.')
        return name

    def session(self,id):
        if not isinstance(id,str) or id not in self.registry['plans']:raise ValueError('Unknown or missing plan. Reload and choose a saved plan.')
        if id not in self.sessions:
            path=self.root/'plans'/id/'prototype.db'
            if not path.is_file():raise ValueError('This plan database is missing. Restore its folder from backup.')
            self.sessions[id]=LiveSession(self.store_type(path))
        return self.sessions[id]

    def decorate(self,result,id):
        alternatives = self.session(id).alternatives(result)
        return dict(result,alternatives=alternatives,plan_id=id,plan_name=self.registry['plans'][id]['name'],
            plans=[dict(id=key,name=value['name']) for key,value in self.registry['plans'].items()])

    def state(self,id=None):
        with self.lock:
            id=self.registry['current'] if id is None else id
            return self.decorate(self.session(id).state(),id)

    def search_status(self,id):
        with self.lock:return dict(self.session(id).improvement.status(),plan_id=id)

    def _stop(self,session):
        with session.lock:
            job=session.improvement.job
            if job and job['status']=='running':session.improvement.cancel({'job_id':job['id']})

    def command(self,action,payload):
        if action == "import-api":
            plan_id = payload.get("plan_id")
            with self.lock:
                session = self.session(plan_id)
            result = session.change(action, payload)
            with self.lock:
                return self.decorate(result, plan_id)
        with self.lock:
            id=payload.get('plan_id');session=self.session(id)
            if action=='plan-switch':
                target=payload.get('target');self.session(target)
                if id!=target:self._stop(session)
                registry=copy.deepcopy(self.registry);registry['current']=target;self._save(registry)
                return self.state(target)
            if action=='plan-rename':
                name=self._name(payload.get('name'),id);registry=copy.deepcopy(self.registry)
                registry['plans'][id]['name']=name;self._save(registry);return self.state(id)
            if action=='plan-create':
                name=self._name(payload.get('name'));mode=payload.get('mode')
                if mode not in ('new','duplicate'):raise ValueError('Choose New Plan or Duplicate Plan.')
                with session.lock:
                    before=session.state()
                    if type(payload.get('revision')) is not int or payload['revision']!=before['revision']:raise ValueError('The source plan changed. Reload before copying it.')
                    new_id=uuid.uuid4().hex;path=self.root/'plans'/new_id/'prototype.db';path.parent.mkdir(parents=True)
                    with session.store.connect() as src,closing(sqlite3.connect(path)) as dst:src.backup(dst)
                    store=self.store_type(path)
                    if mode=='new':
                        clear_personal_choices(store)
                        if before['events']:store.generate_schedule(15,True)
                    registry=copy.deepcopy(self.registry);registry['plans'][new_id]={'name':name};registry['current']=new_id
                    # Publish only after the complete, independent plan is usable.
                    self._save(registry);self.sessions[new_id]=LiveSession(store);self._stop(session)
                    return self.state(new_id)
            if action in ('improve-start','improve-cancel','improve-swap','improve-apply'):
                method={'improve-start':session.improvement.start,'improve-cancel':session.improvement.cancel,'improve-swap':session.improvement.swap,'improve-apply':session.improvement.apply}[action]
                result=method(payload)
                return self.decorate(result,id) if action=='improve-apply' else dict(result,plan_id=id)
            return self.decorate(session.change(action,payload),id)
