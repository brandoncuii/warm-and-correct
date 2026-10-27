from split_m1 import split_sizes


def test_sizes_match_graham_numbers():
    assert split_sizes(1168) == (818, 175, 175)


def test_sizes_sum():
    for n in (100, 999, 1168):
        assert sum(split_sizes(n)) == n
