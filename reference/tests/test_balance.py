"""Tests for snail_labyrinth.balance -- spec section 3.3, MG-19.

Each test cites the rule id(s) it verifies in its docstring. See the module
docstring in `snail_labyrinth/balance.py` for the two-phase reading of
MG-19's pseudocode this module implements, and `reference/OPEN_QUESTIONS.md`
OQ-11 (the two-phase reading) and OQ-12 (vocabulary item 3 and the
`generate_balanced_board` retry wiring) for the interpretive choices this
and the previous increment made.
"""

import unittest

from snail_labyrinth.balance import (
    BalanceOutcome,
    GeneratedBoard,
    _frontier_elbow_candidates,
    _repair_fairness_step,
    _score,
    _score_better,
    _tee_masks_containing,
    _try_revert_rock_segment,
    generate_balanced_board,
    mg11_holds,
    mg14_holds,
    repair_balance,
    solve_all,
)
from snail_labyrinth.generator import RockSegment, generate_board
from snail_labyrinth.geometry import hub_cells, spawns
from snail_labyrinth.rng import attempt_key, root_key
from snail_labyrinth.tiles import Board, E, GridPos, N, S, Shape, W, shape_of
from snail_labyrinth.transit import SolveCost


class Mg11HoldsTests(unittest.TestCase):
    """MG-11: `max C / min C <= 1.15` across spawns; undefined (False) if
    any spawn is unreachable."""

    def test_MG11_holds_when_costs_are_equal(self):
        results = {
            GridPos(0, 0): (SolveCost(0, 2000), [GridPos(0, 0)]),
            GridPos(1, 0): (SolveCost(0, 2000), [GridPos(1, 0)]),
        }
        self.assertTrue(mg11_holds(results))

    def test_MG11_holds_at_exactly_the_1_15_boundary(self):
        # c = 2000 and c = 2300: ratio exactly 1.15.
        results = {
            GridPos(0, 0): (SolveCost(0, 2000), [GridPos(0, 0)]),
            GridPos(1, 0): (SolveCost(0, 2300), [GridPos(1, 0)]),
        }
        self.assertTrue(mg11_holds(results))

    def test_MG11_fails_just_past_the_1_15_boundary(self):
        results = {
            GridPos(0, 0): (SolveCost(0, 2000), [GridPos(0, 0)]),
            GridPos(1, 0): (SolveCost(0, 2301), [GridPos(1, 0)]),
        }
        self.assertFalse(mg11_holds(results))

    def test_MG11_fails_when_any_spawn_unreachable(self):
        results = {
            GridPos(0, 0): (SolveCost(0, 2000), [GridPos(0, 0)]),
            GridPos(1, 0): None,
        }
        self.assertFalse(mg11_holds(results))


class Mg14HoldsTests(unittest.TestCase):
    """MG-14: `|R(s) - mean R| <= 2` card-actions (2000 milli-card-actions)."""

    def test_MG14_holds_when_spread_is_zero(self):
        results = {
            GridPos(0, 0): (SolveCost(1000, 0), [GridPos(0, 0)]),
            GridPos(1, 0): (SolveCost(1000, 0), [GridPos(1, 0)]),
        }
        self.assertTrue(mg14_holds(results))

    def test_MG14_holds_at_exactly_the_boundary(self):
        # mean = 1000; spread of exactly 2000 on each side.
        results = {
            GridPos(0, 0): (SolveCost(-1000, 0), [GridPos(0, 0)]),  # synthetic, cost math only
            GridPos(1, 0): (SolveCost(3000, 0), [GridPos(1, 0)]),
        }
        self.assertTrue(mg14_holds(results))

    def test_MG14_fails_just_past_the_boundary(self):
        results = {
            GridPos(0, 0): (SolveCost(-1001, 0), [GridPos(0, 0)]),
            GridPos(1, 0): (SolveCost(3000, 0), [GridPos(1, 0)]),
        }
        self.assertFalse(mg14_holds(results))

    def test_MG14_fails_when_any_spawn_unreachable(self):
        results = {
            GridPos(0, 0): (SolveCost(1000, 0), [GridPos(0, 0)]),
            GridPos(1, 0): None,
        }
        self.assertFalse(mg14_holds(results))


