"""Near-optimal route diversity and the non-Apron route-overlap cap.

Implements SNAIL_LABYRINTH_TECHNICAL_SPEC.md section 3.2: `MG-9`, `MG-10`.

```
MG-9:  >= 2 routes within 1.25 x C(s) that are edge-disjoint over
       >= 50% of their length (k-shortest-paths, k=4).
MG-10: No non-Apron cell lies on the optimal route of more than 2
       of the 4 spawns.
```

Both are stated in `3.2`'s table as guarantees to *check*, the same way
`MG-6`/`MG-7` were before `balance.py` existed and `MG-11`/`MG-14` were
before increment 8 wired a repair for them. This module gives both `MG-9`
and `MG-10` an executable, testable check (`mg9_holds`, `mg10_holds`), on
the same "measure first, wire a repair later if the measurement says one
is needed" precedent the last three increments each used in turn -- see
`reference/PROGRESS.md` for this increment's own measurement and whether
that precedent held up for these two.

See `reference/OPEN_QUESTIONS.md` OQ-13 for how "edge-disjoint over
>= 50% of their length" is made precise (it is inherently a pairwise
relation between two routes, and the spec text does not say over which
pair to require it), and OQ-14 for the one knowingly-conservative
simplification in the k-shortest-paths search.
"""

from __future__ import annotations

from typing import Dict, Iterable, List, Optional, Set, Tuple

from .tiles import ALL_DIRS, Board, GridPos, delta, opp
from .transit import STEP_MILLI, SolveCost, TransitGraph, tau_milli

Path = List[GridPos]
Edge = Tuple[GridPos, GridPos]


def _direction_between(a: GridPos, b: GridPos) -> int:
    """The single direction d with b == a + delta(d). Every path this
    module builds or consumes is a sequence of real, orthogonally-adjacent
    G_T hops, so a mismatch here means the caller passed something that
    was never a legal path in the first place."""
    for d in ALL_DIRS:
        if a + delta(d) == b:
            return d
    raise ValueError(f"{a!r} and {b!r} are not orthogonally adjacent")


def route_edges(path: Path) -> List[Edge]:
    """The ordered (from_cell, to_cell) steps a route takes, one per hop."""
    return [(path[i], path[i + 1]) for i in range(len(path) - 1)]


def path_cost(board: Board, path: Path) -> SolveCost:
    """Recompute a path's `SolveCost` (`R`, `L`) by replaying `TM-12`/`MG-2`
    directly over its consecutive cells.

    `k_shortest_paths_to_hub` glues a root prefix and a spur suffix
    together at an arbitrary cell; re-deriving the cost from the final,
    assembled cell sequence is simpler than threading two partial `(R, L)`
    accumulators through that splice and cannot disagree with itself about
    which entry/exit pair applies at the join.

    The first hop is free in `R` (`TM-12 source()` -- the spawn's own
    first departure, `reference/OPEN_QUESTIONS.md` OQ-1); every hop after
    that costs `tau_milli(mask_at(cell), entry_dir, exit_dir) + STEP_MILLI`.
    Raises if `path` is not actually a legal `G_T` route (a defensive
    check, not a reachable case for any path this module itself produces).
    """
    if len(path) < 2:
        return SolveCost(0, 0)
    r_milli = 0
    l_milli = 0
    prev_entry: Optional[int] = None
    for i in range(len(path) - 1):
        exit_dir = _direction_between(path[i], path[i + 1])
        l_milli += STEP_MILLI
        if i > 0:
            tau = tau_milli(board.mask_at(path[i]), prev_entry, exit_dir)
            if tau is None:
                raise ValueError(
                    f"not a legal G_T path: {path[i]!r} cannot carry "
                    f"entry={prev_entry} -> exit={exit_dir}"
                )
            r_milli += tau
        prev_entry = opp(exit_dir)
    return SolveCost(r_milli, l_milli)


def k_shortest_paths_to_hub(
    board: Board,
    spawn_cell: GridPos,
    hub_cells: Iterable[GridPos],
    k: int,
) -> List[Tuple[SolveCost, Path]]:
    """A Yen's-algorithm variant producing up to `k` loopless paths from
    `spawn_cell` to any Hub cell, strictly non-decreasing in cost and
    starting with the true optimum (`MG-2`'s `SolveCost(s)` itself), for
    `MG-9`'s "k-shortest-paths, k=4".

    For each already-accepted path, every cell but its last is tried as a
    spur point: the prefix up to and including that cell is kept fixed
    (`root_path`), its earlier cells are forbidden to the search
    (`excluded_cells`, Yen's own loopless requirement), and the specific
    next step any accepted path already took from that exact root is
    forbidden too (`excluded_edges`), forcing the new search to diverge.
    `TransitGraph.restricted_shortest_path` runs the search with the
    correct entry-direction constraint at the spur point (`entry_dir`) --
    anywhere but the route's true start, the spur is an interior node, not
    a fresh departure, and `carries` depends on which side it was entered
    from.

    See `OPEN_QUESTIONS.md` OQ-14 for why `excluded_edges` is applied
    throughout the spur search rather than only at the spur's own first
    step (the textbook placement) -- a deliberate, documented
    simplification, not an oversight.

    Returns fewer than `k` paths if the graph simply does not have that
    many distinct routes; never raises for that reason.
    """
    hub = set(hub_cells)
    tg = TransitGraph(board)

    first = tg.solve_cost_with_path(spawn_cell, hub)
    if first is None:
        return []
    accepted: List[Tuple[SolveCost, Path]] = [first]
    candidates: Dict[Tuple[GridPos, ...], Tuple[SolveCost, Path]] = {}
    accepted_keys: Set[Tuple[GridPos, ...]] = {tuple(first[1])}

    while len(accepted) < k:
        _prev_cost, prev_path = accepted[-1]
        for spur_index in range(len(prev_path) - 1):
            spur_cell = prev_path[spur_index]
            root_path = prev_path[: spur_index + 1]
            root_key = tuple(root_path)

            excluded_edges: Set[Edge] = set()
            for _cost, path in accepted:
                if len(path) > spur_index and tuple(path[: spur_index + 1]) == root_key:
                    excluded_edges.add((path[spur_index], path[spur_index + 1]))

            excluded_cells: Set[GridPos] = set(root_path[:-1])

            entry_dir: Optional[int] = None
            if spur_index > 0:
                entry_dir = opp(_direction_between(root_path[spur_index - 1], spur_cell))

            result = tg.restricted_shortest_path(
                spur_cell,
                hub,
                entry_dir=entry_dir,
                excluded_cells=excluded_cells,
                excluded_edges=excluded_edges,
            )
            if result is None:
                continue
            _spur_cost, spur_path = result
            total_path = root_path[:-1] + spur_path
            key = tuple(total_path)
            if key in accepted_keys or key in candidates:
                continue
            candidates[key] = (path_cost(board, total_path), total_path)

        if not candidates:
            break
        best_key = min(candidates, key=lambda kk: (candidates[kk][0].c_milli, kk))
        best = candidates.pop(best_key)
        accepted_keys.add(best_key)
        accepted.append(best)

    return accepted[:k]


