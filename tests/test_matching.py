from matching.engine import match, score, valid

P = dict(group_min=3, group_max=6, age_spread=7, interest_weight=0.6)


def user(i, size=3):
    return dict(
        id=i,
        goal="friends",
        budget=2,
        activity="dinner",
        age=23,
        size=size,
        gender="m" if i % 2 else "f",
        preferred_gender="any",
        districts=["north"],
        interests=["a", "b", "c"],
    )


def test_demo():
    users = [user(i, 3 if i < 6 else 2) for i in range(10)]
    result = match(users, P)
    assert sorted(len(t["members"]) for t in result["tables"]) == [2, 2, 3, 3]
    assert not result["standby"]
    assert all(valid([users[i] for i in t["members"]], P) for t in result["tables"])


def test_block():
    a, b = user(0, 2), user(1, 2)
    a["excluded"] = [1]
    assert not match([a, b], P)["tables"]


def test_constraints():
    a, b = user(0, 2), user(1, 2)
    assert valid([a, b], P)
    assert score([a, b], P) == 1
    for key, value in [
        ("age", 50),
        ("districts", ["west"]),
        ("budget", 3),
        ("goal", "dating"),
        ("activity", "games"),
        ("preferred_gender", "m"),
    ]:
        assert not valid([a, dict(b, **{key: value})], P)


def test_random_constraints():
    import random

    for seed in range(25):
        rng = random.Random(seed)
        users = [
            dict(
                user(i, rng.randrange(2, 7)),
                age=rng.randrange(18, 45),
                districts=rng.sample(["north", "west", "south"], rng.randrange(1, 4)),
                excluded=rng.sample(range(35), 3),
            )
            for i in range(35)
        ]
        result = match(users, P)
        ids = [i for t in result["tables"] for i in t["members"]]
        assert len(ids) == len(set(ids))
        assert set(ids) | {x["id"] for x in result["standby"]} == set(range(35))
        assert all(valid([users[i] for i in t["members"]], P) for t in result["tables"])
        assert result == match(users, P)


def test_duo_maximum_cardinality():
    users = [user(i, 2) for i in range(4)]
    users[0]["excluded"] = [3]
    users[1]["excluded"] = [2]
    users[2]["excluded"] = [3]
    result = match(users, P)
    assert sorted(t["members"] for t in result["tables"]) == [[0, 2], [1, 3]]


def test_200_candidates():
    import time

    users = [user(i, 3 + i % 4) for i in range(200)]
    start = time.monotonic()
    result = match(users, P)
    assert time.monotonic() - start < 5
    assert len(result["standby"]) < 10


def test_independent_checker():
    from matching.constraints import check

    users = [user(i, 2) for i in range(4)]
    assert not check([{"members": [0, 1]}, {"members": [2, 3]}], users, P)
    assert "duplicate participant" in check([{"members": [0, 0]}], users, P)
    assert "unknown participant" in check([{"members": [0, 99]}], users, P)
    assert "size" in check([{"members": [0]}], users, P)
    users[1].update(
        age=90,
        districts=["west"],
        goal="networking",
        excluded=[0],
        size=6,
        preferred_gender="m",
    )
    errors = check([{"members": [0, 1]}], users, P)
    assert {
        "district",
        "bucket",
        "age",
        "safety",
        "duo preference",
        "size preference",
    } <= set(errors)
