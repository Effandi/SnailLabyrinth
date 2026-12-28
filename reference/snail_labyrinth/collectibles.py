"""Collectible placement: dart-throwing and C4-orbit gem/upgrade orbits.

Implements SNAIL_LABYRINTH_TECHNICAL_SPEC.md section 3.4: `MG-20` (the
bounded dart-throwing relaxation ladder), `MG-21` (density-preset-driven
counts), and `MG-22`'s orbit-placement half (gems and upgrades placed as
whole C4 quadruples, never individually).

**Deliberately not done this increment** (see `reference/PROGRESS.md` for
the full reasoning, kept short here): `MG-22`'s single "contested orbit
on the diagonals" sub-clause (no defensible, precise geometric reading
was found -- recorded rather than guessed, `reference/OPEN_QUESTIONS.md`
OQ-16), and all of `MG-23` (the `detour()` cost formula and its on-route/
near-route/risky gem bands, the full four-part min-distance table, and
the 4x4 macro-grid uniformity check). This module uses section 3.5's own
per-size min-distance table as a stand-in for `MG-23`'s same-type spacing
in the meantime -- see `COLLECTIBLE_MIN_DISTANCE_DEFAULTS` below and
`reference/OPEN_QUESTIONS.md` OQ-15.
"""

from __future__ import annotations

from fractions import Fraction
from typing import Callable, Dict, Iterable, List, NamedTuple, Optional, Sequence, Set, Tuple

from .generator import c4_orbit, canonical_representative
from .geometry import apron_cells, hub_cells, spawns
from .rng import Pcg32, make_stream
from .tiles import Board, GridPos, Shape, TileFlags, shape_of

# MG-20: "200 darts -> decrement minDistance by 1 -> repeat to a floor of
# 1 -> place fewer and log a Tier-B warning."
DARTS_PER_LEVEL: int = 200
MIN_DISTANCE_FLOOR: int = 1

# MG-21: "Low 0.6, Med 1.0, High 1.6" -- kept as exact Fractions, never
# float, per MG-24's "no float accumulation anywhere" determinism rule.
DENSITY_FACTORS: Dict[str, Fraction] = {
    "low": Fraction(3, 5),
    "medium": Fraction(1, 1),
    "high": Fraction(8, 5),
}

# MG-21's own base counts: the GDD's "10 gems, 8 upgrades" example, which
# is also exactly medium density at N=16 (the formula's anchor point,
# `(16/16)**2 == 1`) -- "Medium at 16x16 reproduces the GDD's own examples
# exactly" (MG-21).
GEM_BASE_COUNT: int = 10
UPGRADE_BASE_COUNT: int = 8

# MG-21/MG-22: "The upgrade cap falls from 16 to 8 under D2: 8 upgrades is
# exactly 2 per snail x 4 snails."
UPGRADE_CAP: int = 8

# section 3.5's own per-size table, (gem min-dist, upgrade min-dist)
# columns, Manhattan. Used here as a direct stand-in for MG-23's same-type
# spacing formula, which disagrees with this table at N=8 for upgrades
# (max(4, N/3) gives 4, the table gives 2) -- see OPEN_QUESTIONS.md OQ-15
# for why the table, not the formula, governs until MG-23 itself lands.
COLLECTIBLE_MIN_DISTANCE_DEFAULTS: Dict[int, Tuple[int, int]] = {
    8: (2, 2),
    12: (2, 4),
    16: (2, 5),
    20: (3, 7),
    24: (3, 8),
}


def manhattan(a: GridPos, b: GridPos) -> int:
    """MG-23: "Min distance (Manhattan) applies to..." -- the distance
    metric every placement constraint in this module uses.
    """
    return abs(a.x - b.x) + abs(a.y - b.y)


class PlacementResult(NamedTuple):
    """`dart_throw_placement`'s result. `cells`: the accepted dart cells,
    in acceptance order. `shortfall`: how many fewer than `count` were
    placed -- `0` means the full count was reached; a positive value is
    `MG-20`'s "place fewer... " outcome, never an exception.
    `final_min_distance`: the min-distance level in force when the search
    stopped (either because `count` was reached, or the floor was
    exhausted) -- useful for a caller that wants to report *which* level
    the shortfall happened at.
    """

    cells: Tuple[GridPos, ...]
    shortfall: int
    final_min_distance: int


