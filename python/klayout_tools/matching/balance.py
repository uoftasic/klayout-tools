"""One row of units in which gradients cancel, and what a gradient leaves of a string's ratios (MAT-7).

Groups whose centres coincide don't see a linear gradient along the row. Two groups can share a centre and still differ
under a gradient that bows, highest in the middle or at the ends, as stress and heat do: BBABBABB has its A units nearer
the middle than its B units. ``order`` also brings the groups' mean squared distance from the middle together
(BABBBBAB), which cancels that as well, as far as the counts allow.
"""

from functools import lru_cache
from math import factorial

SMALL = 50000           # orders tried one by one; above it the best exchanges are followed


def moments(row):
    """{letter: (mean place from the middle, mean squared place)} of ``row``, in half units."""
    last = len(row) - 1
    sums = {}
    for i, letter in enumerate(row):
        x = 2 * i - last
        n, a, b = sums.get(letter, (0, 0, 0))
        sums[letter] = (n + 1, a + x, b + x * x)
    return {letter: (a / n, b / n) for letter, (n, a, b) in sums.items()}


def score(row):
    """What ``order`` makes small, in this order: the centres' distances, the difference in spread, the clumps."""
    got = list(moments(row).values())
    mean = sum(b for _, b in got) / len(got)
    runs, length = 0, 0
    for i, letter in enumerate(row):
        length = length + 1 if i and row[i - 1] == letter else 1
        runs += length
    return (round(sum(a * a for a, _ in got), 9), round(sum((b - mean) ** 2 for _, b in got), 9), runs)


def _orders(left):
    """Every different order of the units ``left`` {letter: count}."""
    if not any(left.values()):
        yield ""
        return
    for letter in sorted(left):
        if left[letter]:
            left[letter] -= 1
            for rest in _orders(left):
                yield letter + rest
            left[letter] += 1


def _exchanges(row):
    """Pairs of exchanges that keep every centre: A at i with B d places on, and another A with a B d places back."""
    n = len(row)
    for d in range(1, n):
        there = {}
        for i in range(n - d):
            if row[i] != row[i + d]:
                there.setdefault((row[i], row[i + d]), []).append(i)
        for (a, b), places in there.items():
            for i in places:
                for k in there.get((b, a), ()) if a < b else ():
                    if i + d != k and k + d != i:
                        yield i, i + d, k, k + d


@lru_cache(maxsize=64)
def order(counts, start):
    """The row for ``counts`` ((letter, units), ...); ``start``: an order whose centres are as close as they get."""
    n = sum(c for _, c in counts)
    ways = factorial(n)
    for _, c in counts:
        ways //= factorial(c)
    if ways <= SMALL:
        return min(_orders(dict(counts)), key=lambda row: (score(row), row))
    best, row = score(start), start
    for _ in range(n):
        found = None
        spread = {letter: (sum(1 for x in row if x == letter), b) for letter, (_, b) in moments(row).items()}
        mean = sum(b for _, b in spread.values()) / len(spread)
        for i, j, k, m in _exchanges(row):
            a, b = row[i], row[j]
            # A moves d on at i and d back at m, B the other way: the squares change by 4 d (i - k) twice over
            change = 8 * (j - i) * (i - k)
            (na, sa), (nb, sb) = spread[a], spread[b]
            gain = ((sa + change / na - mean) ** 2 + (sb - change / nb - mean) ** 2
                    - (sa - mean) ** 2 - (sb - mean) ** 2)
            if found is None or gain < found[0] - 1e-9:
                found = (gain, i, j, k, m)
        if found is None or found[0] > -1e-9:
            break
        new = list(row)
        for p, q in (found[1:3], found[3:5]):
            new[p], new[q] = new[q], new[p]
        if score(new)[:2] >= best[:2]:
            break
        row, best = "".join(new), score(new)
    return row


def fold_back(n):
    """Places of ``n`` units in string order when the string goes to the far end of the row and back: 0, n-1, 1, n-2, ..."""
    out = []
    for i in range((n + 1) // 2):
        out += [i] if i == n - 1 - i else [i, n - 1 - i]
    return out


def left_over(columns, strings):
    """(linear, bowed): the largest error, in percent, that a gradient of 1 % across the row leaves. ``columns``: each
    unit's place in the row, by string and segment as in ``strings`` [[units per segment]]. One string: of a tap, in percent
    of the whole string. Several: of a string's ratio to the first."""
    last = max(max(columns), 1)
    out = []
    for shape in (lambda x: x - 0.5, lambda x: (2 * x - 1) ** 2):
        values = iter([1 + 0.01 * shape(c / last) for c in columns])
        sums = [[sum(next(values) for _ in range(n)) for n in segments] for segments in strings]
        if len(strings) > 1:
            means = [sum(s) / sum(n) for s, n in zip(sums, strings)]
            out.append(100 * max(abs(m / means[0] - 1) for m in means))
            continue
        total, units, at, ideal, worst = sum(sums[0]), sum(strings[0]), 0, 0, 0
        for value, n in zip(sums[0], strings[0]):
            at, ideal = at + value, ideal + n
            worst = max(worst, abs(at / total - ideal / units))
        out.append(100 * worst)
    return tuple(out)
