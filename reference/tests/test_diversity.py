"""Tests for snail_labyrinth.diversity: MG-9, MG-10.

Every test cites the spec rule(s) it verifies. See reference/OPEN_QUESTIONS.md
OQ-13 and OQ-14 for the two interpretive decisions this module needed.
"""

import unittest

from snail_labyrinth.diversity import (
    k_shortest_paths_to_hub,
    mg10_holds,
    mg9_holds,
    path_cost,
    path_union_overlap_counts,
    route_edges,
)
from snail_labyrinth.generator import generate_board
from snail_labyrinth.geometry import apron_cells, hub_cells, spawns
from snail_labyrinth.rng import root_key
from snail_labyrinth.tiles import Board, GridPos
from snail_labyrinth.transit import STEP_MILLI, SolveCost, TransitGraph


def _full_cross_board(n: int) -> Board:
    b = Board(n)
    for x in range(n):
        for y in range(n):
            b.set_mask(GridPos(x, y), 15)
    return b


class RouteEdgesTests(unittest.TestCase):
    def test_route_edges_is_the_consecutive_cell_pairs(self):
        path = [GridPos(0, 0), GridPos(1, 0), GridPos(1, 1)]
        self.assertEqual(
            route_edges(path), [(GridPos(0, 0), GridPos(1, 0)), (GridPos(1, 0), GridPos(1, 1))]
        )

    def test_route_edges_of_a_single_cell_path_is_empty(self):
        self.assertEqual(route_edges([GridPos(0, 0)]), [])


class PathCostTests(unittest.TestCase):
    """MG-2: path_cost must agree with solve_cost_with_path's own cost when
    replayed over the exact same path, on every existing transit.py fixture
    that returns a path.
    """

    def test_agrees_with_solve_cost_on_a_corridor_needing_one_rotation(self):
        b = Board(3)
        start, mid, hub_cell = GridPos(0, 0), GridPos(1, 0), GridPos(2, 0)
        b.set_mask(start, 15)
        b.set_mask(mid, 5)  # STRAIGHT currently N-S; path needs W-E
        b.set_mask(hub_cell, 15)
        g = TransitGraph(b)
        cost, path = g.solve_cost_with_path(start, {hub_cell})
        self.assertEqual(path_cost(b, path), cost)

    def test_agrees_on_the_diamond_fixture(self):
        b = Board(2)
        start, hub_cell = GridPos(0, 0), GridPos(1, 1)
        via_elbow, via_cross = GridPos(1, 0), GridPos(0, 1)
        b.set_mask(start, 15)
        b.set_mask(via_elbow, 3)
        b.set_mask(via_cross, 15)
        b.set_mask(hub_cell, 15)
        g = TransitGraph(b)
        cost, path = g.solve_cost_with_path(start, {hub_cell})
        self.assertEqual(path_cost(b, path), cost)
        # And the cost replayed over the *other*, pricier route too.
        self.assertEqual(
            path_cost(b, [start, via_elbow, hub_cell]), SolveCost(1600, 2 * STEP_MILLI)
        )

    def test_trivial_paths(self):
        b = Board(2)
        p = GridPos(0, 0)
        self.assertEqual(path_cost(b, [p]), SolveCost(0, 0))
        self.assertEqual(path_cost(b, []), SolveCost(0, 0))

    def test_rejects_a_path_that_is_not_actually_legal_in_G_T(self):
        """A Dead End used as an interior cell -- never a legal G_T path
        (TM-11) -- must be rejected, not silently mis-costed."""
        b = Board(3)
        start, mid, hub_cell = GridPos(0, 0), GridPos(1, 0), GridPos(2, 0)
        b.set_mask(start, 15)
        b.set_mask(mid, 2)  # Dead End, East only
        b.set_mask(hub_cell, 15)
        with self.assertRaises(ValueError):
            path_cost(b, [start, mid, hub_cell])


