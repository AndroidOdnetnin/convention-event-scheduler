"""Transition padding in seconds; custom visit buffers replace the default."""
def padding(a,b,default_minutes):
    if a.get('meal') or b.get('meal'): return 0
    custom=[e['gap_minutes'] for e in (a,b) if e.get('visit') and e.get('gap_minutes') is not None]
    return (max(custom) if custom else default_minutes)*60
