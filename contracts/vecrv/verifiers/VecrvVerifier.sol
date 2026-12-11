// SPDX-License-Identifier: MIT
pragma solidity 0.8.18;

import "./VecrvVerifierCore.sol";
import {RLPReader} from "hamdiallam/Solidity-RLP@2.0.7/contracts/RLPReader.sol";
import {StateProofVerifier as Verifier} from "../../xdao/contracts/libs/StateProofVerifier.sol";

interface IBlockHashOracle {
    function get_block_hash(uint256 _number) external view returns (bytes32);
    function get_state_root(uint256 _number) external view returns (bytes32);
}

contract VecrvVerifier is VecrvVerifierCore {
    using RLPReader for bytes;
    using RLPReader for RLPReader.RLPItem;

    address public immutable BLOCK_HASH_ORACLE;

    /// @param _block_hash_oracle Oracle of Ethereum block hashes and state roots
    /// @param _vecrv_oracle veCRV oracle to push verified values to
    constructor(address _block_hash_oracle, address _vecrv_oracle)
        VecrvVerifierCore(_vecrv_oracle)
    {
        require(_block_hash_oracle != address(0), "Zero block hash oracle");
        BLOCK_HASH_ORACLE = _block_hash_oracle;
    }

    /// @notice Update total supply and balance of `_user` using block hash from the oracle
    /// @param _user User to verify balance for
    /// @param _block_header_rlp The RLP-encoded block header
    /// @param _proof_rlp RLP list of [account proof, total proofs, balance proofs]
    function verifyBalanceByBlockHash(
        address _user,
        bytes memory _block_header_rlp,
        bytes memory _proof_rlp
    ) external {
        RLPReader.RLPItem[] memory proofs = _proof_rlp.toRlpItem().toList();
        require(proofs.length == 3, "Invalid number of proofs");
        (bytes32 storage_root, uint256 block_number) = _extractAccountStorageRoot(_block_header_rlp, proofs[0]);

        _updateTotal(storage_root, block_number, proofs[1].toList());
        _updateBalance(_user, storage_root, block_number, proofs[2].toList());
    }

    /// @notice Update total supply and balance of `_user` using state root from the oracle
    /// @param _user User to verify balance for
    /// @param _block_number Number of the block to use state root hash
    /// @param _proof_rlp RLP list of [account proof, total proofs, balance proofs]
    function verifyBalanceByStateRoot(
        address _user,
        uint256 _block_number,
        bytes memory _proof_rlp
    ) external {
        RLPReader.RLPItem[] memory proofs = _proof_rlp.toRlpItem().toList();
        require(proofs.length == 3, "Invalid number of proofs");
        bytes32 state_root = IBlockHashOracle(BLOCK_HASH_ORACLE).get_state_root(_block_number);
        require(state_root != bytes32(0), "State root not set");
        bytes32 storage_root = _extractAccountStorageRoot(state_root, proofs[0]);

        _updateTotal(storage_root, _block_number, proofs[1].toList());
        _updateBalance(_user, storage_root, _block_number, proofs[2].toList());
    }

    /// @notice Update total supply using block hash from the oracle
    /// @param _block_header_rlp The RLP-encoded block header
    /// @param _proof_rlp RLP list of [account proof, total proofs]
    function verifyTotalByBlockHash(
        bytes memory _block_header_rlp,
        bytes memory _proof_rlp
    ) external {
        RLPReader.RLPItem[] memory proofs = _proof_rlp.toRlpItem().toList();
        require(proofs.length == 2, "Invalid number of proofs");
        (bytes32 storage_root, uint256 block_number) = _extractAccountStorageRoot(_block_header_rlp, proofs[0]);

        _updateTotal(storage_root, block_number, proofs[1].toList());
    }

    /// @notice Update total supply using state root from the oracle
    /// @param _block_number Number of the block to use state root hash
    /// @param _proof_rlp RLP list of [account proof, total proofs]
    function verifyTotalByStateRoot(
        uint256 _block_number,
        bytes memory _proof_rlp
    ) external {
        RLPReader.RLPItem[] memory proofs = _proof_rlp.toRlpItem().toList();
        require(proofs.length == 2, "Invalid number of proofs");
        bytes32 state_root = IBlockHashOracle(BLOCK_HASH_ORACLE).get_state_root(_block_number);
        require(state_root != bytes32(0), "State root not set");
        bytes32 storage_root = _extractAccountStorageRoot(state_root, proofs[0]);

        _updateTotal(storage_root, _block_number, proofs[1].toList());
    }

    /// @dev Check block header against the oracle and extract storage root of VotingEscrow
    function _extractAccountStorageRoot(
        bytes memory _block_header_rlp,
        RLPReader.RLPItem memory account_proof
    ) internal view returns (bytes32, uint256) {
        Verifier.BlockHeader memory block_header = Verifier.parseBlockHeader(_block_header_rlp);
        require(block_header.hash != bytes32(0), "Invalid blockhash");
        require(
            block_header.hash == IBlockHashOracle(BLOCK_HASH_ORACLE).get_block_hash(block_header.number),
            "Blockhash mismatch"
        );
        return (_extractAccountStorageRoot(block_header.stateRootHash, account_proof), block_header.number);
    }
}
