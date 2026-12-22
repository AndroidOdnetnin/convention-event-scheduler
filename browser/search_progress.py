"""Atomic local candidate checkpoints, separate from the active plan and Undo."""
import hashlib,json,os
from session_limits import defaults as session_limit_defaults

VERSION = 1

def fingerprint(state):
    # Revision/Undo and the selected schedule can change without changing inputs.
    ignored={'revision','schedule','schedule_stale','undo_count','undo_label'}
    inputs={k:v for k,v in state.items() if k not in ignored}
    if inputs.get('session_limits')==session_limit_defaults():inputs.pop('session_limits')
    # Enabled is the ranking used by plans and searches saved before Checkpoint 29.
    if inputs.get('favor_guest_sessions') is True:
        inputs.pop('favor_guest_sessions')
    plan=state.get('schedule') or {}
    inputs['search_settings']=[VERSION,plan.get('gap_minutes',15),plan.get('avoid_repeats',True)]
    return hashlib.sha256(json.dumps(inputs,sort_keys=True,separators=(',',':')).encode()).hexdigest()

def save(path,value):
    temporary=path.with_suffix('.tmp')
    with temporary.open('w',encoding='utf-8') as stream:
        json.dump(dict(value,version=VERSION),stream,allow_nan=False)
        stream.flush();os.fsync(stream.fileno())
    os.replace(temporary,path)

def load(path):
    try:
        if path.stat().st_size>25*1024*1024:return None
        value=json.loads(path.read_text(encoding='utf-8'))
        return value if isinstance(value,dict) and value.get('version')==VERSION else None
    except (OSError,ValueError,UnicodeError):return None
