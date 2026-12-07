"""The symmetry/misorientation repair loop.

Implements SNAIL_LABYRINTH_TECHNICAL_SPEC.md section 3.3: `MG-19`.

"for iter in 1..256:
    C, P = solveAll()                        # costs + optimal paths
    if MG-11 and MG-14 hold: return OK
    hi = argmax C ; lo = argmin C
    candidates = sorted(P[hi] \\ P[lo])        # cells only the slow spawn uses
    apply the single edit minimising (max C / min C), from:
        1. re-orient a cell          (cheapest, try first)
        2. retype ELBOW <-> TEE      (never create a DEADEND)
        3. revert one accreted rock segment
    if no edit improves the ratio: break
return REJECT -> retry with AttemptKey(i+1)"

## A gap the literal pseudocode leaves open, and how this module reads it

`solveAll()`'s own `C, P` are only defined for a spawn that already has a
route (`TransitGraph.solve_cost_with_path` returns `None` otherwise), but
`MG-19`'s own stated job (`reference/PROGRESS.md`, increment 6) explicitly
includes closing "residual block-free disconnection from misoriented
tiles" -- i.e. a spawn that currently has *no* `G_T` route at all (a real
`MG-6` failure, not merely an `MG-11`/`MG-14` fairness gap). The pseudocode
has no branch for "a spawn is unreachable", because `argmax C`/`P[hi]`
presuppose every spawn already has a finite `C` and a path to subtract
`P[lo]` from.

This module treats the two situations as sequential phases of the same
loop rather than inventing a parallel rule:

1. **Reachability phase** (some spawn's `solve_cost_with_path` is `None`):
   target the lowest-hash unreachable spawn. `TM-12`'s `carries()` already
   depends only on shape, never on current rotation -- re-orienting a cell
   can **never** change which spawns a shape can reach (`G_T`'s edges are
   rotation-invariant by construction), so vocabulary item 1 is a no-op for
   this phase and only item 2 (retype) can ever restore reachability here.
   Candidates are `ELBOW` cells sitting on the boundary between the target
   spawn's reachable cell set and the rest of the board (a generalisation
   of `repair.py`'s own "frontier" pattern, from frontier *Dead Ends*
   specifically to frontier *Elbows* generally) -- retyping one to a `TEE`
   is unconditionally safe for every spawn's reachability (a `TEE`'s orbit
   is a strict superset of the `ELBOW`'s: `TM-11`'s table has `TEE` always
   carrying, `ELBOW` only turning), so the only thing worth checking is
   whether it actually grows the *target* spawn's reachable set.
2. **Fairness phase** (every spawn reachable, but `MG-11`/`MG-14` fail):
   the pseudocode exactly as written -- `hi = argmax C`, `lo = argmin C`,
   candidates = `P[hi] \\ P[lo]`, vocabulary items 1 (re-orient) then 2
   (retype `ELBOW` -> `TEE`), each kept only if it strictly improves the
   `(unreachable_count, ratio)` score.

Both phases share one cell-edit budget (`capped at 3% of cells`) and the
same protected-cell exclusion (`never touches Hub/Apron/StartPads`).

Vocabulary item 3, "revert one accreted rock segment", **is implemented**
as of this increment (it was deferred in the previous one -- see
`reference/PROGRESS.md`'s history section for that increment's own
reasoning). It needs `generator.generate_layer3` to report which cells
each *accepted* accretion attempt touched and what they were before --
`generator.RockSegment` is exactly that record, threaded through
`repair_balance`'s new `rock_segments` parameter down to
`_repair_fairness_step`. See `reference/OPEN_QUESTIONS.md` OQ-12 for the
full reasoning, including why this item only ever belongs in the
fairness phase (never phase 1 -- layer 3's own accept condition already
guarantees a rock segment can never be the *cause* of a spawn becoming
unreachable) and why reverting a segment, like items 1 and 2, needs no
separate `MG-7` re-check.

`repair_balance` is now wired into `generator`'s pipeline via
`generate_balanced_board`, below -- the real, full generator entry point,
including `MG-19`'s own stated retry-on-reject ("return REJECT -> retry
with AttemptKey(i+1)"). `generator.generate_board` itself is left
unchanged (`MG-17` layers 1-3 + `MG-18` only, no `MG-19`): every existing
test of it is written against exactly that scope, and `OQ-12` records why
a new function was added alongside it rather than changing it in place.

Vocabulary item 1 ("retype ELBOW <-> TEE") is read here as upgrade-only
(`ELBOW` -> `TEE`), never the reverse: `TEE` -> `ELBOW` can only ever
*remove* carried pairs, i.e. it could narrow the fast spawn's route rather
than widen the slow spawn's, which is not how any other repair/accretion
rule in this codebase behaves (`MG-18`, layer 3's accept/revert: "only ever
helps or does nothing"). See `reference/OPEN_QUESTIONS.md` OQ-11.
"""

