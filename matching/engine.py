"""Deterministic matching with weighted duo graph and bounded local search."""

from itertools import combinations

import networkx as nx


def pair(a, b, params):
    return (
        all(a[k] == b[k] for k in ("goal", "budget", "activity"))
        and abs(a["age"] - b["age"]) <= params["age_spread"]
        and b["id"] not in a.get("excluded", [])
        and a["id"] not in b.get("excluded", [])
    )


def districts(group):
    return set.intersection(*(set(a["districts"]) for a in group)) if group else set()


def valid(group, params):
    n = len(group)
    if n != 2 and not params["group_min"] <= n <= params["group_max"]:
        return False
    if not districts(group) or len({a["id"] for a in group}) != n:
        return False
    if not all(pair(a, b, params) for a, b in combinations(group, 2)):
        return False
    if not all(abs(a["size"] - n) <= 1 for a in group):
        return False
    return n != 2 or (
        group[0]["goal"] != "networking"
        and all(
            a["preferred_gender"] in ("any", b["gender"])
            for a, b in (group, group[::-1])
        )
    )


def score(group, params):
    values = []
    for a, b in combinations(group, 2):
        x, y = set(a["interests"]), set(b["interests"])
        values.append(
            params["interest_weight"] * len(x & y) / max(1, len(x | y))
            + (1 - params["interest_weight"])
            * max(0, 1 - abs(a["age"] - b["age"]) / 15)
        )
    return sum(values) / max(1, len(values))


def objective(group, p):
    balance = 0
    if len(group) >= 3 and group[0]["goal"] in ("friends", "dating"):
        balance = (
            min(
                sum(x["gender"] == "m" for x in group),
                sum(x["gender"] == "f" for x in group),
            )
            * 0.1
        )
    return (
        len(group) * score(group, p)
        + p.get("priority_bonus", 0.3) * sum(x.get("priority", False) for x in group)
        + balance
    )


def match(candidates, params):
    pool = sorted(candidates, key=lambda x: (not x.get("priority", False), x["id"]))
    lookup = {x["id"]: x for x in pool}
    groups = []
    graph = nx.Graph()
    # Reserve the duo graph for people explicitly preferring two; size 3 may join fallback duos.
    for a, b in combinations(pool, 2):
        if a["size"] == b["size"] == 2 and valid([a, b], params):
            graph.add_edge(a["id"], b["id"], weight=objective([a, b], params))
    for a, b in sorted(
        tuple(sorted(t)) for t in nx.max_weight_matching(graph, maxcardinality=True)
    ):
        groups.append([lookup[a], lookup[b]])
    used = {u["id"] for g in groups for u in g}
    pool = [u for u in pool if u["id"] not in used]
    standby = []
    while pool:
        a = pool.pop(0)
        best = None
        for n in sorted(
            range(2, params["group_max"] + 1),
            key=lambda n: (abs(n - a["size"]), abs(n - params.get("group_target", 5))),
        ):
            if abs(a["size"] - n) > 1:
                continue
            compatible = [
                b for b in pool if pair(a, b, params) and abs(b["size"] - n) <= 1
            ]
            group = [a]
            while compatible and len(group) < n:
                compatible.sort(
                    key=lambda b: (-objective(group + [b], params), b["id"])
                )
                b = compatible.pop(0)
                trial = group + [b]
                if all(
                    pair(x, y, params) for x, y in combinations(trial, 2)
                ) and districts(trial):
                    group = trial
            if len(group) == n and valid(group, params):
                best = group
                break
        if best:
            ids = {x["id"] for x in best}
            pool = [x for x in pool if x["id"] not in ids]
            groups.append(best)
        else:
            standby.append(a)
    # Bounded deterministic swaps and moves, including standby replacements.
    attempts = 0
    for i, j in combinations(range(len(groups)), 2):
        if attempts >= 2000:
            break
        a, b = groups[i], groups[j]
        baseline = objective(a, params) + objective(b, params)
        for x, y in ((x, y) for x in range(len(a)) for y in range(len(b))):
            attempts += 1
            if attempts > 2000:
                break
            aa, bb = a.copy(), b.copy()
            aa[x], bb[y] = bb[y], aa[x]
            if (
                valid(aa, params)
                and valid(bb, params)
                and objective(aa, params) + objective(bb, params) > baseline + 1e-9
            ):
                groups[i], groups[j] = aa, bb
                break
    for u in standby[:]:
        for g in groups:
            if len(g) >= 3 and valid(g + [u], params):
                g.append(u)
                standby.remove(u)
                break
    tables = []
    for g in groups:
        a = g[0]
        tables.append(
            dict(
                members=sorted(x["id"] for x in g),
                score=round(score(g, params), 3),
                district=sorted(districts(g))[0],
                budget=a["budget"],
                activity=a["activity"],
                goal=a["goal"],
            )
        )
    return {
        "tables": tables,
        "standby": [
            {"id": a["id"], "reason": "Нет совместимой компании"} for a in standby
        ],
    }
