"""Australian Business Number checksum.

Algorithm (ATO): subtract 1 from the first digit, multiply each digit by
weights 10,1,3,5,7,9,11,13,15,17,19, sum, and the ABN is valid if the sum is
divisible by 89.
"""

import random

WEIGHTS = (10, 1, 3, 5, 7, 9, 11, 13, 15, 17, 19)


def normalise_abn(abn: str) -> str:
    return "".join(ch for ch in abn if not ch.isspace())


def is_valid_abn(abn: str | None) -> bool:
    if abn is None:
        return False
    digits = normalise_abn(abn)
    if len(digits) != 11 or not digits.isdigit() or digits[0] == "0":
        return False
    nums = [int(d) for d in digits]
    nums[0] -= 1
    return sum(w * n for w, n in zip(WEIGHTS, nums)) % 89 == 0


def random_valid_abn(rng: random.Random) -> str:
    """Draw random 11 digit strings until one passes the checksum (about 1 in 89)."""
    while True:
        candidate = str(rng.randint(1, 9)) + "".join(str(rng.randint(0, 9)) for _ in range(10))
        if is_valid_abn(candidate):
            return candidate


def format_abn(abn: str) -> str:
    """Print style: 51 824 753 556."""
    d = normalise_abn(abn)
    return f"{d[:2]} {d[2:5]} {d[5:8]} {d[8:]}"