class ScoreTests(unittest.TestCase):
    """Internal score/comparator used to decide whether a tentative edit is
    kept, not itself a spec rule -- tested directly since `repair_balance`'s
    correctness depends on it picking the right edit every time."""

    def test_fewer_unreachable_spawns_always_scores_better(self):
        worse = {GridPos(0, 0): None, GridPos(1, 0): None}
        better = {GridPos(0, 0): None, GridPos(1, 0): (SolveCost(0, 1000), [])}
        self.assertTrue(_score_better(_score(better), _score(worse)))
        self.assertFalse(_score_better(_score(worse), _score(better)))

    def test_lower_ratio_scores_better_once_fully_reachable(self):
        tight = {
            GridPos(0, 0): (SolveCost(0, 2000), []),
            GridPos(1, 0): (SolveCost(0, 2000), []),
        }
        loose = {
            GridPos(0, 0): (SolveCost(0, 2000), []),
            GridPos(1, 0): (SolveCost(0, 4000), []),
        }
        self.assertTrue(_score_better(_score(tight), _score(loose)))
        self.assertFalse(_score_better(_score(loose), _score(tight)))

    def test_equal_scores_are_never_strictly_better(self):
        a = {GridPos(0, 0): (SolveCost(0, 2000), [])}
        b = {GridPos(0, 0): (SolveCost(0, 2000), [])}
        self.assertFalse(_score_better(_score(a), _score(b)))


class TeeMasksContainingTests(unittest.TestCase):
    """Vocabulary item 2's building block: the 2 TEE masks that are a
    strict superset of a given ELBOW's 2 openings."""

    def test_exactly_two_results_for_every_elbow(self):
        for m in range(16):
            if shape_of(m) != Shape.ELBOW:
                continue
            tees = _tee_masks_containing(m)
            self.assertEqual(len(tees), 2)
            for t in tees:
                self.assertEqual(shape_of(t), Shape.TEE)
                self.assertEqual(t & m, m)  # strict superset: every elbow bit survives

    def test_worked_example_NE_elbow(self):
        self.assertEqual(sorted(_tee_masks_containing(N | E)), sorted([N | E | S, N | E | W]))


class FrontierElbowCandidatesTests(unittest.TestCase):
    """Phase 1's candidate generator: ELBOW cells sitting on the boundary
    between a reachable cell set and the rest of the board, on either
    side of that boundary."""

    def test_elbow_just_outside_the_reach_set_is_a_candidate(self):
        b = Board(3)
        b.set_mask(GridPos(1, 1), 3)  # ELBOW, just outside
        reach = {GridPos(0, 1)}
        self.assertIn(GridPos(1, 1), _frontier_elbow_candidates(b, reach))

    def test_elbow_just_inside_the_reach_set_is_a_candidate(self):
        b = Board(3)
        b.set_mask(GridPos(1, 1), 3)  # ELBOW, inside reach, with an outside neighbour
        reach = {GridPos(1, 1)}
        self.assertIn(GridPos(1, 1), _frontier_elbow_candidates(b, reach))

    def test_elbow_entirely_surrounded_by_reach_is_not_a_candidate(self):
        b = Board(3)
        for p in b.all_cells():
            b.set_mask(p, 15)
        b.set_mask(GridPos(1, 1), 3)  # ELBOW, but every neighbour is also in reach
        reach = set(b.all_cells())
        self.assertNotIn(GridPos(1, 1), _frontier_elbow_candidates(b, reach))

    def test_non_elbow_shapes_are_never_candidates(self):
        b = Board(3)
        b.set_mask(GridPos(1, 1), 5)  # STRAIGHT, on the boundary
        reach = {GridPos(0, 1)}
        self.assertNotIn(GridPos(1, 1), _frontier_elbow_candidates(b, reach))


