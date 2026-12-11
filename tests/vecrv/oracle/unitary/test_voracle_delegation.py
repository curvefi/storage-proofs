import itertools
import random

import boa
import pytest

from tests.conftest import EMPTY_ADDRESS


@pytest.fixture(scope="module")
def third_party():
    return boa.env.generate_address("third_party")


def _assert_no_link(voracle, *addrs):
    for addr in addrs:
        assert voracle.delegated(addr) == addr
        assert voracle.delegator(addr) == addr


def test_update_delegation(voracle, delegation_verifier, anne, leo):
    with boa.env.anchor():
        _assert_no_link(voracle, anne, leo, EMPTY_ADDRESS)

        block_number = 333
        with boa.env.prank(delegation_verifier):
            voracle.update_delegation(anne, leo, block_number)

        assert voracle.delegated(anne) == leo
        assert voracle.delegator(leo) == anne
        assert voracle.last_block_number() == block_number

        with boa.env.prank(delegation_verifier):
            with boa.reverts("Outdated update"):
                voracle.update_delegation(anne, EMPTY_ADDRESS, block_number - 1)
            voracle.update_delegation(anne, EMPTY_ADDRESS, block_number)  # rewrite

        _assert_no_link(voracle, anne, leo, EMPTY_ADDRESS)
        assert voracle.last_block_number() == block_number


def test_bad_delegation(voracle, delegation_verifier, anne, leo):
    with boa.env.prank(delegation_verifier):
        with boa.reverts("Zero from"):
            voracle.update_delegation(EMPTY_ADDRESS, leo, 1)
        with boa.reverts("Self delegation"):
            voracle.update_delegation(anne, anne, 1)


def test_redelegate(voracle, delegation_verifier, anne, leo, third_party):
    with boa.env.anchor():
        with boa.env.prank(delegation_verifier):
            voracle.update_delegation(anne, leo, 1)
            voracle.update_delegation(anne, third_party, 2)

        assert voracle.delegated(anne) == third_party
        assert voracle.delegator(third_party) == anne
        _assert_no_link(voracle, leo)


@pytest.mark.parametrize("order", list(itertools.permutations(range(2))))
def test_proofs_order(voracle, delegation_verifier, vecrv_verifier, anne, leo, third_party, order):
    """
    CS-CURVE-CROSSCHAIN-VECRV-003: anne -> leo is replaced by third_party -> leo on Ethereum.
    Both proofs are for the same block and can be submitted in any order.
    """
    updates = [
        (anne, EMPTY_ADDRESS),
        (third_party, leo),
    ]
    with boa.env.anchor():
        with boa.env.prank(vecrv_verifier):
            for i, user in enumerate((anne, leo, third_party)):
                voracle.update_balance(
                    user, 1, [10 ** (18 + i), 0, boa.env.timestamp, 0], [10 ** (18 + i), 0], 1
                )
        with boa.env.prank(delegation_verifier):
            voracle.update_delegation(anne, leo, 1)
            for i, idx in enumerate(order):
                voracle.update_delegation(*updates[idx], 2)

                if i == 0:  # only one of the proofs is submitted, nothing is counted twice
                    balances = [voracle.balanceOf(user) for user in (anne, leo, third_party)]
                    used = [balance for balance in balances if balance > 0]
                    assert len(set(used)) == len(used)

        assert voracle.delegated(third_party) == leo
        assert voracle.delegator(leo) == third_party
        _assert_no_link(voracle, anne)

        assert voracle.balanceOf(anne) == 10**18
        assert voracle.balanceOf(leo) == 10**20
        assert voracle.balanceOf(third_party) == 0


def _point(bias, ts):
    return (bias, 0, ts, 0)