def dart_throw_placement(
    stream: Pcg32,
    candidates: Sequence[GridPos],
    count: int,
    min_distance: int,
    already_occupied: Iterable[GridPos] = (),
    expand: Callable[[GridPos], Iterable[GridPos]] = lambda c: (c,),
    darts_per_level: int = DARTS_PER_LEVEL,
    floor: int = MIN_DISTANCE_FLOOR,
) -> PlacementResult:
    """`MG-20`: the bounded dart-throwing relaxation ladder.

    "Collectible placement is dart-throwing against a min-distance
    constraint; because count x minDistance^2 can exceed board capacity
    (guaranteed at N=8), the relaxation ladder is: 200 darts -> decrement
    minDistance by 1 -> repeat to a floor of 1 -> place fewer and log a
    Tier-B warning. Never an unbounded loop, never a silent shortfall."

    Each "dart" draws one uniformly-random index into `candidates` from
    `stream` (MG-24 names "darts" as one of the genuinely sequential
    processes a real `Stream` -- not a stateless `CellHash` -- is for).
    A dart is accepted iff its cell is not already occupied and is at
    least `min_distance` (Manhattan) from every cell in the occupied set
    so far. `expand` lets a caller register more than the bare accepted
    cell as "occupied" once a dart lands -- `MG-22`'s orbit placement
    needs the *whole* C4 orbit counted as occupied for subsequent
    distance checks, not just the one seed cell that was actually thrown.

    `count <= 0` or an empty `candidates` pool returns immediately with
    the full shortfall and no placements -- never a division or an
    unbounded loop over zero candidates (`stream.next_below(0)` would
    raise, so this is checked first, not caught after the fact).
    """
    if count <= 0 or not candidates:
        return PlacementResult((), max(count, 0), min_distance)

    occupied: Set[GridPos] = set(already_occupied)
    accepted: List[GridPos] = []
    remaining = count
    d = min_distance
    final_d = d

    while remaining > 0 and d >= floor:
        thrown = 0
        while remaining > 0 and thrown < darts_per_level:
            idx = stream.next_below(len(candidates))
            cand = candidates[idx]
            thrown += 1
            if cand in occupied:
                continue
            if all(manhattan(cand, p) >= d for p in occupied):
                accepted.append(cand)
                occupied.update(expand(cand))
                remaining -= 1
        final_d = d
        if remaining == 0:
            break
        d -= 1

    return PlacementResult(tuple(accepted), remaining, final_d)


def _round_half_up(value: Fraction) -> int:
    """`round()` in `MG-21`'s formula, read as the ordinary "round half
    away from zero" over an exact `Fraction` (never a `float` -- `MG-24`:
    "no float accumulation anywhere"; Python's own `round()` is banker's
    rounding, which this project's determinism rules argue against
    relying on regardless). Only ever called with `value >= 0` here
    (a collectible count), so that is all this needs to handle. See
    `reference/OPEN_QUESTIONS.md` OQ-15.
    """
    assert value >= 0
    return int(value + Fraction(1, 2))  # Fraction truncates toward zero; floor for value >= 0.


def round_to_multiple_of_4(value: int) -> int:
    """`MG-21`: "round to nearest multiple of 4" (both gems and upgrades
    -- `MG-22`'s C4-quadruple placement has no way to consume a count
    that is not a multiple of 4). Ties (remainder exactly 2) round up,
    the same convention `_round_half_up` uses, for consistency -- see
    `reference/OPEN_QUESTIONS.md` OQ-15.
    """
    assert value >= 0
    q, r = divmod(value, 4)
    if r >= 2:
        q += 1
    return q * 4


def gem_count_for_density(density: str, n: int) -> int:
    """`MG-21`: `count = round(base x densityFactor x (N/16)**2)`, then
    rounded to the nearest multiple of 4, for gems.
    """
    factor = DENSITY_FACTORS[density]
    raw = _round_half_up(Fraction(GEM_BASE_COUNT) * factor * Fraction(n, 16) ** 2)
    return round_to_multiple_of_4(raw)


