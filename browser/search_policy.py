"""Bounded exploration policy; more time buys new passes, not unlimited width."""
MAX_WIDTH = 8192
MAX_SECONDS = 24 * 60 * 60

def custom_budget(value):
    if type(value) is not int or not 1 <= value <= MAX_SECONDS:
        raise ValueError('Enter a custom search duration from 1 second to 24 hours.')
    return value

def custom_pass(index):
    if index < 5:
        return (512 * 2 ** index, None)
    return ((1024, 2048, 4096, MAX_WIDTH)[(index - 5) % 4], index - 4)


def retain(buckets,limit,rng):
    from collections import deque
    pending=deque(iter(bucket) for bucket in buckets);balanced=[]
    while pending:
        iterator=pending.popleft()
        try:balanced.append(next(iterator));pending.append(iterator)
        except StopIteration:pass
    if rng is None:return balanced[:limit]
    elite=min(len(balanced),max(1,limit//2))
    return balanced[:elite]+rng.sample(balanced[elite:],min(limit-elite,len(balanced)-elite))