def test_balance_ts(voracle, delegation_verifier, vecrv_verifier, anne, leo, third_party):
    """`user_point_history__ts` moves for every address whose balance changed in a step."""
    with boa.env.anchor():
        ts = boa.env.evm.patch.timestamp
        with boa.env.prank(vecrv_verifier):
            voracle.update_balance(leo, 3, _point(10**18, ts - 100), (10**18, ts + 10**6), 1)
        # time of this chain, later than a checkpoint in the same block
        assert voracle.balance_ts(leo) == ts + 1
        assert voracle.user_point_history__ts(leo, 3) == ts + 1
        assert voracle.user_point_history__ts(leo, 2) == 0  # previous epochs are raw

        # Known point proven again does not move anything
        boa.env.time_travel(seconds=10)
        with boa.env.prank(vecrv_verifier):
            voracle.update_balance(leo, 3, _point(10**18, ts - 100), (10**18, ts + 10**6), 2)
        assert voracle.balance_ts(leo) == ts + 1

        with boa.env.prank(delegation_verifier):
            voracle.update_delegation(anne, leo, 2)
        assert voracle.balance_ts(anne) == voracle.balance_ts(leo) == ts + 11
        assert voracle.user_point_history__ts(leo, 3) == ts + 11
        assert voracle.user_point_history__ts(anne, 0) == ts + 11

        # Known link proven again does not move anything
        boa.env.time_travel(seconds=10)
        with boa.env.prank(delegation_verifier):
            voracle.update_delegation(anne, leo, 3)
        assert voracle.last_block_number() == 3
        assert voracle.balance_ts(anne) == voracle.balance_ts(leo) == ts + 11

        # New point of delegator moves its target, e.g. withdraw and a new small lock
        with boa.env.prank(vecrv_verifier):
            voracle.update_balance(anne, 2, _point(1, ts), (1, ts + 10**6), 3)
        assert voracle.balanceOf(leo) == 1
        assert voracle.balance_ts(leo) == ts + 21
        assert voracle.user_point_history__ts(leo, 3) == ts + 21
        assert voracle.balance_ts(anne) == ts + 11

        # New delegator evicts anne
        boa.env.time_travel(seconds=10)
        with boa.env.prank(delegation_verifier):
            voracle.update_delegation(third_party, leo, 4)
        for addr in [anne, leo, third_party]:
            assert voracle.balance_ts(addr) == ts + 31

        # Revoke
        boa.env.time_travel(seconds=10)
        with boa.env.prank(delegation_verifier):
            voracle.update_delegation(third_party, EMPTY_ADDRESS, 5)
        assert voracle.balance_ts(anne) == ts + 31
        assert voracle.balance_ts(leo) == voracle.balance_ts(third_party) == ts + 41
        assert voracle.balance_ts(EMPTY_ADDRESS) == 0


def test_lock_is_counted_once(voracle, delegation_verifier, vecrv_verifier):
    """Any sequence of delegation proofs never shows more veCRV than was proven."""

    rng = random.Random(4)
    users = [boa.env.generate_address(f"user{i}") for i in range(6)]
    with boa.env.anchor():
        ts = boa.env.evm.patch.timestamp
        with boa.env.prank(vecrv_verifier):
            for i, user in enumerate(users[:4]):  # the rest have no lock
                amount = 10 ** (18 + i)  # every subset has its own sum
                voracle.update_balance(user, 1, _point(amount, ts), (amount, ts + 10**6), 0)
        total = sum(10 ** (18 + i) for i in range(4))

        for block_number in range(1, 301):
            _from, to = rng.sample(users + [EMPTY_ADDRESS], 2)
            if _from == EMPTY_ADDRESS:
                _from, to = to, _from
            with boa.env.prank(delegation_verifier):
                voracle.update_delegation(_from, to, block_number)

            balances = [voracle.balanceOf(user) for user in users]
            assert sum(balances) <= total
            # every lock is shown for at most one address
            shown = [b for b in balances if b > 0]
            assert sorted(shown) == sorted(set(shown))
            assert all(b in [10 ** (18 + i) for i in range(4)] for b in shown)
            for user in users:
                to = voracle.delegated(user)
                if to != user:
                    assert voracle.delegator(to) == user
                _from = voracle.delegator(user)
                if _from != user:
                    assert voracle.delegated(_from) == user