class RepairBalanceReachabilityPhaseTests(unittest.TestCase):
    """MG-19 phase 1 (module docstring): restoring MG-6 reachability via
    ELBOW -> TEE retype, when a spawn has no G_T route at all -- the gap
    MG-19's literal pseudocode leaves open (OPEN_QUESTIONS.md OQ-11)."""

    def test_elbow_blocking_a_straight_through_pass_is_retyped_and_fixes_reachability(self):
        """TM-11: an ELBOW can never carry a straight-through pair at any
        rotation -- re-orientation (vocabulary item 1) cannot fix this
        (TM-12: carries() depends only on shape); only a retype can."""
        b = Board(5)
        hub, spawn = [GridPos(0, 2)], GridPos(4, 2)
        b.set_mask(GridPos(0, 2), 15)
        b.set_mask(GridPos(1, 2), E | W)
        b.set_mask(GridPos(2, 2), N | E)  # ELBOW: blocks the straight-through pass
        b.set_mask(GridPos(3, 2), E | W)
        b.set_mask(spawn, 15)

        self.assertIsNone(solve_all(b, hub, [spawn])[spawn])

        outcome = repair_balance(b, root_key(1, 0, 1), hub=hub, spawn_cells=[spawn])
        self.assertTrue(outcome.converged)
        self.assertEqual(shape_of(b.mask_at(GridPos(2, 2))), Shape.TEE)
        self.assertIsNotNone(solve_all(b, hub, [spawn])[spawn])

    def test_reorientation_alone_never_fixes_a_pure_shape_mismatch(self):
        """Documents the module's own stated reasoning: re-orienting the
        blocking ELBOW through all 4 of its own rotations never produces a
        straight-through pair, since carries() is rotation-invariant."""
        from snail_labyrinth.tiles import cw

        m = N | E
        seen = {m}
        cur = m
        for _ in range(3):
            cur = cw(cur)
            seen.add(cur)
        for rotated in seen:
            self.assertEqual(shape_of(rotated), Shape.ELBOW)

    def test_two_elbows_in_a_row_are_each_retyped_as_needed(self):
        """Needs 2 edits, one per ELBOW -- on a board just large enough
        (10x10) that `repair_balance`'s own 3%-of-cells budget
        (`floor(100*3/100) == 3`) has room for both. A 6x6 board's budget
        (`floor(36*3/100) == 1`) would stop after the first edit, which is
        a property of the budget itself (asserted separately below), not a
        bug in the repair loop -- this test is specifically about chaining
        two retypes, so it needs enough budget to do that."""
        b = Board(10)
        hub, spawn = [GridPos(0, 2)], GridPos(5, 2)
        b.set_mask(GridPos(0, 2), 15)
        b.set_mask(GridPos(1, 2), E | W)
        b.set_mask(GridPos(2, 2), N | E)  # ELBOW #1
        b.set_mask(GridPos(3, 2), N | E)  # ELBOW #2
        b.set_mask(GridPos(4, 2), E | W)
        b.set_mask(spawn, 15)
        outcome = repair_balance(b, root_key(2, 0, 1), hub=hub, spawn_cells=[spawn])
        self.assertTrue(outcome.converged)
        self.assertEqual(outcome.edits_applied, 2)
        self.assertIsNotNone(solve_all(b, hub, [spawn])[spawn])

    def test_edit_budget_is_floor_of_three_percent_of_cells(self):
        """The literal cap, pinned down: a board too small to afford a
        second edit must stop after exactly one, converged or not."""
        b = Board(6)
        hub, spawn = [GridPos(0, 2)], GridPos(5, 2)
        b.set_mask(GridPos(0, 2), 15)
        b.set_mask(GridPos(1, 2), E | W)
        b.set_mask(GridPos(2, 2), N | E)
        b.set_mask(GridPos(3, 2), N | E)
        b.set_mask(GridPos(4, 2), E | W)
        b.set_mask(spawn, 15)
        outcome = repair_balance(b, root_key(2, 0, 1), hub=hub, spawn_cells=[spawn])
        self.assertEqual(outcome.edits_applied, 1)
        self.assertFalse(outcome.converged)

    def test_terminates_cleanly_when_no_elbow_is_on_the_frontier(self):
        """A spawn walled off entirely by Rock has nothing phase 1's
        vocabulary can do -- must report converged=False, not loop."""
        b = Board(3)
        hub, spawn = [GridPos(0, 1)], GridPos(2, 1)
        b.set_mask(GridPos(0, 1), 15)
        b.set_mask(GridPos(1, 1), 0)  # Rock: not an ELBOW, retype vocabulary doesn't apply
        b.set_mask(spawn, 15)
        outcome = repair_balance(b, root_key(3, 0, 1), hub=hub, spawn_cells=[spawn], max_iters=8)
        self.assertFalse(outcome.converged)
        self.assertEqual(b.mask_at(GridPos(1, 1)), 0)  # untouched


