"""
Deploy crosschain veCRV through CreateX with mined salts: the same addresses on every network.

- Ethereum: `deploy_delegate()`, VecrvDelegate (CREATE2, the address depends on the bytecode).
  DEPLOYER owns it until current delegations are copied, then hands it over to the DAO.
- Other networks: `deploy(ownership_dao)`, VecrvOracle and its verifiers (CREATE3).
  DEPLOYER grants verifier roles and hands the admin role over to the ownership agent of the network.

Run from the repository root.
"""

import boa
import boa_solidity
from eth_abi import abi
from proof import VECRV_DELEGATE

DEPLOYER = "0x24101eB532e8D37388a444d0C7B528E735FD3D6E"
VECRV_ORACLE = "0xB0057b00e0151010AB6a45fEbF2a664198A7baFb"  # v1.1.0
VECRV_VERIFIER = "0x5eA1B005c25A4E83F273EF60D231177c5807f910"
DELEGATION_VERIFIER = "0x5eA1DE1e350607391E08b445CC1298583A321c2d"
# Salts are bound to DEPLOYER (first 20 bytes) and have no cross-chain protection (zero byte).
# VecrvDelegate needs a new one after any change of its bytecode or constructor arguments.
SALTS = {
    VECRV_DELEGATE: "24101eb532e8d37388a444d0c7b528e735fd3d6e000000000000020005873057",
    VECRV_ORACLE: "24101eb532e8d37388a444d0c7b528e735fd3d6e000000000000070010a654ca",
    VECRV_VERIFIER: "24101eb532e8d37388a444d0c7b528e735fd3d6e00000000000003001514a583",
    DELEGATION_VERIFIER: "24101eb532e8d37388a444d0c7b528e735fd3d6e0000000000000900015f0898",
}

CREATE_X = "0xba5Ed099633D3B313e4D5F7bdc1305d3c28ba5Ed"
CREATE_X_ABI = """[
    {"inputs": [{"name": "salt", "type": "bytes32"}, {"name": "initCode", "type": "bytes"}],
     "name": "deployCreate2", "outputs": [{"name": "newContract", "type": "address"}],
     "stateMutability": "payable", "type": "function"},
    {"inputs": [{"name": "salt", "type": "bytes32"}, {"name": "initCode", "type": "bytes"}],
     "name": "deployCreate3", "outputs": [{"name": "newContract", "type": "address"}],
     "stateMutability": "payable", "type": "function"}
]"""
# BlockOracle of https://github.com/curvefi/blockhash-oracle, same address on every network,
# see scripts/deployment/deployment_state.json there
BLOCK_ORACLE = "0x92C093c93D77d02A232228A3Cd0c734D8EaFCE01"
SOLIDITY_COMPILER_ARGS = {
    "solc_version": "0.8.18",
    "optimize": True,
    "optimize_runs": 200,
    "evm_version": "paris",
    "import_remappings": "hamdiallam/Solidity-RLP@2.0.7=./node_modules/solidity-rlp",
}


def _deploy(address, initcode, create3=True):
    """Deploy at `address`, skip if it is already there."""
    assert boa.env.eoa == DEPLOYER, "Salts are bound to DEPLOYER"
    if not boa.env.get_code(address):
        assert boa.env.get_code(CREATE_X), "No CreateX on this network"
        createx = boa.loads_abi(CREATE_X_ABI, name="CreateX").at(CREATE_X)
        create = createx.deployCreate3 if create3 else createx.deployCreate2
        deployed = create(bytes.fromhex(SALTS[address]), initcode)
        assert deployed == address, f"{deployed} instead of {address}: mine a new salt"
    return address


def deploy_delegate():
    delegate = boa.load_partial("contracts/vecrv/VecrvDelegate.vy")
    initcode = delegate.compiler_data.bytecode + abi.encode(["address"], [DEPLOYER])
    return delegate.at(_deploy(VECRV_DELEGATE, initcode, create3=False))


def deploy(ownership_dao):
    assert boa.env.get_code(BLOCK_ORACLE), "No BlockOracle on this network"
    assert boa.env.get_code(ownership_dao), "No ownership agent on this network"

    voracle = boa.load_partial("contracts/vecrv/VecrvOracle.vy")
    voracle = voracle.at(
        _deploy(VECRV_ORACLE, voracle.compiler_data.bytecode + abi.encode(["address"], [DEPLOYER]))
    )
    args = abi.encode(["address", "address"], [BLOCK_ORACLE, VECRV_ORACLE])
    for name, address in [
        ("VecrvVerifier", VECRV_VERIFIER),
        ("DelegationVerifier", DELEGATION_VERIFIER),
    ]:
        verifier = boa_solidity.load_partial_solc(
            f"contracts/vecrv/verifiers/{name}.sol", compiler_args=SOLIDITY_COMPILER_ARGS
        )
        _deploy(address, verifier.bytecode + args)

    admin = voracle.DEFAULT_ADMIN_ROLE()
    if voracle.hasRole(admin, DEPLOYER):
        voracle.grantRole(voracle.BALANCE_VERIFIER(), VECRV_VERIFIER)
        voracle.grantRole(voracle.TOTAL_VERIFIER(), VECRV_VERIFIER)
        voracle.grantRole(voracle.DELEGATION_VERIFIER(), DELEGATION_VERIFIER)
        voracle.grantRole(admin, ownership_dao)
        voracle.revokeRole(admin, DEPLOYER)
    assert voracle.hasRole(admin, ownership_dao) and not voracle.hasRole(admin, DEPLOYER)
    return voracle
