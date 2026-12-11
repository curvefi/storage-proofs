import boa
import pytest
import rlp
from eth.exceptions import Revert

from tests.conftest import EMPTY_ADDRESS


@pytest.mark.parametrize("contract", ["DelegationVerifier", "VecrvVerifier"])
def test_zero_addresses(boracle, voracle, load_verifier, contract):
    deployer = load_verifier(contract)
    # boa does not decode reverts of Solidity constructors
    with pytest.raises(Revert) as err:
        deployer.deploy(EMPTY_ADDRESS, voracle.address)
    assert b"Zero block hash oracle" in err.value.args[0]
    with pytest.raises(Revert) as err:
        deployer.deploy(boracle.address, EMPTY_ADDRESS)
    assert b"Zero veCRV oracle" in err.value.args[0]
    deployer.deploy(boracle.address, voracle.address)


def test_slope_changes_limits(vecrv_verifier):
    assert vecrv_verifier.MIN_SLOPE_CHANGES_CNT() == 4
    assert vecrv_verifier.MAX_SLOPE_CHANGES_CNT() == 24


def test_state_root_not_set(vecrv_verifier, anne):
    proofs = [[b""]]
    with boa.reverts("State root not set"):
        vecrv_verifier.verifyTotalByStateRoot(123456, rlp.encode(proofs * 2))
    with boa.reverts("State root not set"):
        vecrv_verifier.verifyBalanceByStateRoot(anne, 123456, rlp.encode(proofs * 3))


def test_number_of_proofs(vecrv_verifier, boracle, anne):
    block_number = 123
    boracle._set_state_root(block_number, b"\x01" * 32)

    proofs = [[b""]]
    for cnt in (1, 3):
        with boa.reverts("Invalid number of proofs"):
            vecrv_verifier.verifyTotalByStateRoot(block_number, rlp.encode(proofs * cnt))
    for cnt in (1, 2, 4):
        with boa.reverts("Invalid number of proofs"):
            vecrv_verifier.verifyBalanceByStateRoot(anne, block_number, rlp.encode(proofs * cnt))
