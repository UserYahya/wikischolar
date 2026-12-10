"""Question sets: the same questions, printed in a different order for each set.

An *order* is a list of question indexes (0-based, in the order of the uploaded file):
`order[p]` is the uploaded question printed at place p + 1 of that set. Every paper stores one
order for each of the four possible sets. They are made once, when the questions are first
uploaded, and carried unchanged to every later version of the paper, so correcting a typo or the
key never moves a question on a set that may already be printed.

Marking never guesses the set: a sheet is marked only once its set is known (one clear bubble, or
a person's decision), and its answers are put back into the uploaded order before they meet the key.

No Django imports: this file is also used by a migration and by tests.
"""
import math
import secrets

MAX_SETS = 4
# A sheet "fits another set far better" when that set gives this many more right answers than the
# set marked on the sheet: MISFIT_SD standard deviations of the difference two unrelated keys
# give by chance, and never fewer than MISFIT_MIN.
MISFIT_SD = 2.5
MISFIT_MIN = 5


def is_order(order, n):
    return isinstance(order, list) and len(order) == n and sorted(order) == list(range(n))


def valid(orders, n):
    """True when `orders` holds one order of n questions for each possible set."""
    return isinstance(orders, list) and len(orders) == MAX_SETS and all(is_order(o, n) for o in orders)


def make_orders(n, rng=None):
    """Four orders of n questions. No question sits at the same place in two sets, so neighbours
    with different sets never share a question number."""
    if n < MAX_SETS:
        raise ValueError(f"at least {MAX_SETS} questions are needed to make sets")
    rng = rng or secrets.SystemRandom()
    for _ in range(40):
        orders = []
        for _set in range(MAX_SETS):
            for _try in range(400):
                order = list(range(n))
                rng.shuffle(order)
                if all(a != b for other in orders for a, b in zip(other, order)):
                    orders.append(order)
                    break
            else:
                break
        if len(orders) == MAX_SETS:
            return orders
    base = list(range(n))  # practically never reached: turns of one shuffle never share a place
    rng.shuffle(base)
    return [base[k:] + base[:k] for k in rng.sample(range(n), MAX_SETS)]


def to_master(answers, order):
    """Answers as marked on a sheet of one set (by place) -> the same answers in the uploaded order."""
    n = len(order)
    if not is_order(order, n) or len(answers) != n:
        raise ValueError("the answers and the set's question order do not match")
    out = [None] * n
    for place, question in enumerate(order):
        out[question] = answers[place]
    return out


def set_key(key, order):
    """The correct option at each place of one set."""
    if not is_order(order, len(key)):
        raise ValueError("the key and the set's question order do not match")
    return [key[question] for question in order]


def fit(answers, key, orders, count):
    """How many of a sheet's answers are right when it is read as each of the first `count` sets."""
    out = []
    for order in orders[:count]:
        placed = set_key(key, order)
        out.append(sum(1 for a, k in zip(answers, placed) if isinstance(a, int) and a >= 0 and a == k))
    return out


def margin(answered):
    """How many more right answers another set must give before a sheet is doubted."""
    return max(MISFIT_MIN, math.ceil(MISFIT_SD * math.sqrt(0.375 * answered)))


def answered(answers):
    return sum(1 for a in answers if isinstance(a, int) and a >= 0)


def better_set(answers, key, orders, count, marked):
    """The index of a set that fits these answers far better than the set marked on the sheet,
    or None. Used only to ask a person: nothing is ever changed on the strength of this."""
    scores = fit(answers, key, orders, count)
    if not 0 <= marked < len(scores):
        return None
    need = margin(answered(answers))
    best = max((i for i in range(len(scores)) if i != marked), key=lambda i: scores[i], default=None)
    if best is not None and scores[best] - scores[marked] >= need:
        return best
    return None


def clear_set(answers, key, orders, count):
    """The one set that fits far better than every other set, or None when the answers do not say."""
    scores = fit(answers, key, orders, count)
    if len(scores) < 2:
        return None
    ranked = sorted(range(len(scores)), key=lambda i: -scores[i])
    if scores[ranked[0]] - scores[ranked[1]] >= margin(answered(answers)):
        return ranked[0]
    return None
