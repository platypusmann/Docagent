import random

import pytest

from docagent.abn import format_abn, is_valid_abn, random_valid_abn

# 51 824 753 556 is the ATO's own published ABN. Hand check:
# (5-1)*10 + 1*1 + 8*3 + 2*5 + 4*7 + 7*9 + 5*11 + 3*13 + 5*15 + 5*17 + 6*19 = 534 = 89 * 6
KNOWN_GOOD = ["51824753556", "51 824 753 556"]

KNOWN_BAD = [
    "51824753557",  # last digit changed
    "15824753556",  # first two digits swapped
    "5182475355",  # 10 digits
    "518247535560",  # 12 digits
    "5182475355a",  # letter
    "01824753556",  # leading zero
    "",
    None,
]


@pytest.mark.parametrize("abn", KNOWN_GOOD)
def test_known_good(abn):
    assert is_valid_abn(abn)


@pytest.mark.parametrize("abn", KNOWN_BAD)
def test_known_bad(abn):
    assert not is_valid_abn(abn)


def test_random_valid_abns_pass_checksum():
    rng = random.Random(0)
    abns = [random_valid_abn(rng) for _ in range(200)]
    assert all(is_valid_abn(a) and len(a) == 11 for a in abns)
    assert len(set(abns)) > 190


def test_single_digit_change_breaks_checksum():
    # Weighted mod 89 catches every single-digit substitution.
    good = "51824753556"
    for i in range(11):
        for d in "0123456789":
            if d != good[i]:
                assert not is_valid_abn(good[:i] + d + good[i + 1:])


def test_format():
    assert format_abn("51824753556") == "51 824 753 556"