from __future__ import annotations

from collections import Counter
from typing import Dict, Iterable, List, NamedTuple, Optional, Set, Tuple

from .generator import RockSegment, generate_layer3, generate_layers_1_and_2
from .geometry import apron_cells, hub_cells, spawns
from .repair import repair_dead_ends
from .rng import attempt_key, cell_hash
from .tiles import ALL_DIRS, Board, GridPos, Shape, cw, delta, shape_of
from .transit import SolveCost, TransitGraph

SolveResult = Optional[Tuple[SolveCost, List[GridPos]]]

# MG-2: "2 card-actions" of MG-14's spread bound, in the same r_milli units
# ACT_MILLI already uses (one full card-action == 1000 milli).
MG14_SPREAD_MILLI = 2000

# MG-11: "max C / min C <= 1.15" == "max_c * 20 <= min_c * 23", cross
# multiplied to stay in exact integers (MG-2: "all generator arithmetic is
# integer") rather than dividing.
_MG11_NUM = 23
_MG11_DEN = 20


def solve_all(board: Board, hub: Iterable[GridPos], spawn_cells: Iterable[GridPos]) -> Dict[GridPos, SolveResult]:
    """`MG-19`'s `solveAll()`: `(SolveCost, path)` per spawn, or `None` for
    a spawn with no `G_T` route at all."""
    graph = TransitGraph(board)
    hub_list = list(hub)
    return {s: graph.solve_cost_with_path(s, hub_list) for s in spawn_cells}


def mg11_holds(results: Dict[GridPos, SolveResult]) -> bool:
    """`MG-11`: `max C / min C <= 1.15` across the 4 spawns. Undefined (and
    therefore `False`) if any spawn is outright unreachable -- there is no
    finite ratio to bound in that case; that is `MG-6`'s job, not `MG-11`'s.
    """
    if any(r is None for r in results.values()):
        return False
    costs = [r[0].c_milli for r in results.values() if r is not None]  # type: ignore[union-attr]
    return max(costs) * _MG11_DEN <= min(costs) * _MG11_NUM


def mg14_holds(results: Dict[GridPos, SolveResult]) -> bool:
    """`MG-14`: `|R(s) - mean R| <= 2` card-actions. Cross-multiplied by the
    spawn count to stay in exact integers: `|r*n - total| <= 2000*n` is
    `|r - total/n| <= 2000` without ever dividing.
    """
    if any(r is None for r in results.values()):
        return False
    r_values = [r[0].r_milli for r in results.values() if r is not None]  # type: ignore[union-attr]
    n = len(r_values)
    total = sum(r_values)
    return all(abs(v * n - total) <= MG14_SPREAD_MILLI * n for v in r_values)


def _score(results: Dict[GridPos, SolveResult]) -> Tuple[int, Optional[int], Optional[int]]:
    """`(unreachable_count, max_c_milli, min_c_milli)`. Fewer unreachable
    spawns always wins; among equally-(un)reachable boards, a lower
    `max/min` ratio wins. `max_c`/`min_c` are `None` exactly when
    `unreachable_count > 0`, since no ratio is defined then.
    """
    unreachable = sum(1 for r in results.values() if r is None)
    if unreachable:
        return (unreachable, None, None)
    costs = [r[0].c_milli for r in results.values() if r is not None]  # type: ignore[union-attr]
    return (0, max(costs), min(costs))


