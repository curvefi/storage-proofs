## About
Gauges allow users to [boost rewards](https://resources.curve.fi/reward-gauges/boosting-your-crv-rewards/) using veCRV.
This project extends the same mechanism to other networks, enabling cross-chain functionality for veCRV.

## UX
### Update balance
Users must first update their balance on the desired Layer-2 (L2) network.
This is achieved by providing an Ethereum State Proof based on the available block hash or state root.
Detailed instructions for this process are available in the [`scripts`](../../scripts/vecrv) directory.
Since the nature of blockhash feeds varies across networks, regular updates are essential to maintain accurate data.
The architecture ensures these updates occur automatically, with a maximum frequency of once per week,
reducing manual effort.

### Delegate veCRV
Certain Ethereum addresses may not be accessible from other networks (e.g., [yCRV](https://etherscan.io/address/0x52f541764E6e90eeBc5c21Ff570De0e2D63766B6)).
To work around this limitation, you can delegate your veCRV balance to a new address.

#### **Delegation Steps**
1. Call `.allow_delegation(CHAIN_ID, delegator)` from your target contract to let `delegator` delegate to it on the desired chain.
   The permission is for this address only and is spent by its `.delegate()` call.
2. From the address holding veCRV (`delegator`), call `.delegate(CHAIN_ID, target)` to delegate your balance to the target address.
3. Verify the delegation on the destination chain (one whose `CHAIN_ID` you used above) with the provided [script](../../scripts/vecrv).

To stop delegating call `.undelegate(CHAIN_ID)` from the address holding veCRV,
or `.reject_delegation(CHAIN_ID)` from the target. Both need to be verified on the destination chain as well.

#### **Important Notes**
- Delegations are managed via the **VecrvDelegate Contract** ([`VecrvDelegate.vy`](VecrvDelegate.vy)) on Ethereum mainnet, which acts as a centralized entity for delegations.
- Delegations are **one-to-one mappings**; positions cannot be merged across multiple addresses.
  A new delegation replaces the previous one of the delegator and the previous one to the target.
- Delegations are not transitive: if A delegates to B and B delegates to C, then C uses the balance of B, B uses the balance of A and A has none.
  A target's own balance is not used while someone delegates to it.
- After `delegate` the next one for the same chain is available after `cooldown()` (1 hour by default, set by the DAO).
  `undelegate` works at any time, so a mistake can be revoked at once.
  Gauges keep the boost of the previous target until its working balance is refreshed, the cooldown limits how fast such targets can be produced.
- If calls cannot be made from specific addresses, it is possible to initiate a DAO vote to configure delegation (`.delegate_from()`).
  The DAO can override any delegation.

### Gauges
Here are a few technical details to consider:
- Certain gauges may require a `.update_voting_escrow()` call to retrieve the latest contract information.
- Your working balance is influenced by the gauge’s total supply. To ensure optimal rewards, it is recommended to call `.user_checkpoint(addr)` after new deposits.

## Integration
`VecrvOracle` mirrors `VotingEscrow` for boosting. Consider the following before using it elsewhere:
- **Values are only as fresh as the last proof.** Nothing forces updates; a balance and the total supply can be proven at different blocks.
  Anyone can submit a proof for any address.
- **Not a snapshot.** A balance can move to another address by a delegation proof within one transaction.
  A consumer that remembers the value (as gauges do with working balances) must allow refreshing it for any user (`kick`-like method),
  otherwise the same veCRV can be counted for the delegator before the proof and for the target after it.
  Do not use it for voting or as collateral.
  `ChildGauge` of `curve-xchain-factory` has no `kick`, but anyone can refresh the working balance of any address
  by depositing 1 wei of LP token for it (`deposit(1, addr)`) or transferring 1 wei of the gauge token to it.
  Until someone does it, the working balance stays, also after the lock has expired or the delegation has moved away.
- **`kick` support.** `user_point_history__ts(addr, user_point_epoch(addr))` is the same call gauges on Ethereum use in `kick`.
  Here it is not earlier than `balance_ts(addr)`: the first timestamp of this chain after the last proof that moved
  `balanceOf(addr)` in a step (new lock of the address or of its delegator, change of delegation).
  It is later than any checkpoint made before that proof, so the strict check of Ethereum gauges (`ts > last checkpoint`) works.
  Do not combine this timestamp with `bias` and `slope` of the raw point to compute a balance.
  The other raw getters (`user_point_epoch`, `user_point_history`, `locked`) return data of the address itself, without delegation.
- **Total supply is frozen after `supply_horizon()`.** Slope changes are proven for 4–24 weeks after the week of the last proven point.
  After that `totalSupply()` stops decaying while balances keep doing so, so every share is understated until a new total is proven.
- **No history.** `balanceOf` and `totalSupply` revert for timestamps before the last proven point; `balanceOfAt`/`totalSupplyAt` are not available.
  A proof of a point with a timestamp later than the L2 `block.timestamp` reverts with `Future point`, so provers should retry
  once the L2 clock passes it.
  Before the first proof both return 0.
- **Updates are linearized by Ethereum block number** shared by balances, total supply and delegations:
  a proof for an older block than the last accepted one reverts, so provers should retry with a fresh block.
- `get_last_user_slope` returns the last slope even if the lock has expired, as on Ethereum.

## Deployment
All contracts are deployed through [CreateX](https://github.com/pcaversaccio/createx) with mined salts (`scripts/vecrv/deploy.py`),
so the addresses are the same on every network:

| Contract | Address |
|---|---|
| `VecrvDelegate` v0.1.0 (Ethereum only) | `0xDe1e6a7E82F04eaB7Cd8b77739dde98f558b6Eac` |
| `VecrvOracle` v1.1.0 | `0xB0057b00e0151010AB6a45fEbF2a664198A7baFb` |
| `VecrvVerifier` | `0x5eA1B005c25A4E83F273EF60D231177c5807f910` |
| `DelegationVerifier` | `0x5eA1DE1e350607391E08b445CC1298583A321c2d` |

- `VecrvDelegate`: `CREATE2`, so any change of its bytecode needs a new salt and address. It is owned by the deployer
  until current delegations are copied from the previous version, then handed over to the DAO.
- `VecrvOracle`, `VecrvVerifier`, `DelegationVerifier`: `CREATE3` with salts bound to the deployer.
  Constructor arguments do not depend on the network: the oracle is administered by the deployer,
  who grants verifier roles and hands the admin role over to the ownership agent of the network.
  Verifiers read block hashes from `BlockOracle` (`0x92C093c93D77d02A232228A3Cd0c734D8EaFCE01`, see `deployment_state.json` of blockhash-oracle),
  which has the same address everywhere.
  Child gauge factories switch to the new oracle with `set_voting_escrow` by DAO votes.
  The oracle is compiled for `paris`, so the same bytecode (and CREATE3 address) runs on networks without `PUSH0`/`MCOPY`.