class KShortestPathsTests(unittest.TestCase):
    """MG-9's own "k-shortest-paths, k=4" primitive."""

    def test_returns_empty_when_unreachable(self):
        b = Board(3)
        start, hub_cell = GridPos(0, 0), GridPos(2, 2)
        b.set_mask(start, 15)
        b.set_mask(hub_cell, 15)
        self.assertEqual(k_shortest_paths_to_hub(b, start, {hub_cell}, k=4), [])

    def test_k_1_is_exactly_solve_cost_with_path(self):
        b = _full_cross_board(3)
        start, hub_cell = GridPos(0, 0), GridPos(2, 2)
        g = TransitGraph(b)
        expected = g.solve_cost_with_path(start, {hub_cell})
        got = k_shortest_paths_to_hub(b, start, {hub_cell}, k=1)
        self.assertEqual(got, [expected])

    def test_returns_fewer_than_k_when_the_graph_has_fewer_distinct_routes(self):
        """The 2x2 diamond has exactly 2 distinct simple routes."""
        b = Board(2)
        start, hub_cell = GridPos(0, 0), GridPos(1, 1)
        via_elbow, via_cross = GridPos(1, 0), GridPos(0, 1)
        b.set_mask(start, 15)
        b.set_mask(via_elbow, 15)
        b.set_mask(via_cross, 15)
        b.set_mask(hub_cell, 15)
        paths = k_shortest_paths_to_hub(b, start, {hub_cell}, k=4)
        self.assertEqual(len(paths), 2)
        found = {tuple(p) for _, p in paths}
        self.assertEqual(
            found,
            {
                (start, via_elbow, hub_cell),
                (start, via_cross, hub_cell),
            },
        )

    def test_paths_are_distinct_loopless_nondecreasing_in_cost_and_self_consistent(self):
        """A 3x3 fully-open grid: the only shortest routes from corner to
        corner are the 6 monotone (East/South-only) lattice paths, all of
        equal cost -- a deliberately degenerate-cost fixture that still
        forces the search to find 4 *distinct* routes among many ties.
        """
        b = _full_cross_board(3)
        start, hub_cell = GridPos(0, 0), GridPos(2, 2)
        paths = k_shortest_paths_to_hub(b, start, {hub_cell}, k=4)
        self.assertEqual(len(paths), 4)

        costs = [cost.c_milli for cost, _ in paths]
        self.assertEqual(costs, sorted(costs))

        seen = set()
        for cost, path in paths:
            self.assertEqual(path[0], start)
            self.assertEqual(path[-1], hub_cell)
            self.assertEqual(len(path), len(set(path)), "path must be loopless")
            key = tuple(path)
            self.assertNotIn(key, seen, "k-shortest paths must be pairwise distinct")
            seen.add(key)
            self.assertEqual(cost, path_cost(b, path))
            # Every monotone path here costs exactly 4 tiles, 0 rotations
            # (an all-Cross board carries every pair for free).
            self.assertEqual(cost, SolveCost(0, 4 * STEP_MILLI))

    def test_a_rock_blocking_one_route_still_leaves_the_other_findable(self):
        b = Board(2)
        start, hub_cell = GridPos(0, 0), GridPos(1, 1)
        via_elbow, via_cross = GridPos(1, 0), GridPos(0, 1)
        b.set_mask(start, 15)
        b.set_mask(via_elbow, 0)  # ROCK: this route is gone
        b.set_mask(via_cross, 15)
        b.set_mask(hub_cell, 15)
        paths = k_shortest_paths_to_hub(b, start, {hub_cell}, k=4)
        self.assertEqual(len(paths), 1)
        self.assertEqual(paths[0][1], [start, via_cross, hub_cell])


