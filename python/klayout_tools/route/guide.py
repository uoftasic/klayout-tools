"""The distance to the goal round the obstacles, on a coarse grid, for the router's long searches (RTE-6).

A* expands every node that looks as near as the path it ends up with. Its plain estimate, the distance without obstacles,
is good next door and poor across a cell: behind a wide obstacle it sends the search into every pocket. ``coarse`` looks at
blocks of ``BLOCK`` x ``BLOCK`` nodes instead. A wire gets from one block to the next wherever any pair of their nodes
lets it, so a goal that cannot be reached from block to block cannot be reached at all.

The distances come from sweeps over whole rows and columns (numpy) until nothing changes.
"""

import numpy as np

BLOCK = 4
FAR = 1 << 40               # no way
SWEEPS = 400                # a way with more turns than this: no estimate


def _blocks(mask, n):
    """``mask`` (z, y, x) by blocks: whether any of a block's nodes is set."""
    nz, ny, nx = mask.shape
    out = np.zeros((nz, -(-ny // n) * n, -(-nx // n) * n), bool)
    out[:, :ny, :nx] = mask
    return out.reshape(nz, out.shape[1] // n, n, out.shape[2] // n, n).any(axis=(2, 4))


def _steps(free, easy, cost, crowd, axis, n):
    """The cost of a step between neighbouring blocks along ``axis`` (1: y, 2: x): ``n`` nodes' worth, ``crowd`` a node more
    where no easy pair of nodes joins them, and FAR where none does."""
    def joins(mask):
        pairs = np.zeros(mask.shape, bool)
        first, second = [slice(None)] * 3, [slice(None)] * 3
        first[axis], second[axis] = slice(n - 1, -1, n), slice(n, None, n)
        both = mask[tuple(first)] & mask[tuple(second)]
        at = [slice(None)] * 3
        at[axis] = slice(n - 1, -1, n)
        pairs[tuple(at)] = both
        blocks = _blocks(pairs, n)
        keep = [slice(None)] * 3
        keep[axis] = slice(0, blocks.shape[axis] - 1)
        return blocks[tuple(keep)]
    each = np.asarray(cost, np.int64)[:, None, None] * n
    return np.where(joins(easy), each, np.where(joins(free), each + crowd * n, FAR))


def _sweep(dist, steps, axis):
    """Distances along every row (or column) at once, both ways: the least of each node's own and its neighbours' plus
    the steps between."""
    to = np.zeros(dist.shape, np.int64)                      # the cost from the row's start to each block
    at = [slice(None)] * 3
    at[axis] = slice(1, None)
    to[tuple(at)] = np.cumsum(steps, axis=axis)
    forward = np.minimum.accumulate(dist - to, axis=axis) + to
    back = np.flip(np.minimum.accumulate(np.flip(dist + to, axis), axis=axis), axis) - to
    return np.minimum(np.minimum(forward, back), FAR)


def coarse(wire, via, goal, cx, cy, via_cost, near=None, crowd=0, thin_vias=None):
    """The cost to ``goal`` from every block, an int64 array (z, y, x) of blocks with FAR where there is no way; None when
    it takes too many sweeps. The arguments are ``Router._search``'s: ``wire`` and ``via`` are the forbidden nodes."""
    free = ~wire
    easy = free if near is None else free & ~near
    dist = np.where(_blocks(goal & free, BLOCK), np.int64(0), np.int64(FAR))
    along_y, along_x = (_steps(free, easy, cost, crowd, axis, BLOCK) for cost, axis in ((cy, 1), (cx, 2)))
    change = None
    if wire.shape[0] > 1:
        fits = ~via & free[:-1] & free[1:]
        full = fits if thin_vias is None else fits & ~thin_vias
        change = np.where(_blocks(full, BLOCK), via_cost, np.where(_blocks(fits, BLOCK), 2 * via_cost, FAR))
    for _ in range(SWEEPS):
        new = _sweep(_sweep(dist, along_x, 2), along_y, 1)
        if change is not None:
            for z in range(len(change)):
                new[z + 1] = np.minimum(new[z + 1], new[z] + change[z])
            for z in range(len(change) - 1, -1, -1):
                new[z] = np.minimum(new[z], new[z + 1] + change[z])
        if (new == dist).all():
            return dist
        dist = new
    return None


def spread(dist, shape):
    """The blocks' distances given to each of their nodes: an array of ``shape``."""
    return np.repeat(np.repeat(dist, BLOCK, axis=1), BLOCK, axis=2)[:, :shape[1], :shape[2]]
