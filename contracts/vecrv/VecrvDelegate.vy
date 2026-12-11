# pragma version 0.4.0
# pragma evm-version cancun
"""
@title L2 veCRV delegation
@notice Handles veCRV delegation to use new addresses on other networks
@dev Delegation is one-to-one per chain and always holds
        delegation_from[chain][A] == B != 0  <=>  delegation_to[chain][B] == A != 0
    `delegation_from` is read by `DelegationVerifier` through storage proofs,
    it must stay at slot 1. EVM version is pinned because older ones shift storage by one slot.
    Consumers on other networks remember the balance (gauges do), so every new delegation
    can leave an outdated boost behind. `cooldown` limits how often an address can do it.
@license MIT
@author curve.fi
@custom:version 0.1.0
@custom:security security@curve.fi
"""

from snekmate.auth import ownable

initializes: ownable
exports: (
    ownable.transfer_ownership,
    ownable.owner,
)


event AllowDelegation:
    _chain_id: indexed(uint256)
    _to: indexed(address)
    _from: indexed(address)


event Delegate:
    _chain_id: indexed(uint256)
    _from: indexed(address)
    _to: indexed(address)


event SetCooldown:
    _cooldown: uint256


MAX_COOLDOWN: public(constant(uint256)) = 4 * 7 * 86400

# [chain id][address from] -> address to
delegation_from: HashMap[uint256, HashMap[address, address]]
# [chain id][address to] -> address from
delegation_to: HashMap[uint256, HashMap[address, address]]
# [chain id][address to] -> the only address allowed to delegate to `to`
allowed_from: public(HashMap[uint256, HashMap[address, address]])

# Minimum time between `delegate` calls of one address for one chain
cooldown: public(uint256)
# [chain id][address from] -> timestamp of the last `delegate` call
delegated_at: public(HashMap[uint256, HashMap[address, uint256]])

version: public(constant(String[8])) = "0.1.0"


@deploy
def __init__(_owner: address):
    """
    @param _owner Owner that can set delegations for non-reachable addresses and the cooldown
        (the DAO; the deployer while current delegations are copied)
    """
    assert _owner != empty(address), "Zero owner"

    ownable.__init__()
    ownable._transfer_ownership(_owner)

    self.cooldown = 3600
    log SetCooldown(3600)


@external
@view
def delegated(_chain_id: uint256, _from: address) -> address:
    """
    @notice Get address the balance of `_from` is delegated to
    @param _chain_id Chain ID to check for
    @param _from Address of delegator
    @return Destination address of delegation, `_from` itself if there is none
    """
    addr: address = self.delegation_from[_chain_id][_from]
    if addr == empty(address):
        addr = _from
    return addr


@external
@view
def delegator(_chain_id: uint256, _to: address) -> address:
    """
    @notice Get address delegating balance to `_to`
    @param _chain_id Chain ID to check for
    @param _to Address of delegated to
    @return Address of delegator, `_to` itself if there is none
    """
    addr: address = self.delegation_to[_chain_id][_to]
    if addr == empty(address):
        addr = _to
    return addr


@external
@view
def delegation_allowed(_chain_id: uint256, _from: address, _to: address) -> bool:
    """
    @notice Check whether `_from` is allowed to delegate to `_to`
    @param _chain_id Chain ID to check for
    @param _from Address of delegator
    @param _to Address of delegated to
    @return True if `_from` can call `delegate` to `_to` now
    """
    return (
        _from not in [empty(address), _to]
        and self.allowed_from[_chain_id][_to] == _from
        and not self._in_cooldown(_chain_id, _from)
    )


@view
def _in_cooldown(_chain_id: uint256, _from: address) -> bool:
    delegated_at: uint256 = self.delegated_at[_chain_id][_from]
    return delegated_at != 0 and block.timestamp < delegated_at + self.cooldown


def _undelegate(_chain_id: uint256, _from: address):
    to: address = self.delegation_from[_chain_id][_from]
    if to == empty(address):
        return

    self.delegation_from[_chain_id][_from] = empty(address)
    self.delegation_to[_chain_id][to] = empty(address)
    log Delegate(_chain_id, _from, empty(address))


def _delegate(_chain_id: uint256, _from: address, _to: address):
    # Keep delegation one-to-one: free both sides before linking them
    self._undelegate(_chain_id, _from)  # previous target of `_from`
    self._undelegate(_chain_id, self.delegation_to[_chain_id][_to])  # previous delegator of `_to`

    self.delegation_from[_chain_id][_from] = _to
    self.delegation_to[_chain_id][_to] = _from
    log Delegate(_chain_id, _from, _to)


@external
def allow_delegation(_chain_id: uint256, _from: address):
    """
    @notice Allow `_from` to delegate veCRV balance to your address
    @dev Permission is for a single `delegate` call. Existing delegation to your address is kept
        until `_from` delegates, use `reject_delegation` to remove it.
    @param _chain_id Chain ID to allow for
    @param _from Address allowed to delegate, zero address to withdraw the permission
    """
    self.allowed_from[_chain_id][msg.sender] = _from
    log AllowDelegation(_chain_id, msg.sender, _from)


@external
def delegate(_chain_id: uint256, _to: address):
    """
    @notice Delegate veCRV balance to another address
    @dev Replaces your current delegation and the one currently set to `_to`.
        Use `undelegate` to revoke, it is available at any time.
        The next `delegate` for the same chain is available after `cooldown`.
    @param _chain_id Chain ID where to set
    @param _to Address to delegate to, must have allowed the caller
    """
    assert _to != msg.sender, "Self delegation"
    assert self.allowed_from[_chain_id][_to] == msg.sender, "Not allowed"
    assert not self._in_cooldown(_chain_id, msg.sender), "Cooldown"

    self.delegated_at[_chain_id][msg.sender] = block.timestamp
    self.allowed_from[_chain_id][_to] = empty(address)
    self._delegate(_chain_id, msg.sender, _to)


@external
def undelegate(_chain_id: uint256):
    """
    @notice Revoke delegation of your veCRV balance
    @param _chain_id Chain ID where to revoke
    """
    self._undelegate(_chain_id, msg.sender)


@external
def reject_delegation(_chain_id: uint256):
    """
    @notice Remove delegation currently set to your address
    @param _chain_id Chain ID where to remove
    """
    self._undelegate(_chain_id, self.delegation_to[_chain_id][msg.sender])


@external
def delegate_from(_chain_id: uint256, _from: address, _to: address):
    """
    @notice DAO-owned method to set delegation for non-reachable addresses
    @dev Not limited to non-reachable addresses: overrides any delegation of `_from` and to `_to`.
        Not limited by `cooldown`.
    @param _chain_id Chain ID where to set
    @param _from Address that delegates
    @param _to Address balance being delegated to, zero address to revoke
    """
    ownable._check_owner()
    assert _from != empty(address), "Zero from"

    if _to == empty(address):
        self._undelegate(_chain_id, _from)
        return

    assert _to not in [_from, self], "Bad target"
    self._delegate(_chain_id, _from, _to)


@external
def set_cooldown(_cooldown: uint256):
    """
    @notice Set minimum time between `delegate` calls of one address for one chain
    @param _cooldown Time in seconds, applies to delegations already made as well
    """
    ownable._check_owner()
    assert _cooldown <= MAX_COOLDOWN, "Too long"

    self.cooldown = _cooldown
    log SetCooldown(_cooldown)
