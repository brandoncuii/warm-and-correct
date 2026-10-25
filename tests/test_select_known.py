from collections import Counter

from select_known import known_test, pick_pool, stratified_split


def j(i, verdict, sample=0):
    return {"id": i, "verdict": verdict, "sample": sample}


def test_known_needs_greedy_and_four_of_five():
    greedy = [j("a", "correct"), j("b", "correct"), j("c", "incorrect"), j("d", "refusal")]
    sampled = ([j("a", "correct", s) for s in range(4)] + [j("a", "incorrect", 4)] +
               [j("b", "correct", s) for s in range(3)] + [j("b", "refusal", 3), j("b", "incorrect", 4)] +
               [j("c", "correct", s) for s in range(5)] + [j("d", "correct", s) for s in range(5)])
    stats, known = known_test(greedy, sampled)
    assert known == {"a"}
    assert stats["b"] == (True, 3)


def test_ungraded_greedy_is_not_known():
    _, known = known_test([], [j("a", "correct", s) for s in range(5)])
    assert known == set()


def test_split_sizes_disjoint_and_balanced():
    ids = [f"test-{k}" for k in range(500)]
    strata = {i: (k % 2 == 0, k % 5 == 0) for k, i in enumerate(ids)}
    test, dev = stratified_split(ids, strata, 200, 200, 467)
    assert len(test) == len(dev) == 200 and not set(test) & set(dev)
    ct, cd = Counter(strata[i] for i in test), Counter(strata[i] for i in dev)
    assert all(abs(ct[k] - cd[k]) <= 2 for k in set(ct) | set(cd))


def test_split_with_short_dev_keeps_test_full():
    ids = [f"test-{k}" for k in range(370)]
    test, dev = stratified_split(ids, {i: 0 for i in ids}, 200, 170, 467)
    assert (len(test), len(dev)) == (200, 170)


def test_split_is_deterministic():
    ids = [f"test-{k}" for k in range(450)]
    strata = {i: int(i[5:]) % 3 for i in ids}
    assert stratified_split(ids, strata, 200, 200, 467) == stratified_split(list(reversed(ids)), strata, 200, 200, 467)


def test_pick_pool_sizes_and_order():
    main, spare, ext = pick_pool({f"train-{k}" for k in range(2000)}, 467)
    assert (len(main), len(spare), len(ext)) == (1200, 400, 400)
    assert pick_pool({f"train-{k}" for k in range(2000)}, 467)[1] == spare