def upgrade_count_for_density(density: str, n: int) -> int:
    """`MG-21`: the same formula as `gem_count_for_density`, for upgrades,
    then capped at `UPGRADE_CAP`.
    """
    factor = DENSITY_FACTORS[density]
    raw = _round_half_up(Fraction(UPGRADE_BASE_COUNT) * factor * Fraction(n, 16) ** 2)
    return min(round_to_multiple_of_4(raw), UPGRADE_CAP)


def protected_from_collectibles(n: int) -> Set[GridPos]:
    """A hard exclusion for collectible placement: Hub, Apron, and Spawn
    cells never carry a gem or upgrade. Hub cells are `FINISH_LOCKED` and
    untargetable by every card (`GE-2`); Spawn Pads are likewise
    untargetable (`GE-8`) -- a collectible sitting on either is
    structurally nonsensical regardless of what `MG-23`'s fuller
    min-distance table (not yet implemented, see module docstring) will
    eventually also require. `MG-23`'s own `>= 2` / `>= 3` distance
    requirements from Hub/Apron/Start Pads can only ever shrink the usable
    region further than this exclusion already does, never relax it, so
    landing this now is safe to build on rather than redo later.
    """
    return set(hub_cells(n)) | set(apron_cells(n)) | set(spawns(n))


def fundamental_domain_candidates(board: Board) -> List[GridPos]:
    """One representative cell per `rho`-orbit (`generator.
    canonical_representative`, `GE-6`), excluding Hub/Apron/Spawn cells
    (`protected_from_collectibles`) and any representative whose orbit
    contains a Rock cell. `MG-22`'s orbit placement only ever needs to
    pick *one* member of each would-be C4 orbit; expanding a chosen seed
    into its full orbit is the caller's job (`generator.c4_orbit`).

    The whole orbit, not just the representative `p` itself, must be
    checked for Rock: `protected_from_collectibles`'s cells are each a
    whole orbit by construction (Hub, Apron and Spawns are all C4-
    symmetric sets, GE-1/GE-5/GE-6), but layer 3's rock accretion
    (`MG-17`) is emphatically *not* C4-symmetric -- individual cells are
    chosen by hash order, with no orbit awareness at all. A representative
    can therefore be open while one of its three rotated siblings is a
    Rock; placing the orbit anyway would silently drop a collectible onto
    a Rock cell the instant the board has gone through layer 3. (Found by
    this increment's own integration test against `generate_board`'s full
    pipeline, not by inspection -- see `reference/PROGRESS.md`.)

    Ordered exactly as `board.all_cells()` yields them (row-major) --
    candidate *order* is a fixed, reproducible index space that
    `dart_throw_placement`'s stream draws into; the stream itself is the
    only source of randomness here (`MG-24`).
    """
    n = board.n
    protected = protected_from_collectibles(n)
    result: List[GridPos] = []
    for p in board.all_cells():
        if canonical_representative(p, n) != p:
            continue
        if p in protected:
            continue
        if any(shape_of(board.mask_at(q)) == Shape.ROCK for q in c4_orbit(p, n)):
            continue
        result.append(p)
    return result


class CollectibleLayout(NamedTuple):
    """`place_collectible_orbits`'s result: every placed cell (already a
    full C4 expansion, not the bare seeds), and each category's
    `MG-20`-style shortfall in *item* count (`PlacementResult.shortfall`
    is in *orbit* count; this is that value x4, so a caller sees the same
    unit the `*_total` arguments were given in).
    """

    gem_cells: Tuple[GridPos, ...]
    upgrade_cells: Tuple[GridPos, ...]
    gem_shortfall: int
    upgrade_shortfall: int