class RepairBalanceFairnessPhaseTests(unittest.TestCase):
    """MG-19 phase 2: the literal pseudocode, once every spawn already has
    a route -- re-orient first, then retype, to close an MG-11/MG-14 gap."""

    def test_reorientation_closes_an_MG11_gap_between_two_spawns(self):
        """One spawn's route passes through a Straight on the wrong axis
        (one wasted rotation card); the other's route is already optimal.
        Re-orienting the misoriented Straight into place is strictly
        cheaper than any retype, so vocabulary item 1 alone must suffice."""
        b = Board(5)
        hub = [GridPos(2, 2)]
        fast, slow = GridPos(0, 2), GridPos(4, 2)
        b.set_mask(GridPos(2, 2), 15)
        b.set_mask(GridPos(1, 2), E | W)
        b.set_mask(fast, 15)
        b.set_mask(GridPos(3, 2), N | S)  # misoriented Straight, needs E-W
        b.set_mask(slow, 15)

        before = solve_all(b, hub, [fast, slow])
        self.assertFalse(mg11_holds(before))

        outcome = repair_balance(b, root_key(4, 0, 1), hub=hub, spawn_cells=[fast, slow])
        self.assertTrue(outcome.converged)
        self.assertEqual(b.mask_at(GridPos(3, 2)), E | W)  # re-oriented in place, not retyped

        after = solve_all(b, hub, [fast, slow])
        self.assertTrue(mg11_holds(after))
        self.assertTrue(mg14_holds(after))
        self.assertEqual(after[fast][0], after[slow][0])

    def test_already_balanced_board_converges_in_zero_edits(self):
        b = Board(5)
        hub = [GridPos(2, 2)]
        a, c = GridPos(0, 2), GridPos(4, 2)
        b.set_mask(GridPos(2, 2), 15)
        b.set_mask(GridPos(1, 2), E | W)
        b.set_mask(a, 15)
        b.set_mask(GridPos(3, 2), E | W)
        b.set_mask(c, 15)
        outcome = repair_balance(b, root_key(5, 0, 1), hub=hub, spawn_cells=[a, c])
        self.assertEqual(outcome, BalanceOutcome(0, True, 0))

    def test_never_touches_a_protected_cell(self):
        """'repair never touches Hub/Apron/StartPads' -- even a cell on the
        slow spawn's own path must be skipped if it's marked protected."""
        b = Board(5)
        hub = [GridPos(2, 2)]
        fast, slow = GridPos(0, 2), GridPos(4, 2)
        b.set_mask(GridPos(2, 2), 15)
        b.set_mask(GridPos(1, 2), E | W)
        b.set_mask(fast, 15)
        b.set_mask(GridPos(3, 2), N | S)  # the only cell that could help, but...
        b.set_mask(slow, 15)
        outcome = repair_balance(
            b,
            root_key(6, 0, 1),
            hub=hub,
            spawn_cells=[fast, slow],
            protected={GridPos(2, 2), fast, slow, GridPos(3, 2)},  # ...marked protected
            max_iters=4,
        )
        self.assertFalse(outcome.converged)
        self.assertEqual(b.mask_at(GridPos(3, 2)), N | S)  # untouched

    def test_oscillation_guard_excludes_cells_used_by_three_or_more_spawns(self):
        """'never edits a cell on >= 3 spawns' optimal routes' (prevents
        oscillation). Verified directly against `_repair_fairness_step`'s
        usage-counting, on hand-built `results` rather than a real board:
        a tiny board cannot host 3+ independent spawns sharing one interior
        cell without the Hub/Apron geometry itself already claiming it, so
        this is the only way to isolate the guard on its own.
        """
        b = Board(5)
        hub = [GridPos(2, 2)]
        choke = GridPos(1, 2)
        b.set_mask(GridPos(2, 2), 15)
        b.set_mask(choke, N | S)  # the only cell editing would help

        results = {
            GridPos(0, 0): (SolveCost(0, 1000), [GridPos(0, 0), choke, GridPos(2, 2)]),
            GridPos(0, 1): (SolveCost(0, 1000), [GridPos(0, 1), choke, GridPos(2, 2)]),
            GridPos(0, 3): (SolveCost(0, 2000), [GridPos(0, 3), choke, GridPos(2, 2)]),
            GridPos(4, 2): (SolveCost(0, 3000), [GridPos(4, 2), GridPos(2, 2)]),
        }
        edited = _repair_fairness_step(
            b, root_key(7, 0, 1), hub, list(results.keys()), results, protected={GridPos(2, 2)}
        )
        # `choke` is used by 3 of the 4 spawns' paths -- must never be chosen,
        # even though it is the only cell in hi_path - lo_path here.
        self.assertNotEqual(edited, choke)


