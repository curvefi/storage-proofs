import random

import boa
import pytest

from eth_abi import abi
from vyper.utils import keccak256

from scripts.vecrv.proof import VECRV_DELEGATE, get_delegation_slots
from tests.conftest import EMPTY_ADDRESS

CHAIN_ID = 12


@pytest.fixture(scope="module")
def frontrunner():
    return boa.env.generate_address("frontrunner")


@pytest.fixture(scope="module")
def third_party():
    return boa.env.generate_address("third_party")


def _link(delegate, chain_id, delegator, target):
    with boa.env.prank(target):
        delegate.allow_delegation(chain_id, delegator)
    with boa.env.prank(delegator):
        delegate.delegate(chain_id, target)


def _assert_no_link(delegate, chain_id, *addrs):
    for addr in addrs:
        assert delegate.delegated(chain_id, addr) == addr
        assert delegate.delegator(chain_id, addr) == addr


def test_zero_owner():
    with boa.reverts("Zero owner"):
        boa.load("contracts/vecrv/VecrvDelegate.vy", EMPTY_ADDRESS)


def test_address():
    """
    VecrvDelegate is deployed through CreateX `deployCreate2` with a mined salt,
    DelegationVerifier proves storage of that address
    """
    # Same as DEPLOYER and SALTS[VECRV_DELEGATE] in scripts/vecrv/deploy.py
    deployer = "0x24101eB532e8D37388a444d0C7B528E735FD3D6E"
    salt = bytes.fromhex("24101eb532e8d37388a444d0c7b528e735fd3d6e000000000000020005873057")
    createx = bytes.fromhex("ba5Ed099633D3B313e4D5F7bdc1305d3c28ba5Ed")

    contract = boa.load_partial("contracts/vecrv/VecrvDelegate.vy")
    initcode = contract.compiler_data.bytecode + abi.encode(["address"], [deployer])
    guarded_salt = keccak256(abi.encode(["address", "bytes32"], [deployer, salt]))
    address = keccak256(b"\xff" + createx + guarded_salt + keccak256(initcode))[12:]
    assert address.hex() == VECRV_DELEGATE[2:].lower(), "Bytecode changed, mine a new salt"
    with open("contracts/vecrv/verifiers/DelegationVerifier.sol") as f:
        assert f"VE_DELEGATE = {VECRV_DELEGATE};" in f.read()


def test_storage_slot(delegate, anne, leo):
    """DelegationVerifier reads `delegation_from` from slot 1, layout depends on EVM version"""
    with boa.env.anchor():
        _link(delegate, CHAIN_ID, anne, leo)
        (slot,) = get_delegation_slots(CHAIN_ID, anne)
        assert boa.env.get_storage(delegate.address, slot) == int(leo, 16)


def test_delegation(delegate, anne, leo, frontrunner):
    with boa.env.anchor():
        _assert_no_link(delegate, CHAIN_ID, anne, leo)
        assert not delegate.delegation_allowed(CHAIN_ID, anne, leo)
        assert not delegate.delegation_allowed(CHAIN_ID, EMPTY_ADDRESS, leo)

        with boa.reverts("Not allowed"):
            with boa.env.prank(anne):
                delegate.delegate(CHAIN_ID, leo)

        with boa.env.prank(leo):
            delegate.allow_delegation(CHAIN_ID, anne)
        _assert_no_link(delegate, CHAIN_ID, anne, leo)
        assert delegate.delegation_allowed(CHAIN_ID, anne, leo)
        assert not delegate.delegation_allowed(CHAIN_ID, frontrunner, leo)

        # Permission is given to anne only, so the slot can not be taken by frontrunning
        with boa.reverts("Not allowed"):
            with boa.env.prank(frontrunner):
                delegate.delegate(CHAIN_ID, leo)
        # and only for the allowed chain
        with boa.reverts("Not allowed"):
            with boa.env.prank(anne):
                delegate.delegate(CHAIN_ID + 1, leo)

        with boa.env.prank(anne):
            delegate.delegate(CHAIN_ID, leo)

        assert delegate.delegated(CHAIN_ID, anne) == leo
        assert delegate.delegator(CHAIN_ID, leo) == anne
        # other directions and chains are untouched
        assert delegate.delegated(CHAIN_ID, leo) == leo
        assert delegate.delegator(CHAIN_ID, anne) == anne
        _assert_no_link(delegate, CHAIN_ID + 1, anne, leo)

        # Permission is consumed
        assert not delegate.delegation_allowed(CHAIN_ID, anne, leo)
        with boa.reverts("Not allowed"):
            with boa.env.prank(anne):
                delegate.delegate(CHAIN_ID, leo)


def test_self_delegation(delegate, anne):
    with boa.env.anchor():
        with boa.env.prank(anne):
            delegate.allow_delegation(CHAIN_ID, anne)
            with boa.reverts("Self delegation"):
                delegate.delegate(CHAIN_ID, anne)


