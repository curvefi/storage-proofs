import boa
import pytest

from tests.conftest import WEEK
from tests.shared.forked.fixtures import Chain

SLOPE_CHANGES_CNT = 24


@pytest.fixture(scope="module")
def set_network(forked_rpc):
    boa.fork(forked_rpc(Chain.ETH))


@pytest.fixture(scope="module")
def voracle(set_network, admin):
    with boa.env.prank(admin):
        return boa.load("contracts/vecrv/VecrvOracle.vy", admin)


@pytest.fixture(scope="module")
def vecrv(set_network):
    return boa.load_abi("tests/vecrv/contracts/abi/Vecrv.json", name="vecrv").at(
        "0x5f3b5DfEb7B28CDbD7FAba78963EE202a494e2A2"
    )


@pytest.mark.parametrize("slope_changes_cnt", [4, 11, SLOPE_CHANGES_CNT])
def test_total_supply_matches_vecrv(voracle, vecrv, vecrv_verifier, slope_changes_cnt):
    epoch = vecrv.epoch()
    point = tuple(vecrv.point_history(epoch))
    ts = point[2]
    start_time = WEEK + (ts // WEEK) * WEEK
    slope_changes = [vecrv.slope_changes(start_time + WEEK * i) for i in range(slope_changes_cnt)]

    with boa.env.anchor():
        with boa.env.prank(vecrv_verifier):
            voracle.update_total(epoch, point, slope_changes, 1)
        horizon = voracle.supply_horizon()
        assert horizon == start_time + WEEK * slope_changes_cnt

        assert voracle.totalSupply() == vecrv.totalSupply()
        timestamps = [ts, ts + 1, start_time - 1, horizon - 1, horizon]
        for i in range(slope_changes_cnt):
            timestamps += [start_time + WEEK * i, start_time + WEEK * i + WEEK // 3]
        for timestamp in timestamps:
            assert voracle.totalSupply(timestamp) == vecrv.totalSupply(timestamp), timestamp

        # Frozen afterwards, never below the value on Ethereum
        for timestamp in (horizon + 1, horizon + WEEK, horizon + 52 * WEEK):
            assert voracle.totalSupply(timestamp) == vecrv.totalSupply(horizon)
            assert voracle.totalSupply(timestamp) >= vecrv.totalSupply(timestamp)