def _score_better(a: Tuple[int, Optional[int], Optional[int]], b: Tuple[int, Optional[int], Optional[int]]) -> bool:
    """Is score `a` strictly better than score `b`? Ratio comparison is
    cross-multiplied to avoid floats (MG-2)."""
    if a[0] != b[0]:
        return a[0] < b[0]
    if a[0] > 0:
        return False  # both still have unreachable spawns; no ratio to compare yet
    a_max, a_min = a[1], a[2]
    b_max, b_min = b[1], b[2]
    assert a_max is not None and a_min is not None and b_max is not None and b_min is not None
    if a_min <= 0 or b_min <= 0:
        return a_max < b_max  # degenerate guard; a real spawn is never cost 0 unless it starts in HUB
    return a_max * b_min < b_max * a_min


def _reach_cells(board: Board, spawn_cell: GridPos) -> Set[GridPos]:
    """Every cell reachable from `spawn_cell` over `G_T` (TM-12), including
    `spawn_cell` itself -- the snail's own resting cell is trivially
    "reachable" even when it has no onward departures.
    """
    nodes = TransitGraph(board).reachable_node_set(spawn_cell)
    return {spawn_cell} | {node.cell for node in nodes}


def _tee_masks_containing(elbow_mask: int) -> List[int]:
    """The 2 `TEE` masks that are a strict superset of this `ELBOW`'s 2
    openings -- add exactly one of its 2 missing directions."""
    missing = [d for d in ALL_DIRS if not (elbow_mask & d)]
    return [elbow_mask | d for d in missing]


def _frontier_elbow_candidates(board: Board, reach_cells: Set[GridPos]) -> List[GridPos]:
    """Every `ELBOW` cell that sits on the boundary of `reach_cells`: an
    `ELBOW`, on either side of the boundary, with at least one grid
    neighbour on the *other* side. Generalises `repair.find_frontier_dead_ends`'s
    "frontier" concept from Dead Ends specifically to Elbows generally
    (module docstring, phase 1).
    """
    result = []
    for cell in board.all_cells():
        if shape_of(board.mask_at(cell)) != Shape.ELBOW:
            continue
        in_reach = cell in reach_cells
        for d in ALL_DIRS:
            neighbour = cell + delta(d)
            if not board.in_bounds(neighbour):
                continue
            if (neighbour in reach_cells) != in_reach:
                result.append(cell)
                break
    return result


def _try_retype_elbow_to_tee(board: Board, cell: GridPos, improves) -> bool:
    """Vocabulary item 2: try both `ELBOW -> TEE` retypes of `cell`, in
    fixed direction order; keep the first that satisfies `improves()`, else
    leave `cell` exactly as it was. Never a no-op gamble on reachability:
    a `TEE`'s orbit is a strict superset of an `ELBOW`'s (`TM-11`), so this
    can never *remove* a carried pair for any spawn, only add one -- "never
    create a DEADEND" holds trivially since the result always has 3
    openings.
    """
    original = board.mask_at(cell)
    if shape_of(original) != Shape.ELBOW:
        return False
    for candidate_mask in _tee_masks_containing(original):
        board.set_mask(cell, candidate_mask)
        if improves():
            return True
        board.set_mask(cell, original)
    return False


def _try_reorient(board: Board, cell: GridPos, protected: Set[GridPos], improves) -> bool:
    """Vocabulary item 1: try `cell`'s other 1-3 rotations in place. Changes
    only the card-action cost of using this tile from its current facing,
    never which shapes any spawn can reach (`TM-12`: `carries()` depends
    only on shape) -- so this exists purely for the fairness phase, never
    the reachability phase (module docstring).
    """
    if cell in protected:
        return False
    original = board.mask_at(cell)
    current = original
    for _ in range(3):
        current = cw(current)
        if current == original:
            break  # shape's rotation period exhausted (e.g. Straight, Cross)
        board.set_mask(cell, current)
        if improves():
            return True
    board.set_mask(cell, original)
    return False


