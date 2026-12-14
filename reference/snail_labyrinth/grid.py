"""Grid storage and connectivity.

Spec rules covered: TM-1 (coordinates, index formula), TM-6 (full grid
state: mask/flags/version), TM-8 (connectivity is mutual), TM-9 (the
border is a virtual solid ring; off-grid is Rock, no wrapping).

TM-7 (derive rendering yaw from the mask, never accumulate) and TM-9's
rendering requirement (capped border stubs) are engine/rendering concerns
with no headless-testable behaviour and are intentionally not modelled
here. TM-10 (rotating a border tile is legal whenever the mask changes,
even if effective connectivity does not) is a legality statement consumed
by the card system's no-op rule (CD-8); it needs no grid-level code and
will be exercised by that increment's tests instead.
"""
from __future__ import annotations

from typing import List, Optional, Tuple

from .tiles import DIRS, DELTA, opp, validate_mask

GridPos = Tuple[int, int]

# TM-6: flags byte. Bits beyond mask that a cell may carry. No rule in this
# increment sets or reads these; they are declared now because TM-6 defines
# them as part of the one authoritative grid struct, and later rule groups
# (GE-2 FINISH_LOCKED, GE-8 SPAWN_PAD, MG-* HAS_GEM/HAS_SLOT, MG-17
# ROCK_PROTECTED) set them on the same array rather than inventing a second.
FLAG_FINISH_LOCKED = 1 << 0
FLAG_SPAWN_PAD = 1 << 1
FLAG_HAS_GEM = 1 << 2
FLAG_HAS_SLOT = 1 << 3
FLAG_ROCK_PROTECTED = 1 << 4

_VERSION_MASK = 0xFFFF  # TM-6: version is u16.


class Grid:
    """TM-6: `mask[N*N]`, `flags[N*N]`, `version[N*N]`.

    `mask` is authoritative. `version` increments on every mutation (used
    for concurrency later, MP-6); it is maintained here but not yet
    consumed by any rule.
    """

    __slots__ = ("n", "mask", "flags", "version")

    def __init__(self, n: int, mask: Optional[List[int]] = None):
        if not isinstance(n, int) or n <= 0:
            raise ValueError(f"grid size must be a positive integer, got {n!r}")
        self.n = n
        size = n * n
        if mask is None:
            self.mask: List[int] = [0] * size
        else:
            if len(mask) != size:
                raise ValueError(f"mask length must be {size} (n*n), got {len(mask)}")
            for m in mask:
                validate_mask(m)
            self.mask = list(mask)
        self.flags: List[int] = [0] * size
        self.version: List[int] = [0] * size

    def in_bounds(self, pos: GridPos) -> bool:
        x, y = pos
        return 0 <= x < self.n and 0 <= y < self.n

    def idx(self, pos: GridPos) -> int:
        """TM-1: index i = y*N + x."""
        x, y = pos
        return y * self.n + x

    def mask_at(self, pos: GridPos) -> int:
        """TM-9: off-grid is Rock (mask 0); there is no wrapping."""
        if not self.in_bounds(pos):
            return 0
        return self.mask[self.idx(pos)]

    def set_mask(self, pos: GridPos, value: int) -> None:
        validate_mask(value)
        if not self.in_bounds(pos):
            raise ValueError(f"cannot set mask off-grid at {pos!r}")
        i = self.idx(pos)
        self.mask[i] = value
        self.version[i] = (self.version[i] + 1) & _VERSION_MASK

    def bump_version(self, pos: GridPos) -> None:
        i = self.idx(pos)
        self.version[i] = (self.version[i] + 1) & _VERSION_MASK


def pos_add(pos: GridPos, d: int) -> GridPos:
    dx, dy = DELTA[d]
    return (pos[0] + dx, pos[1] + dy)


def connected(grid: Grid, a: GridPos, d: int) -> bool:
    """TM-8: a and (a + delta(d)) are connected iff *both* open toward
    each other. A one-sided opening is a wall.
    """
    if grid.mask_at(a) & d == 0:
        return False
    b = pos_add(a, d)
    return grid.mask_at(b) & opp(d) != 0


def usable_exits(grid: Grid, a: GridPos) -> int:
    """TM-8: usableExits is the only connectivity primitive the rest of the
    game needs.
    """
    result = 0
    for d in DIRS:
        if connected(grid, a, d):
            result |= d
    return result
