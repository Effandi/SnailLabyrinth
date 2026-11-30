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

Vocabulary item 3, "revert one accreted rock segment", is **not
implemented this increment** -- `generator.generate_layer3` does not
currently keep any record of which cells a given accepted accretion
attempt touched once it moves on to the next candidate, so there is
nothing for this module to revert yet. See `reference/OPEN_QUESTIONS.md`
OQ-11 and `reference/PROGRESS.md` for what implementing it would need.
`repair_balance` is also **not wired into `generator.generate_board`**
this increment, for the same reason increments 5 and 6 each deferred their
own wiring: landing it now, without rock-revert, would be only a partial
`MG-19` presented as the whole thing.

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

from .geometry import apron_cells, hub_cells, spawns
from .rng import cell_hash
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
) -> Optional[GridPos]:
    """Phase 2 of one loop iteration: `MG-19`'s literal pseudocode body.
    Returns the edited cell, or `None` if no candidate/edit improved the
    score.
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
) -> BalanceOutcome:
    """`MG-19`. Mutates `board` in place. See the module docstring for the
    two-phase reading of the pseudocode and what is deliberately not
    implemented yet (rock-segment revert).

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

    for iteration in range(max_iters):
        results = solve_all(board, hub_list, spawn_list)
        if all(r is not None for r in results.values()):
            if mg11_holds(results) and mg14_holds(results):
                return BalanceOutcome(iteration, True, edits_applied)
            if edits_applied >= edit_budget:
                return BalanceOutcome(iteration, False, edits_applied)
            edited = _repair_fairness_step(board, root_key, hub_list, spawn_list, results, protected_set)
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
