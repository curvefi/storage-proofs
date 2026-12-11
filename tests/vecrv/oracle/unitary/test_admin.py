import boa

from tests.conftest import EMPTY_ADDRESS


def test_admin_is_not_deployer(admin):
    """Factory deployments: admin role goes to the given address, not to the deployer"""
    factory = boa.env.generate_address("factory")
    with boa.env.prank(factory):
        voracle = boa.load("contracts/vecrv/VecrvOracle.vy", admin)

    default_admin = voracle.DEFAULT_ADMIN_ROLE()
    assert voracle.hasRole(default_admin, admin)
    assert not voracle.hasRole(default_admin, factory)
    for role in (
        voracle.BALANCE_VERIFIER(),
        voracle.TOTAL_VERIFIER(),
        voracle.DELEGATION_VERIFIER(),
    ):
        assert voracle.getRoleAdmin(role) == default_admin

    verifier = boa.env.generate_address("verifier")
    with boa.reverts():
        with boa.env.prank(factory):
            voracle.grantRole(voracle.TOTAL_VERIFIER(), verifier)
    with boa.env.prank(admin):
        voracle.grantRole(voracle.TOTAL_VERIFIER(), verifier)
    assert voracle.hasRole(voracle.TOTAL_VERIFIER(), verifier)


def test_zero_admin():
    with boa.reverts("Zero admin"):
        boa.load("contracts/vecrv/VecrvOracle.vy", EMPTY_ADDRESS)


def test_only_verifiers(voracle, admin, anne, leo):
    point = [10**18, 1, boa.env.timestamp, 0]
    for caller in (admin, anne):
        with boa.env.prank(caller):
            with boa.reverts():
                voracle.update_balance(anne, 1, point, [10**18, 0], 1)
            with boa.reverts():
                voracle.update_total(1, point, [0] * 4, 1)
            with boa.reverts():
                voracle.update_delegation(anne, leo, 1)


def test_future_point(voracle, vecrv_verifier, anne):
    """Points from the future would make `balanceOf()`/`totalSupply()` revert until L2 time passes."""
    point = [10**18, 1, boa.env.timestamp + 1, 0]
    with boa.env.prank(vecrv_verifier):
        with boa.reverts("Future point"):
            voracle.update_balance(anne, 1, point, [10**18, 0], 1)
        with boa.reverts("Future point"):
            voracle.update_total(1, point, [0] * 4, 1)

        point[2] = boa.env.timestamp
        voracle.update_balance(anne, 1, point, [10**18, 0], 1)
        voracle.update_total(1, point, [0] * 4, 1)
    assert voracle.balanceOf(anne) == 10**18
    assert voracle.totalSupply() == 10**18
