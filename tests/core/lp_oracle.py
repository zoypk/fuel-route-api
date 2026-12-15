"""Independent continuous linear-program oracle, test-only (not production).

Variables are gallons bought at each station. Constraints independently encode
arrival nonnegativity, departure capacity, and destination reachability. This
uses neither the greedy lookahead nor a discretized fuel grid.
"""
from scipy.optimize import linprog


def lp_optimum(distance, offers, initial=50, capacity=50, mpg=10):
    ordered = sorted([o for o in offers if 0 <= o.miles < distance], key=lambda o: o.miles)
    n = len(ordered)
    if not n:
        return 0.0 if float(distance) / float(mpg) <= float(initial) + 1e-10 else None
    constraints, limits = [], []
    for i, offer in enumerate(ordered):
        consumed = float(offer.miles) / float(mpg)
        # Arrival before purchase i: initial + sum(previous purchases) >= consumed.
        constraints.append([-1.0 if j < i else 0.0 for j in range(n)])
        limits.append(float(initial) - consumed)
        # Departure after purchase i must fit in the tank.
        constraints.append([1.0 if j <= i else 0.0 for j in range(n)])
        limits.append(float(capacity) - float(initial) + consumed)
    constraints.append([-1.0] * n)
    limits.append(float(initial) - float(distance) / float(mpg))
    result = linprog([float(o.station.price) for o in ordered],
                     A_ub=constraints, b_ub=limits, bounds=(0, None), method="highs")
    if result.status == 2:
        return None
    if not result.success:
        raise AssertionError(f"Independent LP failed: {result.message}")
    return float(result.fun)