def _edge_disjoint_over_half_its_length(path_a: Path, path_b: Path) -> bool:
    """True iff at least half of `path_a`'s own edges are absent from
    `path_b`'s edge set -- `MG-9`'s "edge-disjoint over >= 50% of their
    length", applied to `path_a` specifically. Exact integer comparison
    (`2 * shared <= len(edges_a)`), consistent with the rest of this
    codebase's no-floats convention for anything cost- or ratio-related,
    even though `MG-9` itself does not name floats explicitly.
    """
    edges_a = route_edges(path_a)
    if not edges_a:
        return True
    edges_b = set(route_edges(path_b))
    shared = sum(1 for e in edges_a if e in edges_b)
    return 2 * shared <= len(edges_a)


def mg9_holds(candidate_paths: List[Tuple[SolveCost, Path]]) -> bool:
    """`MG-9`: among `candidate_paths` (normally `k_shortest_paths_to_hub`'s
    own output, which already includes the true optimum at index 0), is
    there a pair both within `1.25 x C(s)` of the optimal cost that are
    edge-disjoint over >= 50% of *each* one's own length?

    "Edge-disjoint over >= 50% of their length" is inherently a pairwise
    claim about two routes, not a property of one route alone or of the
    whole candidate set at once (`OPEN_QUESTIONS.md` OQ-13) -- this checks
    every pair within budget and accepts if any one pair qualifies both
    ways, matching `k-shortest-paths, k=4`'s own framing of handing the
    guarantee a small pool to find a satisfying pair *within*, not a
    requirement that every pair in the pool satisfy it.
    """
    if not candidate_paths:
        return False
    optimal_c_milli = candidate_paths[0][0].c_milli
    within_budget = [
        (cost, path)
        for cost, path in candidate_paths
        if cost.c_milli * 4 <= optimal_c_milli * 5  # cost <= 1.25 * optimal, exact integer form
    ]
    for i in range(len(within_budget)):
        for j in range(i + 1, len(within_budget)):
            path_i = within_budget[i][1]
            path_j = within_budget[j][1]
            if _edge_disjoint_over_half_its_length(
                path_i, path_j
            ) and _edge_disjoint_over_half_its_length(path_j, path_i):
                return True
    return False


def path_union_overlap_counts(paths_by_spawn: Dict[GridPos, Path]) -> Dict[GridPos, int]:
    """How many spawns' route each cell lies on. Routes are deduplicated
    per spawn before counting (`set(path)`) -- a defensive guard, not a
    case any route produced by `solve_cost_with_path` is expected to hit:
    every edge costs a strictly positive `STEP_MILLI`, so a cheapest path
    revisiting any node can never be cheaper than the same path with the
    revisit removed, and is therefore never selected by Dijkstra.
    """
    counts: Dict[GridPos, int] = {}
    for path in paths_by_spawn.values():
        for cell in set(path):
            counts[cell] = counts.get(cell, 0) + 1
    return counts


def mg10_holds(
    paths_by_spawn: Dict[GridPos, Path],
    hub_cells: Iterable[GridPos],
    apron_cells: Iterable[GridPos],
) -> bool:
    """`MG-10`: no non-Apron cell lies on the optimal route of more than 2
    of the 4 spawns.

    Hub cells are excluded from the count: every spawn's route ends there
    by `GE-2`'s own definition, so counting them would make this guarantee
    fail by construction on every board, which the rule plainly does not
    intend ("no **non-Apron** cell" -- GE-1 lists Hub and Apron as the two
    named exceptions together, and GE-4 reads the Hub's 8 outward edges as
    deliberately *not* a bottleneck). `paths_by_spawn` is normally built
    from `solve_cost_with_path`'s optimal route per spawn, per `MG-10`'s
    own "optimal route" wording -- not `k_shortest_paths_to_hub`'s wider
    pool, which is `MG-9`'s concern, not this one's.
    """
    exempt = set(hub_cells) | set(apron_cells)
    counts = path_union_overlap_counts(paths_by_spawn)
    return all(count <= 2 for cell, count in counts.items() if cell not in exempt)
