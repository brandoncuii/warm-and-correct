from split_train_pool import split


def rows(n):
    return [{"id": f"train-{i}"} for i in range(n)]


def test_disjoint_complete_and_sized():
    backup, batches = split(rows(6990), 467)
    ids = [r["id"] for r in backup] + [r["id"] for b in batches for r in b]
    assert len(ids) == len(set(ids)) == 6990
    assert len(backup) == 1000
    assert [len(b) for b in batches] == [2500, 1000, 1000, 1000, 490]


def test_order_independent_of_input_order():
    a = split(rows(4000), 467)
    b = split(list(reversed(rows(4000))), 467)
    assert a == b
