import boa
import pytest

from tests.conftest import WEEK


@pytest.fixture(autouse=True)
def isolate():
    with boa.env.anchor():
        boa.env.time_travel(seconds=WEEK - boa.env.timestamp % WEEK)
        yield


def _point(bias=10**18, slope=1, ts=None):
    return [
        bias,
        slope,
        boa.env.timestamp if ts is None else ts,
        0,  # blk – unused
    ]


def test_update_total(voracle, vecrv_verifier):
    epoch = 100
    point = _point()
    slope_changes = [-2, 2, -2, 2]
    block_number = 333
    with boa.env.prank(vecrv_verifier):
        voracle.update_total(
            epoch,
            point,
            slope_changes,
            block_number,
        )
    assert voracle.epoch() == epoch
    assert voracle.supply_horizon() == point[2] + WEEK * 5
    assert voracle.last_block_number() == block_number

    assert voracle.totalSupply() == point[0]
    for i in range(5):
        boa.env.time_travel(seconds=WEEK)
        assert voracle.totalSupply() == point[0] - (0 if i % 2 else WEEK)

    with boa.env.prank(vecrv_verifier):
        with boa.reverts("Outdated update"):
            voracle.update_total(
                epoch,
                point,
                slope_changes,
                block_number - 1,
            )
        voracle.update_total(  # rewrite
            epoch + 1,
            point,
            slope_changes,
            block_number,
        )


def test_weeks_without_slope_changes(voracle, vecrv_verifier):
    """CS-CURVE-CROSSCHAIN-VECRV-001: a week with no expiring locks must not stop the decay"""
    point = _point(slope=3)
    slope_changes = [0, -1, 0, 0, -1, 0]
    with boa.env.prank(vecrv_verifier):
        voracle.update_total(1, point, slope_changes, 1)

    expected, slope = point[0], point[1]
    for d_slope in slope_changes:
        for part in (WEEK // 3, WEEK - WEEK // 3):  # inside of a week and at its end
            boa.env.time_travel(seconds=part)
            expected -= slope * part
            assert voracle.totalSupply() == expected
        slope += d_slope


def test_checkpoint_inside_week(voracle, vecrv_verifier):
    ts = boa.env.timestamp + WEEK // 2
    boa.env.time_travel(seconds=WEEK // 2)
    point = _point(slope=5, ts=ts)
    with boa.env.prank(vecrv_verifier):
        voracle.update_total(1, point, [-2, -3, 0, 0], 1)
    week_start = ts - WEEK // 2

    assert voracle.totalSupply(ts) == point[0]
    assert voracle.totalSupply(week_start + WEEK) == point[0] - 5 * (WEEK // 2)
    assert voracle.totalSupply(week_start + 2 * WEEK) == point[0] - 5 * (WEEK // 2) - 3 * WEEK
    # slope is 0 afterwards
    assert voracle.totalSupply(week_start + 5 * WEEK) == voracle.totalSupply(week_start + 2 * WEEK)

    with boa.reverts():  # before the proven point
        voracle.totalSupply(ts - 1)


def test_frozen_after_horizon(voracle, vecrv_verifier, anne):
    """Without new proofs total supply stops decaying, while balances keep doing so"""
    point = _point(slope=10)
    slope_changes = [-1, -1, -1, -1]
    with boa.env.prank(vecrv_verifier):
        voracle.update_total(1, point, slope_changes, 1)
        voracle.update_balance(anne, 1, _point(bias=10**17, slope=2), [10**17, 0], 1)
    horizon = voracle.supply_horizon()
    assert horizon == point[2] + WEEK * (len(slope_changes) + 1)

    at_horizon = point[0] - WEEK * (10 + 9 + 8 + 7 + 6)
    assert voracle.totalSupply(horizon - 1) == at_horizon + 6
    assert voracle.totalSupply(horizon) == at_horizon
    assert voracle.totalSupply(horizon + 1) == at_horizon
    assert voracle.totalSupply(horizon + 300 * WEEK) == at_horizon

    boa.env.time_travel(seconds=horizon - boa.env.timestamp + 10 * WEEK)
    assert voracle.totalSupply() == at_horizon
    assert voracle.balanceOf(anne) == 10**17 - 2 * (boa.env.timestamp - point[2])


def test_max_slope_changes(voracle, vecrv_verifier):
    point = _point(slope=100)
    slope_changes = [-1] * 24
    with boa.env.prank(vecrv_verifier):
        with boa.reverts():  # more than SLOPE_CHANGES_CNT
            voracle.update_total(1, point, slope_changes + [-1], 1)
        voracle.update_total(1, point, slope_changes, 1)

    horizon = voracle.supply_horizon()
    assert horizon == point[2] + WEEK * 25
    expected = point[0] - WEEK * sum(100 - i for i in range(25))
    assert voracle.totalSupply(horizon) == expected  # full loop
    assert voracle.totalSupply(horizon + WEEK) == expected


def test_shorter_update_ignores_stale_slope_changes(voracle, vecrv_verifier):
    """CS-CURVE-CROSSCHAIN-VECRV-017: entries of a previous longer update are not applied"""
    point = _point(slope=100)
    with boa.env.prank(vecrv_verifier):
        voracle.update_total(1, point, [-1] * 24, 1)
        voracle.update_total(2, point, [-2] * 4, 2)

    horizon = voracle.supply_horizon()
    assert horizon == point[2] + WEEK * 5
    at_horizon = point[0] - WEEK * (100 + 98 + 96 + 94 + 92)
    assert voracle.totalSupply(horizon) == at_horizon
    assert voracle.totalSupply(horizon + 10 * WEEK) == at_horizon


def test_negative_bias(voracle, vecrv_verifier):
    point = _point(bias=WEEK, slope=1)
    with boa.env.prank(vecrv_verifier):
        voracle.update_total(1, point, [0] * 4, 1)
    assert voracle.totalSupply(point[2] + WEEK) == 0
    assert voracle.totalSupply(point[2] + 3 * WEEK) == 0


def test_not_initialized(voracle):
    assert voracle.totalSupply() == 0
    assert voracle.totalSupply(0) == 0


def test_shorter_proof_for_same_block(voracle, vecrv_verifier):
    """Number of slope changes is chosen by the prover and can not cut the proven horizon"""
    point = _point(slope=100)
    with boa.env.prank(vecrv_verifier):
        voracle.update_total(1, point, [-1] * 24, 5)
        voracle.update_total(1, point, [-1] * 4, 5)
    assert voracle.total_block_number() == 5
    assert voracle.supply_horizon() == point[2] + WEEK * 25
    assert voracle.totalSupply(point[2] + WEEK * 25) == point[0] - WEEK * sum(
        100 - i for i in range(25)
    )

    with boa.env.prank(vecrv_verifier):
        voracle.update_total(1, point, [-1] * 4, 6)  # newer state replaces everything
    assert voracle.supply_horizon() == point[2] + WEEK * 5
