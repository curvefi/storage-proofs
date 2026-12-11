# pragma version 0.4.0
# pragma evm-version paris
"""
@title L2 Voting Escrow Oracle
@notice Handles veCRV balance (mainly for boosting)
@dev Values are mirrored from Ethereum through storage proofs and are only as fresh as the last
    update. Total supply is extrapolated only up to `supply_horizon` and stays frozen afterwards,
    so every share of veCRV is understated until new values are proven.
    EVM version is pinned to `paris`, so the same bytecode (and CREATE3 address) runs on networks
    without `PUSH0`/`MCOPY`.
@license MIT
@author curve.fi
@custom:version 1.1.0
@custom:security security@curve.fi
"""

from snekmate.auth import access_control

initializes: access_control
exports: (
    access_control.supportsInterface,
    access_control.hasRole,
    access_control.DEFAULT_ADMIN_ROLE,
    access_control.grantRole,
    access_control.revokeRole,
    access_control.renounceRole,
    access_control.getRoleAdmin,
)


event UpdateTotal:
    _epoch: uint256
    _block_number: uint256


event UpdateBalance:
    _user: indexed(address)
    _user_point_epoch: uint256
    _block_number: uint256


event Delegate:
    _from: indexed(address)
    _to: indexed(address)
    _block_number: uint256


struct LockedBalance:
    amount: int128
    end: uint256


struct Point:
    bias: int128
    slope: int128
    ts: uint256
    blk: uint256


WEEK: constant(uint256) = 86400 * 7
SLOPE_CHANGES_CNT: constant(uint256) = 24  # 6 months

BALANCE_VERIFIER: public(constant(bytes32)) = keccak256("BALANCE_VERIFIER")
TOTAL_VERIFIER: public(constant(bytes32)) = keccak256("TOTAL_VERIFIER")
DELEGATION_VERIFIER: public(constant(bytes32)) = keccak256("DELEGATION_VERIFIER")

epoch: public(uint256)
point_history: public(HashMap[uint256, Point])

user_point_epoch: public(HashMap[address, uint256])
user_point_history: public(HashMap[address, HashMap[uint256, Point]])

locked: public(HashMap[address, LockedBalance])
slope_changes: public(HashMap[uint256, int128])
# Timestamp up to which slope changes are proven, total supply is frozen afterwards
supply_horizon: public(uint256)
total_block_number: public(uint256)  # Ethereum block of the last total supply update

# Delegation is one-to-one:
#     delegation_from[A] == B != 0  <=>  delegation_to[B] == A != 0
delegation_from: HashMap[address, address]  # [address from] -> address to
delegation_to: HashMap[address, address]  # [address to] -> address from
# First timestamp of this chain after the last proof that moved `balanceOf()` of the address
# in a step: new point of the address it reads from or change of that address by delegation
balance_ts: public(HashMap[address, uint256])

last_block_number: public(uint256)

name: public(constant(String[64])) = "Vote-escrowed CRV"
symbol: public(constant(String[32])) = "veCRV"
decimals: public(constant(uint256)) = 18

version: public(constant(String[8])) = "1.1.0"


@deploy
def __init__(_admin: address):
    """
    @param _admin Address that grants verifier roles, expected to hand the role over to the DAO
    """
    assert _admin != empty(address), "Zero admin"

    # All roles are administered by `DEFAULT_ADMIN_ROLE` by default
    access_control.__init__()
    if _admin != msg.sender:  # e.g. deployed through a factory
        access_control._grant_role(access_control.DEFAULT_ADMIN_ROLE, _admin)
        access_control._revoke_role(access_control.DEFAULT_ADMIN_ROLE, msg.sender)


### Getter methods


@view
def _balanceOf(user: address, timestamp: uint256) -> uint256:
    epoch: uint256 = self.user_point_epoch[user]
    if epoch == 0:
        return 0

    last_point: Point = self.user_point_history[user][epoch]
    last_point.bias -= last_point.slope * convert(
        timestamp - last_point.ts, int128
    )  # dev: timestamp before the last proven point
    if last_point.bias < 0:
        return 0

    return convert(last_point.bias, uint256)


@external
@view
def delegated(_from: address) -> address:
    """
    @notice Get address the balance of `_from` is delegated to
    @param _from Address of delegator
    @return Destination address of delegation, `_from` itself if there is none
    """
    addr: address = self.delegation_from[_from]
    if addr == empty(address):
        addr = _from
    return addr


