"""Tile mask algebra and shape derivation.

Spec rules covered: TM-1 (coordinates), TM-2 (direction bits and rotation),
TM-3 (mask is the only source of truth; shape/rotation are derived), TM-4
(Rock Blocker is mask 0), TM-5 (rotation no-ops on Rock/Cross; CW == CCW on
Straight).

Everything here is integer arithmetic on a 4-bit mask and is deliberately
free of any grid/board concept (that lives in grid.py).
"""
from __future__ import annotations

import enum
from typing import Dict, Tuple

# TM-2: directions are a 4-bit mask, screen-clockwise bit order, so rotation
# is a bit-rotate with no lookup table.
N = 1
E = 2
S = 4
W = 8
DIRS: Tuple[int, ...] = (N, E, S, W)
DIR_NAMES: Dict[int, str] = {N: "N", E: "E", S: "S", W: "W"}

# TM-1: cells are (x, y), x increasing East, y increasing South.
DELTA: Dict[int, Tuple[int, int]] = {N: (0, -1), E: (1, 0), S: (0, 1), W: (-1, 0)}

_MASK_MIN, _MASK_MAX = 0, 0xF


def validate_mask(m: object) -> None:
    """Raise ValueError unless m is an int opening mask in [0, 15]."""
    if not isinstance(m, int) or isinstance(m, bool) or not (_MASK_MIN <= m <= _MASK_MAX):
        raise ValueError(f"mask must be an integer in [0, 15], got {m!r}")


def validate_dir(d: object) -> None:
    """Raise ValueError unless d is a single-bit direction (N/E/S/W)."""
    if not isinstance(d, int) or isinstance(d, bool) or d not in DIRS:
        raise ValueError(f"direction must be one of N/E/S/W, got {d!r}")


def popcount(m: int) -> int:
    """Number of open directions in a mask."""
    validate_mask(m)
    return bin(m).count("1")


def cw(m: int) -> int:
    """TM-2: screen-clockwise rotation, N->E->S->W->N.

    Verified against the spec's worked example: cw(N|S) == E|W.
    """
    validate_mask(m)
    return ((m << 1) | (m >> 3)) & _MASK_MAX


def ccw(m: int) -> int:
    """TM-2: screen-counter-clockwise rotation, the inverse of cw()."""
    validate_mask(m)
    return ((m >> 1) | (m << 3)) & _MASK_MAX


def opp(d: int) -> int:
    """TM-2: opposite direction. Defined for a single-bit direction only."""
    validate_dir(d)
    return ((d << 2) | (d >> 2)) & _MASK_MAX


def orbit(m: int) -> Tuple[int, ...]:
    """TM-2/TM-3: distinct masks reachable from m by repeated cw(),
    in rotation order with duplicates removed (orbit(m) = distinct[m, cw(m),
    cw^2(m), cw^3(m)]).
    """
    validate_mask(m)
    result = []
    cur = m
    for _ in range(4):
        if cur not in result:
            result.append(cur)
        cur = cw(cur)
    return tuple(result)


class Shape(enum.Enum):
    """TM-3: the six tile shapes. Always derived from a mask, never stored."""

    ROCK = "ROCK"
    DEAD_END = "DEAD_END"
    STRAIGHT = "STRAIGHT"
    ELBOW = "ELBOW"
    TEE = "TEE"
    CROSS = "CROSS"


def shape(m: int) -> Shape:
    """TM-3: shape(m), derived purely from popcount and, for the popcount-2
    case, whether the mask is collinear (Straight) or not (Elbow).
    """
    validate_mask(m)
    p = popcount(m)
    if p == 0:
        return Shape.ROCK  # TM-4: Rock Blocker is mask 0, not a separate type.
    if p == 1:
        return Shape.DEAD_END
    if p == 3:
        return Shape.TEE
    if p == 4:
        return Shape.CROSS
    # p == 2: collinear (N-S or E-W) is Straight, anything else is Elbow.
    return Shape.STRAIGHT if m in (N | S, E | W) else Shape.ELBOW


# TM-3: one canonical representative mask per shape. The canonical T-Junction
# (mask 7 = N|E|S) is named by its *missing* direction (W), per TM-3's rule
# that naming a T-Junction by what it is missing is the only unambiguous
# naming.
CANONICAL_MASK: Dict[Shape, int] = {
    Shape.ROCK: 0,
    Shape.DEAD_END: N,
    Shape.STRAIGHT: N | S,
    Shape.ELBOW: N | E,
    Shape.TEE: N | E | S,
    Shape.CROSS: N | E | S | W,
}

# TM-3: distinct-rotation count per shape is len() of these orbits
# (1, 4, 2, 4, 4, 1 -- sums to 16, one per mask).
_SHAPE_ORBITS: Dict[Shape, Tuple[int, ...]] = {
    s: orbit(base) for s, base in CANONICAL_MASK.items()
}


def orientation_of(m: int) -> int:
    """Index of m within its shape's canonical orbit.

    Together with shape(m), this is one half of the TM-3 bijection
    mask <-> (shape, rotation): going mask -> (shape, orientation).
    """
    validate_mask(m)
    return _SHAPE_ORBITS[shape(m)].index(m)


def mask_for(shape_: Shape, orientation: int) -> int:
    """The other half of the TM-3 bijection: (shape, orientation) -> mask.

    `orientation` is taken modulo the shape's own distinct-rotation count,
    matching how MG-2's ori(c) (any value in [0,3]) indexes a shape whose
    orbit may be shorter than 4 (Straight: 2; Rock/Cross: 1).
    """
    family = _SHAPE_ORBITS[shape_]
    return family[orientation % len(family)]
