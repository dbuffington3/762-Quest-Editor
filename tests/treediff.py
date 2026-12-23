"""Node-by-node comparison of an original and a rebuilt quest module."""
def sig(n):
    if n is None: return None
    return (n.op, getattr(n, 'has_val', None), getattr(n, 'val', None), getattr(n, 'name', None),
            tuple(sig(c) for c in n.children))

def diff(a, b, path=()):
    """Yield (path, old, new) at the highest places where the two trees differ."""
    if sig(a) == sig(b): return
    if (a is None or b is None or a.op != b.op or len(a.children) != len(b.children)
            or (a.val, a.name) != (b.val, b.name)):
        yield path, a, b
        return
    for i, (x, y) in enumerate(zip(a.children, b.children)):
        yield from diff(x, y, path + (i,))