def test_self_permission_does_not_allow_delegation(delegate, anne):
    with boa.env.anchor():
        with boa.env.prank(anne):
            delegate.allow_delegation(CHAIN_ID, anne)
        # view agrees with `delegate`, which reverts with "Self delegation"
        assert not delegate.delegation_allowed(CHAIN_ID, anne, anne)


def test_withdraw_permission(delegate, anne, leo):
    with boa.env.anchor():
        with boa.env.prank(leo):
            delegate.allow_delegation(CHAIN_ID, anne)
            delegate.allow_delegation(CHAIN_ID, EMPTY_ADDRESS)
        assert not delegate.delegation_allowed(CHAIN_ID, anne, leo)
        with boa.reverts("Not allowed"):
            with boa.env.prank(anne):
                delegate.delegate(CHAIN_ID, leo)


def test_undelegate_keeps_incoming(delegate, anne, leo, third_party):
    """third_party -> anne -> leo: anne revoking her delegation must not touch third_party's one"""
    with boa.env.anchor():
        _link(delegate, CHAIN_ID, anne, leo)
        _link(delegate, CHAIN_ID, third_party, anne)

        with boa.env.prank(anne):
            delegate.undelegate(CHAIN_ID)

        assert delegate.delegated(CHAIN_ID, anne) == anne
        assert delegate.delegator(CHAIN_ID, leo) == leo
        assert delegate.delegated(CHAIN_ID, third_party) == anne
        assert delegate.delegator(CHAIN_ID, anne) == third_party

        with boa.env.prank(anne):
            delegate.undelegate(CHAIN_ID)  # no delegation, no-op
        assert delegate.delegator(CHAIN_ID, anne) == third_party


def test_reject_delegation(delegate, anne, leo, third_party):
    with boa.env.anchor():
        _link(delegate, CHAIN_ID, anne, leo)
        _link(delegate, CHAIN_ID, leo, third_party)

        with boa.env.prank(leo):
            delegate.reject_delegation(CHAIN_ID)

        _assert_no_link(delegate, CHAIN_ID, anne)
        # leo's own delegation is kept
        assert delegate.delegated(CHAIN_ID, leo) == third_party
        assert delegate.delegator(CHAIN_ID, third_party) == leo

        with boa.env.prank(leo):
            delegate.reject_delegation(CHAIN_ID)  # nothing to reject, no-op
        assert delegate.delegated(CHAIN_ID, leo) == third_party


def test_allow_keeps_current_delegation(delegate, anne, leo, third_party):
    with boa.env.anchor():
        _link(delegate, CHAIN_ID, anne, leo)
        with boa.env.prank(leo):
            delegate.allow_delegation(CHAIN_ID, third_party)
        assert delegate.delegated(CHAIN_ID, anne) == leo
        assert delegate.delegator(CHAIN_ID, leo) == anne

        # New delegator replaces the previous one on both sides
        with boa.env.prank(third_party):
            delegate.delegate(CHAIN_ID, leo)
        assert delegate.delegated(CHAIN_ID, anne) == anne
        assert delegate.delegated(CHAIN_ID, third_party) == leo
        assert delegate.delegator(CHAIN_ID, leo) == third_party


def test_redelegate(delegate, anne, leo, third_party):
    with boa.env.anchor():
        _link(delegate, CHAIN_ID, anne, leo)
        boa.env.time_travel(seconds=delegate.cooldown())
        _link(delegate, CHAIN_ID, anne, third_party)

        assert delegate.delegated(CHAIN_ID, anne) == third_party
        assert delegate.delegator(CHAIN_ID, third_party) == anne
        assert delegate.delegator(CHAIN_ID, leo) == leo


def test_delegation_by_dao(delegate, anne, leo, third_party):
    owner = delegate.owner()
    with boa.env.anchor():
        for caller in (third_party, anne, leo):
            with boa.reverts():  # not owner
                with boa.env.prank(caller):
                    delegate.delegate_from(CHAIN_ID, anne, leo)

        with boa.env.prank(owner):
            with boa.reverts("Zero from"):
                delegate.delegate_from(CHAIN_ID, EMPTY_ADDRESS, leo)
            with boa.reverts("Bad target"):
                delegate.delegate_from(CHAIN_ID, anne, anne)
            with boa.reverts("Bad target"):
                delegate.delegate_from(CHAIN_ID, anne, delegate.address)

            delegate.delegate_from(CHAIN_ID, anne, leo)
        assert delegate.delegated(CHAIN_ID, anne) == leo
        assert delegate.delegator(CHAIN_ID, leo) == anne

        with boa.env.prank(owner):
            delegate.delegate_from(CHAIN_ID, anne, EMPTY_ADDRESS)  # revoke
        _assert_no_link(delegate, CHAIN_ID, anne, leo, EMPTY_ADDRESS)


