"""Independent validation of a published matching result."""

from itertools import combinations


def check(groups, candidates, params):
    users = {u["id"]: u for u in candidates}
    used = set()
    errors = []
    for group in groups:
        ids = group["members"]
        if len(set(ids)) != len(ids) or set(ids) & used:
            errors.append("duplicate participant")
        used.update(ids)
        if any(i not in users for i in ids):
            errors.append("unknown participant")
            continue
        members = [users[i] for i in ids]
        if len(ids) != 2 and not params["group_min"] <= len(ids) <= params["group_max"]:
            errors.append("size")
        if not members or not set.intersection(*(set(u["districts"]) for u in members)):
            errors.append("district")
        for a, b in combinations(members, 2):
            if any(a[k] != b[k] for k in ("goal", "budget", "activity")):
                errors.append("bucket")
            if abs(a["age"] - b["age"]) > params["age_spread"]:
                errors.append("age")
            if b["id"] in a.get("excluded", []) or a["id"] in b.get("excluded", []):
                errors.append("safety")
            if len(ids) == 2 and (
                a["goal"] == "networking"
                or a["preferred_gender"] not in ("any", b["gender"])
                or b["preferred_gender"] not in ("any", a["gender"])
            ):
                errors.append("duo preference")
        if any(abs(u["size"] - len(ids)) > 1 for u in members):
            errors.append("size preference")
    return errors