@external
@view
def delegator(_to: address) -> address:
    """
    @notice Get address delegating balance to `_to`
    @param _to Address of delegated to
    @return Address of delegator, `_to` itself if there is none
    """
    addr: address = self.delegation_to[_to]
    if addr == empty(address):
        addr = _to
    return addr


@view
def _get_user_after_delegation(_user: address) -> address:
    user: address = self.delegation_to[_user]
    if user == empty(address):
        if self.delegation_from[_user] not in [empty(address), _user]:  # only delegation out
            return empty(address)
        user = _user
    return user


@view
@external
def balanceOf(_user: address, _timestamp: uint256 = block.timestamp) -> uint256:
    """
    @notice Get veCRV balance of user
    @dev Reverts for timestamps before the last proven point of the user
    @param _user Address of the user
    @param _timestamp Timestamp for the balance check
    @return Balance of user
    """
    user: address = self._get_user_after_delegation(_user)
    if user == empty(address):
        return 0
    return self._balanceOf(user, _timestamp)


@view
@external
def totalSupply(_timestamp: uint256 = block.timestamp) -> uint256:
    """
    @notice Calculate total voting power
    @dev Reverts for timestamps before the last proven point.
        Slope changes are known only up to `supply_horizon`, the value stays frozen afterwards.
        This overstates total supply compared to decaying balances until a new update is proven.
    @param _timestamp Timestamp at which to check totalSupply
    @return Total supply
    """
    last_point: Point = self.point_history[self.epoch]
    timestamp: uint256 = min(_timestamp, self.supply_horizon)
    t_i: uint256 = (last_point.ts // WEEK) * WEEK
    # `supply_horizon` is at most SLOPE_CHANGES_CNT + 1 weeks away from `t_i`
    for i: uint256 in range(SLOPE_CHANGES_CNT + 1):
        t_i += WEEK

        d_slope: int128 = 0
        if t_i > timestamp:
            t_i = timestamp
        else:
            d_slope = self.slope_changes[t_i]
        last_point.bias -= last_point.slope * convert(
            t_i - last_point.ts, int128
        )  # dev: timestamp before the last proven point
        if t_i == timestamp:
            break

        last_point.slope += d_slope
        last_point.ts = t_i

    if last_point.bias < 0:
        return 0

    return convert(last_point.bias, uint256)


@external
@view
def get_last_user_slope(_addr: address) -> int128:
    """
    @notice Get the most recently recorded rate of voting power decrease for `addr`
    @param _addr Address of the user wallet
    @return Value of the slope
    """
    user: address = self._get_user_after_delegation(_addr)
    if user == empty(address):
        return 0
    uepoch: uint256 = self.user_point_epoch[user]
    return self.user_point_history[user][uepoch].slope


@external
@view
def user_point_history__ts(_addr: address, _epoch: uint256) -> uint256:
    """
    @notice Get timestamp of `_addr`'s checkpoint, same method as in VotingEscrow
    @dev For the last epoch of `_addr` the value is not earlier than `balance_ts`,
        so a gauge can re-checkpoint (`kick`) an address after a proof moved its balance:
        new point of the address or of its delegator, or a change of delegation.
        `balance_ts` is the time of this chain and is later than any checkpoint
        made before the proof, including the ones in the same block.
    @param _addr User wallet
    @param _epoch User epoch number
    @return Timestamp of the checkpoint
    """
    ts: uint256 = self.user_point_history[_addr][_epoch].ts
    if _epoch == self.user_point_epoch[_addr]:
        ts = max(ts, self.balance_ts[_addr])
    return ts


@external
@view
def locked__end(_addr: address) -> uint256:
    """
    @notice Get timestamp when `_addr`'s lock finishes
    @param _addr User wallet
    @return Epoch time of the lock end
    """
    user: address = self._get_user_after_delegation(_addr)
    if user == empty(address):
        return 0
    return self.locked[user].end


### Verifiers' update methods


@external
def update_balance(
    _user: address,
    _user_point_epoch: uint256,
    _user_point_history: Point,
    _locked: LockedBalance,
    _block_number: uint256,
):
    """
    @notice Update user balance
    @param _user Address of the user to verify for
    @param _user_point_epoch Last `_user`s checkpointed epoch
    @param _user_point_history Last `_user`s point history
    @param _locked `_user`s locked balance
    @param _block_number Block number at which values hold true, used to linearize updates
    """
    access_control._check_role(BALANCE_VERIFIER, msg.sender)
    assert self.last_block_number <= _block_number, "Outdated update"
    assert _user_point_history.ts <= block.timestamp, "Future point"  # keeps `balanceOf()` callable

    if _user_point_epoch != self.user_point_epoch[_user]:  # new point, not a repeated proof
        reader: address = self.delegation_from[_user]  # address that shows balance of `_user`
        if reader == empty(address):
            reader = _user
        self.balance_ts[reader] = block.timestamp + 1

    self.user_point_epoch[_user] = _user_point_epoch
    self.user_point_history[_user][_user_point_epoch] = _user_point_history
    self.locked[_user] = _locked
    self.last_block_number = _block_number

    log UpdateBalance(_user, _user_point_epoch, _block_number)


@external
def update_total(
    _epoch: uint256,
    _point_history: Point,
    _slope_changes: DynArray[int128, SLOPE_CHANGES_CNT],
    _block_number: uint256,
):
    """
    @notice Update VotingEscrow global values
    @param _epoch Current epoch in VotingEscrow contract
    @param _point_history Last epoch point history
    @param _slope_changes Slope changes for upcoming weeks, starting from the first week
        after `_point_history.ts`
    @param _block_number Block number at which values hold true, used to linearize updates
    """
    access_control._check_role(TOTAL_VERIFIER, msg.sender)
    assert self.last_block_number <= _block_number, "Outdated update"
    assert _point_history.ts <= block.timestamp, "Future point"  # keeps `totalSupply()` callable

    self.epoch = _epoch
    self.point_history[_epoch] = _point_history

    start_time: uint256 = WEEK + (_point_history.ts // WEEK) * WEEK
    for i: uint256 in range(len(_slope_changes), bound=SLOPE_CHANGES_CNT):
        self.slope_changes[start_time + WEEK * i] = _slope_changes[i]
    # Slope is known until the first week without proven change.
    # Entries left behind it by updates for previous blocks are never read.
    horizon: uint256 = start_time + WEEK * len(_slope_changes)
    if _block_number == self.total_block_number:
        # Same Ethereum state: number of slope changes is chosen by the prover,
        # a shorter proof must not discard changes already proven for this block
        horizon = max(horizon, self.supply_horizon)
    self.supply_horizon = horizon
    self.total_block_number = _block_number
    self.last_block_number = _block_number

    log UpdateTotal(_epoch, _block_number)


@external
def update_delegation(_from: address, _to: address, _block_number: uint256):
    """
    @notice Update veCRV balance delegation
    @dev Block number is used to linearize updates.
        Delegation on Ethereum is one-to-one, so a link to `_to` proves that its previous
        delegator does not delegate to it anymore. This keeps the mapping consistent
        for any order of proofs.
    @param _from Address being delegated
    @param _to Address delegated to, zero address if delegation is revoked
    @param _block_number Block number at which delegation holds true
    """
    access_control._check_role(DELEGATION_VERIFIER, msg.sender)
    assert self.last_block_number <= _block_number, "Outdated update"
    assert _from != empty(address), "Zero from"
    assert _to != _from, "Self delegation"

    prev_to: address = self.delegation_from[_from]
    if prev_to != _to:  # proof of the link already known changes nothing
        if prev_to != empty(address):  # revoke previous delegation
            self.delegation_to[prev_to] = empty(address)
            self.balance_ts[prev_to] = block.timestamp + 1

        if _to != empty(address):
            prev_from: address = self.delegation_to[_to]
            if prev_from != empty(address):  # outdated delegation to `_to`
                self.delegation_from[prev_from] = empty(address)
                self.balance_ts[prev_from] = block.timestamp + 1
                log Delegate(prev_from, empty(address), _block_number)
            self.delegation_to[_to] = _from
            self.balance_ts[_to] = block.timestamp + 1
        self.delegation_from[_from] = _to
        self.balance_ts[_from] = block.timestamp + 1
    self.last_block_number = _block_number

    log Delegate(_from, _to, _block_number)