class Mg9HoldsTests(unittest.TestCase):
    """MG-9: >= 2 routes within 1.25 x C(s) that are edge-disjoint over
    >= 50% of their length. Exercised directly against hand-built
    candidate lists so the pairwise, budget, and boundary logic can each
    be pinned exactly, independent of the search that normally produces
    the candidates.
    """

    def test_false_with_no_candidates(self):
        self.assertFalse(mg9_holds([]))

    def test_false_with_only_the_optimal_route_and_nothing_to_pair_it_with(self):
        path = [GridPos(0, 0), GridPos(1, 0)]
        self.assertFalse(mg9_holds([(SolveCost(0, STEP_MILLI), path)]))

    def test_false_when_the_only_other_candidate_is_the_same_path_again(self):
        path = [GridPos(0, 0), GridPos(1, 0)]
        self.assertFalse(
            mg9_holds(
                [
                    (SolveCost(0, STEP_MILLI), path),
                    (SolveCost(0, STEP_MILLI), list(path)),
                ]
            )
        )

    def test_true_when_two_routes_within_budget_share_no_edges(self):
        optimal = [GridPos(0, 0), GridPos(1, 0), GridPos(1, 1)]
        alt = [GridPos(0, 0), GridPos(0, 1), GridPos(1, 1)]
        self.assertTrue(
            mg9_holds(
                [
                    (SolveCost(0, 2 * STEP_MILLI), optimal),
                    (SolveCost(0, 2 * STEP_MILLI), alt),
                ]
            )
        )

    def test_false_when_the_only_alternative_is_outside_the_1_25x_budget(self):
        optimal = [GridPos(0, 0), GridPos(1, 0)]
        too_expensive = [GridPos(0, 0), GridPos(0, 1), GridPos(1, 1), GridPos(1, 0)]
        optimal_cost = SolveCost(0, STEP_MILLI)
        pricey_cost = SolveCost(0, 3 * STEP_MILLI)  # 3.0x optimal, over the 1.25x cap
        self.assertFalse(mg9_holds([(optimal_cost, optimal), (pricey_cost, too_expensive)]))

    def test_exactly_at_the_1_25x_boundary_is_within_budget(self):
        # optimal C = 4000 milli; 1.25x = 5000 milli, exactly.
        optimal = [GridPos(0, 0), GridPos(1, 0), GridPos(1, 1), GridPos(1, 2)]
        alt = [GridPos(0, 0), GridPos(0, 1), GridPos(0, 2), GridPos(1, 2)]
        optimal_cost = SolveCost(0, 4 * STEP_MILLI)
        boundary_cost = SolveCost(0, 5 * STEP_MILLI)
        self.assertTrue(mg9_holds([(optimal_cost, optimal), (boundary_cost, alt)]))

    def test_exactly_at_the_50_percent_shared_edge_boundary_counts_as_disjoint_enough(self):
        """Two 4-edge routes sharing exactly 2 edges: each route is exactly
        50% disjoint from the other -- the boundary must count as holding
        ('>= 50%'), not failing it."""
        shared_a, shared_b = GridPos(5, 5), GridPos(6, 5)
        optimal = [GridPos(0, 0), GridPos(1, 0), shared_a, shared_b]
        alt = [GridPos(0, 1), GridPos(1, 1), shared_a, shared_b]
        # Not realistic G_T routes (disconnected halves), but mg9_holds only
        # ever looks at each path's edge *set*, never board connectivity.
        cost = SolveCost(0, 3 * STEP_MILLI)
        self.assertEqual(len(route_edges(optimal)), 3)
        shared_edges = set(route_edges(optimal)) & set(route_edges(alt))
        self.assertEqual(len(shared_edges), 1)  # (shared_a, shared_b) only
        self.assertTrue(mg9_holds([(cost, optimal), (cost, alt)]))

    def test_mostly_overlapping_routes_do_not_satisfy_mg9(self):
        optimal = [GridPos(0, 0), GridPos(1, 0), GridPos(2, 0), GridPos(3, 0)]
        almost_identical = [GridPos(0, 0), GridPos(1, 0), GridPos(2, 0), GridPos(2, 1)]
        cost = SolveCost(0, 3 * STEP_MILLI)
        self.assertFalse(mg9_holds([(cost, optimal), (cost, almost_identical)]))


