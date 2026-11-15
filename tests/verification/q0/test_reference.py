"""D0 independent arithmetic and ledger scenario vectors."""

import random

import pytest

from .reference import CreditReference, premium_floor


@pytest.mark.parametrize("cost,expected", [("0.65", 124), ("0.24", 46), ("0.45", 86), ("0.11", 21)])
def test_report_frozen_premium_examples(cost, expected):
    assert premium_floor(cost) == expected


def test_floor_is_conservative_at_fractional_boundaries():
    assert premium_floor("0.00525") == 1
    assert premium_floor("0.005250000001") == 2
    assert premium_floor("0") == 0


def test_allowance_first_and_paid_only_premium():
    wallet = CreditReference(100, 60)
    assert wallet.reserve("first", 120)
    assert wallet.holds["first"] == (100, 20)
    assert not wallet.reserve("premium", 50, premium=True)
    assert wallet.terminal("first", 30) == 30
    assert (wallet.allowance, wallet.paid) == (70, 60)
    assert wallet.reserve("premium", 50, premium=True)
    assert wallet.holds["premium"] == (0, 50)


def test_race_reference_can_only_afford_one_hold():
    wallet = CreditReference(100, 0)
    assert wallet.reserve("one", 80)
    assert not wallet.reserve("two", 80)
    assert wallet.allowance + wallet.paid + wallet.held + wallet.consumed == 100


def test_duplicate_terminal_winner_cannot_charge_twice():
    wallet = CreditReference(100, 30)
    assert wallet.reserve("j", 80)
    assert wallet.terminal("j", 0) == 0
    assert wallet.terminal("j", 80) == 0
    assert wallet.allowance == 100 and wallet.paid == 30


def test_randomized_conservation_under_release_and_partial_charge():
    rng = random.Random(20261114)
    wallet = CreditReference(4000, 1000)
    for i in range(500):
        job = f"j-{i}"
        maximum = rng.randint(1, 500)
        if wallet.reserve(job, maximum, premium=bool(i % 3 == 0)):
            charge = rng.randint(0, maximum)
            wallet.terminal(job, charge)
            wallet.terminal(job, charge)
        assert wallet.allowance >= 0 and wallet.paid >= 0
        assert wallet.allowance + wallet.paid + wallet.held + wallet.consumed == 5000


def test_over_cap_settlement_is_rejected_without_changing_hold():
    wallet = CreditReference(100, 0)
    assert wallet.reserve("j", 20)
    with pytest.raises(ValueError):
        wallet.terminal("j", 21)
    assert wallet.held == 20


def test_implementation_price_floor_matches_independent_fraction_oracle():
    from services.api.billing import premium_floor as implementation_floor

    rng = random.Random(314159)
    for _ in range(300):
        cost = str(rng.randint(0, 1000000) / 1000000)
        fee = str(rng.randint(0, 80) / 100)
        margin = str(rng.randint(0, 60) / 100)
        assert implementation_floor(cost, channel_fee=fee, margin=margin) == premium_floor(cost, fee=fee, margin=margin)