class RepairBalanceAgainstTheRealGeneratorTests(unittest.TestCase):
    """MG-19 applied to real `generate_board` output (layers 1-3, post
    MG-18 repair). A small, fixed seed sweep -- see the module-level note
    on performance; each `repair_balance` call can run several `solve_all`
    Dijkstras per candidate tried, on top of `generate_board`'s own cost
    (PROGRESS.md's "Performance" section).
    """

    SEEDS = (0, 1, 2)

    def test_never_regresses_reachability(self):
        for n in (8, 16):
            for seed in self.SEEDS:
                with self.subTest(n=n, seed=seed):
                    rk = root_key(seed, 0, 1)
                    board = generate_board(n, rk)
                    hub = hub_cells(n)
                    spawn_cells = spawns(n)
                    before = solve_all(board, hub, spawn_cells)
                    before_reachable = {s for s, r in before.items() if r is not None}
                    repair_balance(board, rk, max_iters=64)
                    after = solve_all(board, hub, spawn_cells)
                    after_reachable = {s for s, r in after.items() if r is not None}
                    self.assertTrue(before_reachable <= after_reachable)

    def test_never_touches_hub_apron_or_spawn_pads(self):
        for n in (8, 16):
            for seed in self.SEEDS:
                with self.subTest(n=n, seed=seed):
                    rk = root_key(seed, 0, 1)
                    board = generate_board(n, rk)
                    from snail_labyrinth.geometry import apron_cells

                    protected = set(hub_cells(n)) | set(apron_cells(n)) | set(spawns(n))
                    before = {c: board.mask_at(c) for c in protected}
                    repair_balance(board, rk, max_iters=64)
                    after = {c: board.mask_at(c) for c in protected}
                    self.assertEqual(before, after)

    def test_edit_budget_is_never_exceeded(self):
        for n in (8, 16):
            for seed in self.SEEDS:
                with self.subTest(n=n, seed=seed):
                    rk = root_key(seed, 0, 1)
                    board = generate_board(n, rk)
                    outcome = repair_balance(board, rk, max_iters=64)
                    self.assertLessEqual(outcome.edits_applied, max(1, (n * n * 3) // 100))

    def test_is_deterministic(self):
        n = 8
        seed = 0
        rk = root_key(seed, 0, 1)
        b1 = generate_board(n, rk)
        b2 = generate_board(n, rk)
        o1 = repair_balance(b1, rk, max_iters=64)
        o2 = repair_balance(b2, rk, max_iters=64)
        self.assertEqual(o1, o2)
        self.assertEqual(b1.mask, b2.mask)


class TryRevertRockSegmentTests(unittest.TestCase):
    """MG-19 vocabulary item 3, isolated from the fairness-step candidate
    machinery. See OPEN_QUESTIONS.md OQ-12 for why item 3 cannot be driven
    by `P[hi] \\ P[lo]` the way items 1-2 are (a Rock cell is never part
    of any spawn's shortest path).
    """

    def test_reverts_every_cell_in_the_segment_when_improves_says_yes(self):
        b = Board(3)
        b.set_mask(GridPos(0, 1), N | E | S | W)
        b.set_mask(GridPos(1, 1), 0)
        b.set_mask(GridPos(2, 1), 0)
        segment = RockSegment((GridPos(1, 1), GridPos(2, 1)), (E | W, E | W))
        self.assertTrue(
            _try_revert_rock_segment(b, segment, protected=set(), improves=lambda: True)
        )
        self.assertEqual(b.mask_at(GridPos(1, 1)), E | W)
        self.assertEqual(b.mask_at(GridPos(2, 1)), E | W)

    def test_restores_every_cell_to_rock_when_improves_says_no(self):
        """Not a partial revert -- either the whole segment goes back, or
        none of it does."""
        b = Board(3)
        b.set_mask(GridPos(1, 1), 0)
        b.set_mask(GridPos(2, 1), 0)
        segment = RockSegment((GridPos(1, 1), GridPos(2, 1)), (E | W, E | W))
        self.assertFalse(
            _try_revert_rock_segment(b, segment, protected=set(), improves=lambda: False)
        )
        self.assertEqual(b.mask_at(GridPos(1, 1)), 0)
        self.assertEqual(b.mask_at(GridPos(2, 1)), 0)

    def test_no_op_when_a_segment_cell_is_protected(self):
        """Should not occur in practice (layer 3 never rocks a protected
        cell) -- guarded defensively anyway, matching every other
        vocabulary item's own self-validation."""
        b = Board(3)
        b.set_mask(GridPos(1, 1), 0)
        segment = RockSegment((GridPos(1, 1),), (E | W,))
        self.assertFalse(
            _try_revert_rock_segment(
                b, segment, protected={GridPos(1, 1)}, improves=lambda: True
            )
        )
        self.assertEqual(b.mask_at(GridPos(1, 1)), 0)

    def test_no_op_when_a_segment_cell_is_no_longer_rock(self):
        """A stale record -- some earlier edit already changed this cell.
        Must not clobber whatever is there now."""
        b = Board(3)
        b.set_mask(GridPos(1, 1), N | E | S | W)  # no longer Rock
        segment = RockSegment((GridPos(1, 1),), (E | W,))
        self.assertFalse(
            _try_revert_rock_segment(b, segment, protected=set(), improves=lambda: True)
        )
        self.assertEqual(b.mask_at(GridPos(1, 1)), N | E | S | W)  # untouched


class RepairBalanceRockRevertPhaseTests(unittest.TestCase):
    """MG-19 vocabulary item 3, wired end-to-end through
    `_repair_fairness_step`/`repair_balance`."""

    def _build_board(self):
        """Hub at (3,1). `fast` reaches it in 3 tiles via a plain
        corridor. `slow` *could* reach it in 3 tiles too via a direct
        Rock at (5,1) -- but that Rock forces a 5-tile detour through row
        y=0 instead. Neither re-orienting nor retyping any detour cell can
        close the gap (every detour cell is already in the one
        orientation its single available path needs, and the one
        candidate ELBOW's missing directions lead off-board) -- only
        reverting the Rock segment can.
        """
        b = Board(7)
        hub = [GridPos(3, 1)]
        fast, slow = GridPos(0, 1), GridPos(6, 1)
        b.set_mask(hub[0], 15)
        b.set_mask(GridPos(1, 1), E | W)
        b.set_mask(GridPos(2, 1), E | W)
        b.set_mask(fast, 15)
        b.set_mask(GridPos(4, 1), W | N | E)  # TEE, missing S
        b.set_mask(GridPos(5, 1), 0)  # Rock: reverts to E|W
        b.set_mask(GridPos(6, 0), W | S)
        b.set_mask(GridPos(5, 0), E | W)
        b.set_mask(GridPos(4, 0), S | E)
        b.set_mask(slow, 15)
        segment = RockSegment((GridPos(5, 1),), (E | W,))
        return b, hub, fast, slow, segment

    def test_reverting_the_rock_closes_the_MG11_gap(self):
        b, hub, fast, slow, segment = self._build_board()
        before = solve_all(b, hub, [fast, slow])
        self.assertFalse(mg11_holds(before))

        outcome = repair_balance(
            b, root_key(8, 0, 1), hub=hub, spawn_cells=[fast, slow], rock_segments=[segment]
        )
        self.assertTrue(outcome.converged)
        self.assertEqual(outcome.edits_applied, 1)
        self.assertEqual(b.mask_at(GridPos(5, 1)), E | W)  # reverted to its pre-accretion mask

        after = solve_all(b, hub, [fast, slow])
        self.assertTrue(mg11_holds(after))
        self.assertTrue(mg14_holds(after))
        self.assertEqual(after[fast][0], after[slow][0])

    def test_without_the_segment_record_the_same_board_cannot_converge(self):
        """Control: omitting `rock_segments` entirely (every pre-existing
        caller's default) leaves the Rock in place -- items 1-2 alone
        cannot close this particular gap, confirming the scenario above
        actually needs item 3, not merely benefits from it.
        """
        b, hub, fast, slow, _segment = self._build_board()
        outcome = repair_balance(b, root_key(8, 0, 1), hub=hub, spawn_cells=[fast, slow], max_iters=8)
        self.assertFalse(outcome.converged)
        self.assertEqual(b.mask_at(GridPos(5, 1)), 0)  # Rock, untouched

    def test_reachability_phase_never_consults_rock_segments(self):
        """OQ-12: layer 3's own accept condition already guarantees a rock
        segment can never be the *cause* of a spawn becoming unreachable,
        so vocabulary item 3 only ever belongs to the fairness phase.
        Pinned here as an executable guard: a spawn walled off by a
        genuine Rock (not an accretion the module knows about) must not
        converge, even when an (irrelevant) segment is supplied -- if
        phase 1 ever started consulting `rock_segments`, this would be
        the first test to catch a segment being applied somewhere it
        should not.
        """
        b = Board(3)
        hub, spawn = [GridPos(0, 1)], GridPos(2, 1)
        b.set_mask(GridPos(0, 1), 15)
        b.set_mask(GridPos(1, 1), 0)  # Rock, sealing the only route
        b.set_mask(spawn, 15)
        unrelated_segment = RockSegment((GridPos(1, 1),), (E | W,))
        outcome = repair_balance(
            b,
            root_key(9, 0, 1),
            hub=hub,
            spawn_cells=[spawn],
            rock_segments=[unrelated_segment],
            max_iters=8,
        )
        self.assertFalse(outcome.converged)
        self.assertEqual(b.mask_at(GridPos(1, 1)), 0)  # untouched by phase 1


class GenerateBalancedBoardTests(unittest.TestCase):
    """`balance.generate_balanced_board` -- the real, full generator entry
    point: MG-17 layers 1-3, MG-18, and MG-19 (including its own
    retry-on-reject). See OPEN_QUESTIONS.md OQ-12.
    """

    def test_converges_on_a_small_sweep(self):
        for n in (8, 12):
            for seed in range(5):
                with self.subTest(n=n, seed=seed):
                    rk = root_key(seed, 0, 1)
                    result = generate_balanced_board(n, rk, max_attempts=8)
                    self.assertIsInstance(result, GeneratedBoard)
                    self.assertTrue(result.balance_outcome.converged)
                    results = solve_all(result.board, hub_cells(n), spawns(n))
                    self.assertTrue(all(r is not None for r in results.values()))
                    self.assertTrue(mg11_holds(results))
                    self.assertTrue(mg14_holds(results))

    def test_attempt_0_uses_attempt_key_not_the_raw_root_key(self):
        """OQ-12: every attempt, including the first, runs under
        `attempt_key(root_key, i)` -- not the raw `root_key` for `i == 0`
        -- so the very first attempt's board must match a manually
        assembled pipeline seeded with `attempt_key(root_key, 0)`, not
        with `root_key` itself.
        """
        n = 8
        rk = root_key(0, 0, 1)
        result = generate_balanced_board(n, rk, max_attempts=1)
        self.assertEqual(result.generation_key, attempt_key(rk, 0))
        self.assertNotEqual(result.generation_key, rk)

    def test_pinned_seed_needing_several_attempts_still_converges(self):
        """Seed 6 at N=8 (empirically found, see reference/PROGRESS.md's
        measurement sweep) needs 4 whole-pipeline attempts before
        `repair_balance` converges -- pinned as a concrete regression test
        of the retry loop itself, not just the common single-attempt
        case `test_converges_on_a_small_sweep` already covers.
        """
        rk = root_key(6, 0, 1)
        result = generate_balanced_board(8, rk, max_attempts=8)
        self.assertTrue(result.balance_outcome.converged)
        self.assertEqual(result.attempts, 4)
        self.assertEqual(result.generation_key, attempt_key(rk, 3))

    def test_exhausting_max_attempts_returns_the_last_board_honestly(self):
        """A `max_attempts` far too small to let the pinned seed above
        converge must not raise or loop forever -- it returns the last
        attempt's board with `converged=False` (MG-20's "never fails a
        match start", applied by analogy -- MG-19 itself states no rule
        for this case; see OPEN_QUESTIONS.md OQ-12)."""
        rk = root_key(6, 0, 1)
        result = generate_balanced_board(8, rk, max_attempts=1)
        self.assertFalse(result.balance_outcome.converged)
        self.assertEqual(result.attempts, 1)
        self.assertEqual(result.generation_key, attempt_key(rk, 0))
        self.assertIsNotNone(result.board)

    def test_is_deterministic(self):
        rk = root_key(6, 0, 1)
        r1 = generate_balanced_board(8, rk, max_attempts=8)
        r2 = generate_balanced_board(8, rk, max_attempts=8)
        self.assertEqual(r1.generation_key, r2.generation_key)
        self.assertEqual(r1.attempts, r2.attempts)
        self.assertEqual(r1.board.mask, r2.board.mask)


if __name__ == "__main__":
    unittest.main()
