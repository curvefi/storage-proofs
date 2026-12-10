import boa
import boa_solidity
import pytest

import rlp

from scripts.xgov.proof import serialize_proofs
from tests.shared.verifier import get_block_and_proofs
from tests.xgov.conftest import CHAIN_ID
from tests.xgov.verifier.unitary.conftest import NONCES, MESSAGES


def verify(verifier, broadcaster, boracle, verifier_slots, i, nonce):
    block_header, proofs = get_block_and_proofs([(broadcaster, verifier_slots(2**i, CHAIN_ID, nonce))])
    boracle._set_block_hash(block_header.block_number, block_header.hash)
    verifier.verifyMessagesByBlockHash(2**i, MESSAGES[i], rlp.encode(block_header), serialize_proofs(proofs[0]))
    return [log for log in verifier.get_logs() if type(log).__name__ == "Verify"]


@pytest.mark.parametrize("i", [0, 1, 2])
@pytest.mark.parametrize("expired", [False, True])
def test_verify_event(verifier, broadcaster, relayer, boracle, verifier_slots, i, expired):
    if expired:
        boa.env.time_travel(seconds=broadcaster.deadline(2**i, CHAIN_ID, 0) - boa.env.timestamp + 1)
    relayer.renew_values()
    (event,) = verify(verifier, broadcaster, boracle, verifier_slots, i, 0)

    assert (event.agent, event.nonce, event.executed) == (2**i, 0, not expired)
    assert [(m.target, m.data) for m in event.messages] == MESSAGES[i]
    assert (relayer.agent() == 2**i) == (not expired)


@pytest.mark.parametrize("i", [1, 2])
def test_initial_nonce(admin, broadcaster, relayer, boracle, verifier_slots, i):
    """A verifier replacing another one starts from the nonce it is given."""
    nonces = [0, 0, 0]
    nonces[i] = NONCES[i]
    with boa.env.prank(admin):
        verifier = boa_solidity.load_partial_solc(
            "contracts/xgov/verifiers/MessageDigestVerifier.sol",
            compiler_args={
                "optimize": True,
                "optimize_runs": 200,
                "import_remappings": "hamdiallam/Solidity-RLP@2.0.7=./node_modules/solidity-rlp",
            },
        ).deploy(boracle.address, relayer.address, nonces)
    assert [verifier.nonce(2**j) for j in range(3)] == nonces
    assert verifier.BROADCASTER() == broadcaster.address

    with boa.reverts():  # earlier messages are left out
        verify(verifier, broadcaster, boracle, verifier_slots, i, NONCES[i] - 1)
    relayer.renew_values()
    (event,) = verify(verifier, broadcaster, boracle, verifier_slots, i, NONCES[i])
    assert (event.nonce, event.executed) == (NONCES[i], True)
    assert verifier.nonce(2**i) == NONCES[i] + 1
    assert relayer.messages() == MESSAGES[i]
