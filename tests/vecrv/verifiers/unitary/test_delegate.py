import pytest
import rlp
import boa

from scripts.vecrv.proof import serialize_proofs
from tests.conftest import EMPTY_ADDRESS
from tests.shared.verifier import get_block_and_proofs


@pytest.fixture(scope="module", autouse=True)
def set_delegate(delegate, admin, anne, leo):
    with boa.env.prank(admin):
        delegate.delegate_from(boa.env.evm.chain.chain_id, anne, leo)


def test_by_blockhash(delegation_verifier, delegate, delegate_slots, boracle, voracle, anne, leo):
    block_header, proofs = get_block_and_proofs([(delegate, delegate_slots(anne))])
    boracle._set_block_hash(block_header.block_number, block_header.hash)

    block_header_rlp = rlp.encode(block_header)
    proofs_rlp = serialize_proofs(proofs[0])
    delegation_verifier.verifyDelegationByBlockHash(anne, block_header_rlp, proofs_rlp)

    assert voracle.eval(f"self.delegation_from[{anne}]") == leo
    assert voracle.eval(f"self.delegation_to[{leo}]") == anne


def test_by_stateroot(delegation_verifier, delegate, delegate_slots, boracle, voracle, anne, leo):
    block_header, proofs = get_block_and_proofs([(delegate, delegate_slots(anne))])
    boracle._set_state_root(block_header.block_number, block_header.state_root)

    delegation_verifier.verifyDelegationByStateRoot(
        anne,
        block_header.block_number,
        serialize_proofs(proofs[0]),
    )

    assert voracle.eval(f"self.delegation_from[{anne}]") == leo
    assert voracle.eval(f"self.delegation_to[{leo}]") == anne


def test_revoke(delegation_verifier, delegate, delegate_slots, boracle, voracle, anne):
    """Revoked delegation is an empty slot, it is proven as zero address"""
    with boa.env.anchor():
        with boa.env.prank(anne):
            delegate.undelegate(boa.env.evm.chain.chain_id)
        boa.env.time_travel(blocks=1)

        block_header, proofs = get_block_and_proofs([(delegate, delegate_slots(anne))])
        boracle._set_state_root(block_header.block_number, block_header.state_root)
        delegation_verifier.verifyDelegationByStateRoot(
            anne,
            block_header.block_number,
            serialize_proofs(proofs[0]),
        )

        assert voracle.eval(f"self.delegation_from[{anne}]") == EMPTY_ADDRESS


def test_wrong_user(delegation_verifier, delegate, delegate_slots, boracle, anne, leo):
    """Proof of one address can not be used for another"""
    block_header, proofs = get_block_and_proofs([(delegate, delegate_slots(anne))])
    boracle._set_state_root(block_header.block_number, block_header.state_root)

    with boa.reverts():
        delegation_verifier.verifyDelegationByStateRoot(
            leo,
            block_header.block_number,
            serialize_proofs(proofs[0]),
        )


def test_state_root_not_set(delegation_verifier, delegate, delegate_slots, anne):
    block_header, proofs = get_block_and_proofs([(delegate, delegate_slots(anne))])

    with boa.reverts("State root not set"):
        delegation_verifier.verifyDelegationByStateRoot(
            anne,
            block_header.block_number + 1000,
            serialize_proofs(proofs[0]),
        )


def test_number_of_proofs(delegation_verifier, delegate, delegate_slots, boracle, anne):
    block_header, proofs = get_block_and_proofs([(delegate, delegate_slots(anne))])
    boracle._set_state_root(block_header.block_number, block_header.state_root)

    account_proof, slot_proof = serialize_proofs(proofs[0], encode=False)
    for bad_proofs in ([account_proof], [account_proof, slot_proof, slot_proof]):
        with boa.reverts("Invalid number of proofs"):
            delegation_verifier.verifyDelegationByStateRoot(
                anne,
                block_header.block_number,
                rlp.encode(bad_proofs),
            )