def _try_revert_rock_segment(board: Board, segment: RockSegment, protected: Set[GridPos], improves) -> bool:
    """Vocabulary item 3: undo one whole previously-accreted rock segment
    (every cell in it back to its pre-accretion mask, `generator.
    RockSegment.original_masks`), kept only if it satisfies `improves()`.

    A no-op (returns `False` without touching the board) if any cell in
    the segment is not currently Rock -- either it was already reverted
    by an earlier iteration, or (should not happen by construction: layer
    3 never rocks a protected cell) a cell is protected. Both guards exist
    for the same reason every other vocabulary item validates its own
    applicability before touching the board, not because either case is
    expected in practice.

    Needs no separate `MG-7` (two-vertex-disjoint-routes) re-check, for
    the same reason `_try_retype_elbow_to_tee` does not: restoring a
    segment's pre-accretion masks can only ever *add* carried direction
    pairs back (it is the literal inverse of layer 3's own accretion,
    which only ever rocked a segment after confirming `MG-6` and `MG-7`
    both still held), never remove one -- monotonically connectivity-
    improving, like every other edit this module ever keeps.
    """
    if any(cell in protected for cell in segment.cells):
        return False
    if any(shape_of(board.mask_at(cell)) != Shape.ROCK for cell in segment.cells):
        return False
    before = {cell: board.mask_at(cell) for cell in segment.cells}
    for cell, original in zip(segment.cells, segment.original_masks):
        board.set_mask(cell, original)
    if improves():
        return True
    for cell, m in before.items():
        board.set_mask(cell, m)
    return False


def _repair_reachability_step(
    board: Board, root_key: int, target_spawn: GridPos, protected: Set[GridPos]
) -> Optional[GridPos]:
    """Phase 1 of one loop iteration: try to grow `target_spawn`'s `G_T`
    reachable set by retyping one frontier `ELBOW` to a `TEE`. Returns the
    edited cell, or `None` if no candidate helped.
    """
    reach = _reach_cells(board, target_spawn)
    before = len(reach)
    candidates = sorted(
        (c for c in _frontier_elbow_candidates(board, reach) if c not in protected),
        key=lambda c: cell_hash(root_key, "balance", c.x, c.y),
    )

    def improves() -> bool:
        return len(_reach_cells(board, target_spawn)) > before

    for c in candidates:
        if _try_retype_elbow_to_tee(board, c, improves):
            return c
    return None


