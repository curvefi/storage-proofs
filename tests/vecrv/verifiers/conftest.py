import pytest
import boa
import boa_solidity

COMPILER_ARGS = {
    "optimize": True,
    "optimize_runs": 200,
    "import_remappings": "hamdiallam/Solidity-RLP@2.0.7=./node_modules/solidity-rlp",
}


@pytest.fixture(scope="module")
def load_verifier():
    def load(name):
        return boa_solidity.load_partial_solc(
            f"contracts/vecrv/verifiers/{name}.sol", compiler_args=COMPILER_ARGS
        )

    return load


@pytest.fixture(scope="module")
def delegation_verifier(admin, boracle, voracle, load_verifier):
    with boa.env.prank(admin):
        return load_verifier("DelegationVerifier").deploy(boracle.address, voracle.address)


@pytest.fixture(scope="module")
def vecrv_verifier(admin, boracle, voracle, load_verifier):
    with boa.env.prank(admin):
        return load_verifier("VecrvVerifier").deploy(boracle.address, voracle.address)