def place_collectible_orbits(
    board: Board,
    root_key: int,
    gem_total: int,
    upgrade_total: int,
    gem_min_distance: int,
    upgrade_min_distance: int,
) -> CollectibleLayout:
    """`MG-22`: "Place orbits, not individual items." `gem_total` and
    `upgrade_total` must already be resolved to a multiple of 4 (e.g. via
    `gem_count_for_density`/`upgrade_count_for_density`, or
    `round_to_multiple_of_4` directly for a `custom` total) -- every
    placement here is a whole C4 orbit, never a partial one, so a
    non-multiple-of-4 total has no legal result and is rejected outright
    rather than silently truncated.

    Upgrades are placed first, then gems with every placed upgrade cell
    excluded from the gem candidate pool -- the one structural rule this
    increment enforces between the two categories (a cell cannot hold
    both), short of `MG-23`'s own cross-type distance rule (`>= 1`, not
    yet implemented; excluding the exact cell already satisfies `>= 1`
    for the identical-cell case, which is the only case `>=1` actually
    forbids, so nothing further is missing for *that* specific bound).

    Sets `TileFlags.HAS_SLOT` on every upgrade cell and
    `TileFlags.HAS_GEM` on every gem cell.
    """
    if gem_total % 4 != 0 or upgrade_total % 4 != 0:
        raise ValueError(
            "gem_total and upgrade_total must each be a multiple of 4 "
            "(MG-22: placement is whole C4 orbits only)"
        )

    n = board.n
    domain = fundamental_domain_candidates(board)

    upgrade_stream = make_stream(root_key, "upgrades")
    upgrade_result = dart_throw_placement(
        upgrade_stream,
        domain,
        upgrade_total // 4,
        upgrade_min_distance,
        expand=lambda c: c4_orbit(c, n),
    )
    upgrade_cells: List[GridPos] = []
    for seed in upgrade_result.cells:
        upgrade_cells.extend(c4_orbit(seed, n))
    occupied_by_upgrades = set(upgrade_cells)

    gem_domain = [c for c in domain if c not in occupied_by_upgrades]
    gem_stream = make_stream(root_key, "gems")
    gem_result = dart_throw_placement(
        gem_stream,
        gem_domain,
        gem_total // 4,
        gem_min_distance,
        expand=lambda c: c4_orbit(c, n),
    )
    gem_cells: List[GridPos] = []
    for seed in gem_result.cells:
        gem_cells.extend(c4_orbit(seed, n))

    for cell in upgrade_cells:
        board.add_flags(cell, TileFlags.HAS_SLOT)
    for cell in gem_cells:
        board.add_flags(cell, TileFlags.HAS_GEM)

    return CollectibleLayout(
        tuple(gem_cells),
        tuple(upgrade_cells),
        gem_result.shortfall * 4,
        upgrade_result.shortfall * 4,
    )


def generate_collectibles(
    board: Board,
    root_key: int,
    density: str = "custom",
    gem_total: Optional[int] = None,
    upgrade_total: Optional[int] = None,
) -> CollectibleLayout:
    """Convenience pipeline: resolve `MG-21`'s counts for `density`, look
    up this board size's same-type min distances
    (`COLLECTIBLE_MIN_DISTANCE_DEFAULTS`), and place both orbits
    (`MG-22`) via `place_collectible_orbits`.

    `density="custom"` (the default, matching the shipped config default
    at section 10.2) requires `gem_total`/`upgrade_total` to be supplied
    directly; they are still rounded to the nearest multiple of 4
    (and the upgrade total capped) before placement -- `MG-22`'s orbit
    placement has no other way to consume a count that is not already a
    multiple of 4 (`reference/OPEN_QUESTIONS.md` OQ-15). For `low`/
    `medium`/`high`, `gem_total`/`upgrade_total` must be left `None` --
    the density formula is the sole authority for the count in that mode
    (`MG-21`), and supplying both would be two authorities silently
    disagreeing.
    """
    n = board.n
    if density == "custom":
        if gem_total is None or upgrade_total is None:
            raise ValueError("density='custom' requires gem_total and upgrade_total")
        gem_total = round_to_multiple_of_4(gem_total)
        upgrade_total = min(round_to_multiple_of_4(upgrade_total), UPGRADE_CAP)
    else:
        if gem_total is not None or upgrade_total is not None:
            raise ValueError(
                f"density={density!r} computes its own totals (MG-21); "
                "do not also pass gem_total/upgrade_total"
            )
        gem_total = gem_count_for_density(density, n)
        upgrade_total = upgrade_count_for_density(density, n)

    gem_min_distance, upgrade_min_distance = COLLECTIBLE_MIN_DISTANCE_DEFAULTS[n]
    return place_collectible_orbits(
        board, root_key, gem_total, upgrade_total, gem_min_distance, upgrade_min_distance
    )