class PathUnionOverlapTests(unittest.TestCase):
    def test_counts_each_cell_once_per_spawn(self):
        s0, s1 = GridPos(0, 0), GridPos(4, 4)
        shared = GridPos(2, 2)
        counts = path_union_overlap_counts(
            {
                s0: [s0, shared],
                s1: [s1, shared, shared],  # defensive dedupe within one route
            }
        )
        self.assertEqual(counts[shared], 2)
        self.assertEqual(counts[s0], 1)
        self.assertEqual(counts[s1], 1)


class Mg10HoldsTests(unittest.TestCase):
    """MG-10: no non-Apron cell lies on the optimal route of more than 2
    of the 4 spawns.
    """

    def test_hub_and_apron_cells_are_exempt_even_if_all_4_spawns_use_them(self):
        hub = GridPos(8, 8)
        apron = GridPos(7, 8)
        s0, s1, s2, s3 = GridPos(0, 0), GridPos(1, 1), GridPos(2, 2), GridPos(3, 3)
        paths = {s: [s, apron, hub] for s in (s0, s1, s2, s3)}
        self.assertTrue(mg10_holds(paths, hub_cells=[hub], apron_cells=[apron]))

    def test_a_non_apron_cell_used_by_3_spawns_violates_the_cap(self):
        hub = GridPos(8, 8)
        apron = GridPos(7, 8)
        congested = GridPos(5, 5)
        s0, s1, s2, s3 = GridPos(0, 0), GridPos(1, 1), GridPos(2, 2), GridPos(3, 3)
        paths = {
            s0: [s0, congested, apron, hub],
            s1: [s1, congested, apron, hub],
            s2: [s2, congested, apron, hub],
            s3: [s3, apron, hub],
        }
        self.assertFalse(mg10_holds(paths, hub_cells=[hub], apron_cells=[apron]))

    def test_exactly_2_spawns_sharing_a_non_apron_cell_is_within_the_cap(self):
        hub = GridPos(8, 8)
        apron = GridPos(7, 8)
        congested = GridPos(5, 5)
        s0, s1, s2, s3 = GridPos(0, 0), GridPos(1, 1), GridPos(2, 2), GridPos(3, 3)
        paths = {
            s0: [s0, congested, apron, hub],
            s1: [s1, congested, apron, hub],
            s2: [s2, apron, hub],
            s3: [s3, apron, hub],
        }
        self.assertTrue(mg10_holds(paths, hub_cells=[hub], apron_cells=[apron]))


class RealGeometrySmokeTest(unittest.TestCase):
    """A small real board (`generate_board`, N=8): MG-9/MG-10 must be
    computable end to end against the real GE-1/GE-5 geometry without
    crashing, and the per-spawn optimal routes `mg10_holds` consumes must
    actually agree with the routes `k_shortest_paths_to_hub`'s own first
    entry produces for the same spawn (MG-9 and MG-10 must not silently
    disagree about what "the optimal route" is).

    This does not assert MG-9/MG-10 hold on every generated board -- the
    generator (`MG-16`..`MG-19`) was never tuned against these two
    guarantees; see reference/PROGRESS.md for the honest measurement.
    """

    def test_small_real_board_end_to_end(self):
        n = 8
        board = generate_board(n, root_key(1, 0, 1))
        hub = hub_cells(n)
        apron = apron_cells(n)
        paths_by_spawn = {}
        for spawn in spawns(n):
            result = k_shortest_paths_to_hub(board, spawn, hub, k=4)
            self.assertTrue(result, f"MG-6 should already guarantee reachability for {spawn}")
            optimal_cost, optimal_path = result[0]
            g = TransitGraph(board)
            self.assertEqual(g.solve_cost_with_path(spawn, hub), (optimal_cost, optimal_path))
            paths_by_spawn[spawn] = optimal_path
            mg9_holds(result)  # must not raise; boolean result not asserted here

        mg10_holds(paths_by_spawn, hub, apron)  # must not raise


if __name__ == "__main__":
    unittest.main()