def _repair_fairness_step(
    board: Board,
    root_key: int,
    hub: List[GridPos],
    spawn_cells: List[GridPos],
    results: Dict[GridPos, SolveResult],
    protected: Set[GridPos],
    rock_segments: Optional[Iterable[RockSegment]] = None,
) -> Optional[GridPos]:
    """Phase 2 of one loop iteration: `MG-19`'s literal pseudocode body
    for items 1-2, plus item 3 ("revert one accreted rock segment") tried
    separately afterward. Returns the edited cell, or `None` if no
    candidate/edit improved the score.

    Item 3 cannot be driven by the same `candidates = sorted(P[hi] \\
    P[lo])` source as items 1 and 2: a Rock cell is never part of any
    spawn's shortest path (`TransitGraph` never routes through `mask ==
    0`), so a rock segment can never appear in `P[hi]` to begin with --
    the literal pseudocode's one candidate-generation line has no way to
    surface it. This function tries every recorded segment in
    `rock_segments` directly (deterministic hash order, keyed by its
    first cell) once the path-driven items 1-2 have both failed for every
    path candidate, rather than filtering segments by path membership
    (which would silently make item 3 unreachable). See
    `reference/OPEN_QUESTIONS.md` OQ-12.

    The returned cell is the *candidate* `c` from `hi_path - lo_path` for
    items 1-2, or a reverted segment's first cell for item 3 -- in every
    case, one `GridPos` standing in for "this edit", matching
    `edits_applied`'s existing convention of counting loop iterations,
    not raw cells touched (a reverted segment can touch more than one
    cell in a single counted edit) -- see `reference/OPEN_QUESTIONS.md`
    OQ-12.
    """
    hi = max(results, key=lambda s: results[s][0].c_milli)  # type: ignore[union-attr, index]
    lo = min(results, key=lambda s: results[s][0].c_milli)  # type: ignore[union-attr, index]
    hi_path = set(results[hi][1])  # type: ignore[index]
    lo_path = set(results[lo][1])  # type: ignore[index]

    usage: Counter = Counter()
    for r in results.values():
        for c in r[1]:  # type: ignore[union-attr, index]
            usage[c] += 1

    candidates = sorted(
        (c for c in (hi_path - lo_path) if c not in protected and usage[c] < 3),
        key=lambda c: cell_hash(root_key, "balance", c.x, c.y),
    )
    baseline = _score(results)

    def improves() -> bool:
        new_results = solve_all(board, hub, spawn_cells)
        return _score_better(_score(new_results), baseline)

    for c in candidates:
        if _try_reorient(board, c, protected, improves):
            return c
        if _try_retype_elbow_to_tee(board, c, improves):
            return c

    if rock_segments:
        for segment in sorted(
            rock_segments, key=lambda seg: cell_hash(root_key, "balance", seg.cells[0].x, seg.cells[0].y)
        ):
            if _try_revert_rock_segment(board, segment, protected, improves):
                return segment.cells[0]
    return None


class BalanceOutcome(NamedTuple):
    """`iterations`: loop iterations actually run. `converged`: did the
    board end every spawn reachable with `MG-11` and `MG-14` both holding?
    `edits_applied`: cells changed, always `<=` the 3%-of-cells budget.
    """

    iterations: int
    converged: bool
    edits_applied: int


