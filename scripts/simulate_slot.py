import argparse
import random

from matching.engine import match

P = dict(group_min=3, group_max=6, age_spread=7, interest_weight=0.6)


def simulate(n, seed):
    rng = random.Random(seed)
    users = [
        dict(
            id=i,
            goal="friends",
            budget=2,
            activity="Ужин",
            age=rng.randint(20, 27),
            size=rng.randint(2, 6),
            gender=rng.choice(["m", "f"]),
            preferred_gender="any",
            districts=["north"],
            interests=rng.sample(["a", "b", "c", "d", "e"], 3),
        )
        for i in range(n)
    ]
    result = match(users, P)
    return result, sum(len(t["members"]) for t in result["tables"]) / max(1, n)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--users", type=int, default=60)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--range", action="store_true")
    a = p.parse_args()
    result, fill = simulate(a.users, a.seed)
    print(result)
    print("Fill rate:", fill)
    if a.range:
        for n in range(10, 101, 10):
            result, fill = simulate(n, a.seed)
            print(n, len(result["tables"]), len(result["standby"]), round(fill, 3))


if __name__ == "__main__":
    main()