def test_dao_overrides_occupied_target(delegate, anne, leo, third_party):
    """CS-CURVE-CROSSCHAIN-VECRV-002: two addresses must never point to the same delegate"""
    owner = delegate.owner()
    with boa.env.anchor():
        _link(delegate, CHAIN_ID, anne, leo)
        with boa.env.prank(owner):
            delegate.delegate_from(CHAIN_ID, third_party, leo)

        assert delegate.delegated(CHAIN_ID, third_party) == leo
        assert delegate.delegator(CHAIN_ID, leo) == third_party
        assert delegate.delegated(CHAIN_ID, anne) == anne


def test_delegation_is_one_to_one(delegate):
    """Random walk over all entrypoints, delegation must stay a one-to-one mapping"""
    rng = random.Random(0)
    owner = delegate.owner()
    users = [boa.env.generate_address(f"user_{i}") for i in range(5)]

    def check():
        targets = set()
        for user in users:
            target = delegate.delegated(CHAIN_ID, user)
            if target != user:
                assert target not in targets
                targets.add(target)
                assert delegate.delegator(CHAIN_ID, target) == user
            source = delegate.delegator(CHAIN_ID, user)
            if source != user:
                assert delegate.delegated(CHAIN_ID, source) == user

    with boa.env.anchor():
        for _ in range(400):
            boa.env.time_travel(seconds=rng.choice((0, 600, 3600)))
            action = rng.choice(("allow", "delegate", "undelegate", "reject", "dao", "dao_revoke"))
            sender, other = rng.sample(users, 2)
            if action == "allow":
                with boa.env.prank(sender):
                    delegate.allow_delegation(CHAIN_ID, other)
            elif action == "delegate":
                if delegate.delegation_allowed(CHAIN_ID, sender, other):
                    with boa.env.prank(sender):
                        delegate.delegate(CHAIN_ID, other)
            elif action == "undelegate":
                with boa.env.prank(sender):
                    delegate.undelegate(CHAIN_ID)
            elif action == "reject":
                with boa.env.prank(sender):
                    delegate.reject_delegation(CHAIN_ID)
            elif action == "dao":
                with boa.env.prank(owner):
                    delegate.delegate_from(CHAIN_ID, sender, other)
            else:
                with boa.env.prank(owner):
                    delegate.delegate_from(CHAIN_ID, sender, EMPTY_ADDRESS)
            check()


def test_cooldown(delegate, anne, leo, third_party):
    chain_id = 252
    with boa.env.anchor():
        assert delegate.cooldown() == 3600
        with boa.env.prank(leo):
            delegate.allow_delegation(chain_id, anne)
        with boa.env.prank(third_party):
            delegate.allow_delegation(chain_id, anne)
            delegate.allow_delegation(chain_id + 1, anne)
        with boa.env.prank(anne):
            delegate.delegate(chain_id, leo)
            assert delegate.delegated_at(chain_id, anne) == boa.env.evm.patch.timestamp

            assert not delegate.delegation_allowed(chain_id, anne, third_party)
            with boa.reverts("Cooldown"):
                delegate.delegate(chain_id, third_party)
            delegate.delegate(chain_id + 1, third_party)  # counted per chain

            # A mistake can be revoked at once, a new target has to wait
            delegate.undelegate(chain_id)
            with boa.reverts("Cooldown"):
                delegate.delegate(chain_id, third_party)

            boa.env.time_travel(seconds=3599)
            with boa.reverts("Cooldown"):
                delegate.delegate(chain_id, third_party)
            boa.env.time_travel(seconds=1)
            delegate.delegate(chain_id, third_party)
        assert delegate.delegated(chain_id, anne) == third_party


def test_set_cooldown(delegate, admin, anne, leo, third_party):
    chain_id = 252
    with boa.env.anchor():
        with boa.env.prank(anne):
            with boa.reverts("ownable: caller is not the owner"):
                delegate.set_cooldown(0)
        with boa.env.prank(admin):
            with boa.reverts("Too long"):
                delegate.set_cooldown(4 * 7 * 86400 + 1)
            delegate.set_cooldown(7 * 86400)
        assert delegate.cooldown() == 7 * 86400

        with boa.env.prank(leo):
            delegate.allow_delegation(chain_id, anne)
        with boa.env.prank(third_party):
            delegate.allow_delegation(chain_id, anne)
        with boa.env.prank(anne):
            delegate.delegate(chain_id, leo)
            boa.env.time_travel(seconds=3600)
            with boa.reverts("Cooldown"):
                delegate.delegate(chain_id, third_party)

        # DAO is not limited and does not start the cooldown
        with boa.env.prank(admin):
            delegate.delegate_from(chain_id, anne, third_party)
            delegate.delegate_from(chain_id, anne, leo)
            delegate.set_cooldown(0)
        with boa.env.prank(third_party):
            delegate.allow_delegation(chain_id, anne)
        with boa.env.prank(anne):
            delegate.delegate(chain_id, third_party)