def repair_balance(
    board: Board,
    root_key: int,
    hub: Optional[Iterable[GridPos]] = None,
    spawn_cells: Optional[Iterable[GridPos]] = None,
    protected: Optional[Iterable[GridPos]] = None,
    max_iters: int = 256,
    rock_segments: Optional[Iterable[RockSegment]] = None,
) -> BalanceOutcome:
    """`MG-19`. Mutates `board` in place. See the module docstring for the
    two-phase reading of the pseudocode.

    `hub` and `spawn_cells` default to the real `GE-1`/`GE-5` geometry for
    `board.n`, matching the override pattern `repair.repair_dead_ends` and
    `routes.has_two_vertex_disjoint_routes` already use for focused testing.

    `protected` ("never touches Hub/Apron/StartPads") defaults to the real
    `GE-1` Apron plus `hub`/`spawn_cells` -- but only pulls in `apron_cells`
    when `hub` itself was *not* overridden: `apron_cells(n)` is computed
    from the real `GE-1` geometry for `board.n`, so blending it in against
    a caller-supplied synthetic `hub` on a small hand-built test board
    would protect cells that have nothing to do with that synthetic
    geometry. A caller testing with a synthetic `hub` who still wants
    specific cells protected should pass `protected` explicitly.

    `rock_segments` (optional, defaults to none) is `generator.
    generate_layer3`'s own return value -- the accepted accretion history
    vocabulary item 3 needs to revert a segment by. Omitting it (every
    pre-existing caller does) simply means item 3 never fires, which is
    correct for a board with no accretion history (e.g. a hand-built test
    board) and is why this parameter is optional rather than required.
    """
    n = board.n
    hub_list = list(hub) if hub is not None else hub_cells(n)
    spawn_list = list(spawn_cells) if spawn_cells is not None else spawns(n)
    if protected is not None:
        protected_set: Set[GridPos] = set(protected)
    else:
        protected_set = set(hub_list) | set(spawn_list)
        if hub is None:
            protected_set |= set(apron_cells(n))
    edit_budget = max(1, (n * n * 3) // 100)
    edits_applied = 0
    rock_segments_list = list(rock_segments) if rock_segments is not None else []

    for iteration in range(max_iters):
        results = solve_all(board, hub_list, spawn_list)
        if all(r is not None for r in results.values()):
            if mg11_holds(results) and mg14_holds(results):
                return BalanceOutcome(iteration, True, edits_applied)
            if edits_applied >= edit_budget:
                return BalanceOutcome(iteration, False, edits_applied)
            edited = _repair_fairness_step(
                board, root_key, hub_list, spawn_list, results, protected_set, rock_segments_list
            )
        else:
            if edits_applied >= edit_budget:
                return BalanceOutcome(iteration, False, edits_applied)
            unreachable = sorted(
                (s for s in spawn_list if results[s] is None),
                key=lambda s: cell_hash(root_key, "balance", s.x, s.y),
            )
            edited = _repair_reachability_step(board, root_key, unreachable[0], protected_set)

        if edited is None:
            return BalanceOutcome(iteration, False, edits_applied)
        edits_applied += 1

    results = solve_all(board, hub_list, spawn_list)
    converged = all(r is not None for r in results.values()) and mg11_holds(results) and mg14_holds(results)
    return BalanceOutcome(max_iters, converged, edits_applied)


class GeneratedBoard(NamedTuple):
    """`generate_balanced_board`'s result. `generation_key`: the actual
    `AttemptKey` (`MG-24`) the returned `board` was generated under --
    needed by any caller that wants to reproduce this exact board, since
    it is not necessarily the `root_key` passed in (`attempts > 1`).
    `attempts`: how many whole-pipeline attempts were made, 1 if the
    first attempt converged. `balance_outcome`: `repair_balance`'s own
    outcome for the returned board (its `converged` field is `False`
    only if every attempt up to `max_attempts` was exhausted).
    """

    board: Board
    generation_key: int
    attempts: int
    balance_outcome: BalanceOutcome


def generate_balanced_board(n: int, root_key: int, max_attempts: int = 8) -> GeneratedBoard:
    """The real, full map generator: `MG-5` fixed geometry, `MG-17` layers
    1-3, `MG-18` dead-end repair, and `MG-19`'s own fairness/misorientation
    repair loop -- including `MG-19`'s own stated retry-on-reject
    ("return REJECT -> retry with AttemptKey(i+1)").

    Supersedes `generator.generate_board` as the pipeline a real caller
    should use; `generate_board` itself is left unchanged (`MG-17` layers
    1-3 + `MG-18` only, no `MG-19`) because every existing test of it is
    written against exactly that narrower scope -- see
    `reference/PROGRESS.md`.

    Each attempt `i` (0-indexed, `0 <= i < max_attempts`) runs the whole
    pipeline under `rng.attempt_key(root_key, i)` (`MG-24`) rather than
    the raw `root_key` -- including attempt `0`. See
    `reference/OPEN_QUESTIONS.md` OQ-12 for why attempt 0 is read this way
    (not as a special, un-mixed case) and for why `max_attempts` exists at
    all: the spec states no explicit retry bound.

    Returns the last attempt's board regardless of whether it converged
    -- a board that never reaches `MG-11`/`MG-14` within `max_attempts` is
    still a complete, `MG-5`/`MG-6`-respecting board (every earlier
    guarantee in this pipeline holds regardless of `MG-19`), and handing
    the caller nothing would be a worse failure than handing them an
    honestly-labelled `converged=False` board (`MG-20`'s "never fails a
    match start", applied here by analogy -- `MG-19` itself states no
    rule for what happens when every attempt is exhausted).
    """
    board = Board(n)
    key = root_key
    outcome = BalanceOutcome(0, False, 0)
    for attempt_index in range(max_attempts):
        key = attempt_key(root_key, attempt_index)
        board = generate_layers_1_and_2(n, key)
        repair_dead_ends(board, key)
        segments = generate_layer3(board, key)
        outcome = repair_balance(board, key, rock_segments=segments)
        if outcome.converged:
            return GeneratedBoard(board, key, attempt_index + 1, outcome)
    return GeneratedBoard(board, key, max_attempts, outcome)
