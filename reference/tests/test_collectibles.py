"""Tests for snail_labyrinth.collectibles -- MG-20 (the dart-throwing
relaxation ladder), MG-21 (density-driven counts), and MG-22's orbit
placement (gems/upgrades as whole C4 quadruples).
"""

import unittest
from fractions import Fraction

from snail_labyrinth.collectibles import (
    COLLECTIBLE_MIN_DISTANCE_DEFAULTS,
    DARTS_PER_LEVEL,
    DENSITY_FACTORS,
    GEM_BASE_COUNT,
    MIN_DISTANCE_FLOOR,
    UPGRADE_BASE_COUNT,
    UPGRADE_CAP,
    CollectibleLayout,
    _round_half_up,
    dart_throw_placement,
    fundamental_domain_candidates,
    gem_count_for_density,
    generate_collectibles,
    manhattan,
    place_collectible_orbits,
    protected_from_collectibles,
    round_to_multiple_of_4,
    upgrade_count_for_density,
)
from snail_labyrinth.generator import c4_orbit, canonical_representative, generate_board, generate_layers_1_and_2
from snail_labyrinth.geometry import apron_cells, hub_cells, spawns
from snail_labyrinth.tiles import Board, GridPos, Shape, TileFlags, shape_of

PRESET_SIZES = (8, 12, 16, 20, 24)


class _ScriptedStream:
    """A fake `Pcg32`-shaped stream that cycles through a fixed list of
    indices, so `dart_throw_placement`'s behaviour can be pinned down
    exactly rather than relying on a real PRNG's statistics.
    """

    def __init__(self, indices):
        self._indices = list(indices)
        self._i = 0

    def next_below(self, n: int) -> int:
        v = self._indices[self._i % len(self._indices)]
        self._i += 1
        assert 0 <= v < n, f"scripted index {v} out of range for n={n}"
        return v


class _ExplodingStream:
    """A fake stream that raises if ever asked for a draw -- used to
    confirm `dart_throw_placement` short-circuits before touching the
    stream at all (count <= 0 or no candidates).
    """

    def next_below(self, n: int) -> int:
        raise AssertionError("stream must not be drawn from in this case")


class ManhattanDistanceTests(unittest.TestCase):
    def test_manhattan_basic(self):
        self.assertEqual(manhattan(GridPos(0, 0), GridPos(3, 4)), 7)
        self.assertEqual(manhattan(GridPos(5, 5), GridPos(5, 5)), 0)
        self.assertEqual(manhattan(GridPos(2, 0), GridPos(0, 2)), 4)


class DartThrowPlacementShortCircuitTests(unittest.TestCase):
    """MG-20: "never an unbounded loop" starts with never looping, or
    drawing from the stream, at all for a degenerate request.
    """

    def test_zero_count_short_circuits_without_touching_stream(self):
        result = dart_throw_placement(_ExplodingStream(), [GridPos(0, 0)], 0, 1)
        self.assertEqual(result.cells, ())
        self.assertEqual(result.shortfall, 0)

    def test_negative_count_short_circuits_without_touching_stream(self):
        result = dart_throw_placement(_ExplodingStream(), [GridPos(0, 0)], -3, 1)
        self.assertEqual(result.cells, ())
        self.assertEqual(result.shortfall, 0)

    def test_empty_candidates_short_circuits_without_touching_stream(self):
        result = dart_throw_placement(_ExplodingStream(), [], 5, 1)
        self.assertEqual(result.cells, ())
        self.assertEqual(result.shortfall, 5)


class DartThrowPlacementLadderTests(unittest.TestCase):
    """MG-20's relaxation ladder, pinned down with a scripted stream so
    the exact dart sequence is known.
    """

    def test_ladder_relaxes_down_to_the_cell_that_finally_fits(self):
        # Three candidates, all mutually within distance 2 of the first.
        # Cycling darts [0, 1, 2] forever: (0,0) accepts immediately; (1,0)
        # is always too close (distance 1) at every level down to 1 -- it
        # should NEVER be the one that closes the gap; (2,0) is distance 2
        # from (0,0), so it only clears the constraint once the ladder has
        # relaxed all the way to min_distance == 2.
        candidates = [GridPos(0, 0), GridPos(1, 0), GridPos(2, 0)]
        stream = _ScriptedStream([0, 1, 2])
        result = dart_throw_placement(stream, candidates, count=2, min_distance=5)
        self.assertEqual(result.shortfall, 0)
        self.assertEqual(set(result.cells), {GridPos(0, 0), GridPos(2, 0)})
        self.assertEqual(result.final_min_distance, 2)

    def test_shortfall_reported_at_the_floor_not_raised(self):
        # Only one candidate exists at all; a second can never be placed,
        # at any distance. The ladder must walk all the way to the floor
        # and then report a shortfall, never raise and never loop forever.
        candidates = [GridPos(0, 0)]
        stream = _ScriptedStream([0])
        result = dart_throw_placement(
            stream, candidates, count=2, min_distance=5, darts_per_level=10
        )
        self.assertEqual(result.cells, (GridPos(0, 0),))
        self.assertEqual(result.shortfall, 1)
        self.assertEqual(result.final_min_distance, MIN_DISTANCE_FLOOR)

    def test_darts_per_level_and_floor_are_respected(self):
        # Same impossible-second-placement setup, but confirm the loop
        # actually terminates in a bounded number of stream draws:
        # (min_distance - floor + 1) levels x darts_per_level each.
        candidates = [GridPos(0, 0)]
        min_distance = 5
        floor = 2
        darts_per_level = 7

        class _CountingStream(_ScriptedStream):
            def __init__(self):
                super().__init__([0])
                self.draws = 0

            def next_below(self, n):
                self.draws += 1
                return super().next_below(n)

        stream = _CountingStream()
        result = dart_throw_placement(
            stream,
            candidates,
            count=2,
            min_distance=min_distance,
            darts_per_level=darts_per_level,
            floor=floor,
        )
        levels = min_distance - floor + 1
        self.assertEqual(stream.draws, levels * darts_per_level)
        self.assertEqual(result.final_min_distance, floor)
        self.assertEqual(result.shortfall, 1)

    def test_default_constants_match_the_spec(self):
        # MG-20: "200 darts ... repeat to a floor of 1".
        self.assertEqual(DARTS_PER_LEVEL, 200)
        self.assertEqual(MIN_DISTANCE_FLOOR, 1)

    def test_expand_occupies_more_than_the_thrown_cell_but_is_not_reported(self):
        # `expand` must block future darts from landing on the "shadow"
        # cells it occupies, but the result's own `cells` must only ever
        # list the literally-thrown dart, never its expansion.
        candidates = [GridPos(0, 0), GridPos(1, 0), GridPos(5, 0)]
        stream = _ScriptedStream([0, 1, 2])
        result = dart_throw_placement(
            stream,
            candidates,
            count=2,
            min_distance=1,
            expand=lambda c: (c, GridPos(c.x + 1, c.y)),
        )
        self.assertEqual(result.cells, (GridPos(0, 0), GridPos(5, 0)))
        self.assertNotIn(GridPos(1, 0), result.cells)
        self.assertEqual(result.shortfall, 0)

    def test_already_occupied_blocks_candidates_up_front(self):
        candidates = [GridPos(0, 0), GridPos(5, 0)]
        stream = _ScriptedStream([0, 1])
        result = dart_throw_placement(
            stream,
            candidates,
            count=2,
            min_distance=1,
            already_occupied=[GridPos(0, 0)],
        )
        # (0,0) is pre-occupied, so only (5,0) can ever be accepted.
        self.assertEqual(result.cells, (GridPos(5, 0),))
        self.assertEqual(result.shortfall, 1)

    def test_deterministic_for_the_same_scripted_sequence(self):
        candidates = [GridPos(x, 0) for x in range(10)]
        indices = [3, 7, 1, 9, 0, 5, 2, 8, 4, 6] * 3
        r1 = dart_throw_placement(_ScriptedStream(indices), candidates, 3, 2)
        r2 = dart_throw_placement(_ScriptedStream(indices), candidates, 3, 2)
        self.assertEqual(r1, r2)

    def test_every_accepted_pair_respects_the_final_min_distance(self):
        candidates = [GridPos(x, 0) for x in range(12)]
        indices = list(range(12)) * 20
        result = dart_throw_placement(_ScriptedStream(indices), candidates, 4, 3)
        cells = result.cells
        for i, a in enumerate(cells):
            for b in cells[i + 1 :]:
                self.assertGreaterEqual(manhattan(a, b), result.final_min_distance)


class RoundingHelperTests(unittest.TestCase):
    """MG-21's two rounding steps, read as "round half away from zero"
    throughout (reference/OPEN_QUESTIONS.md OQ-15).
    """

    def test_round_half_up_exact_values(self):
        self.assertEqual(_round_half_up(Fraction(0)), 0)
        self.assertEqual(_round_half_up(Fraction(10)), 10)
        self.assertEqual(_round_half_up(Fraction(1, 4)), 0)
        self.assertEqual(_round_half_up(Fraction(3, 4)), 1)

    def test_round_half_up_ties_round_up(self):
        self.assertEqual(_round_half_up(Fraction(5, 2)), 3)
        self.assertEqual(_round_half_up(Fraction(1, 2)), 1)

    def test_round_to_multiple_of_4_exhaustive_small_range(self):
        for value in range(0, 21):
            result = round_to_multiple_of_4(value)
            self.assertEqual(result % 4, 0)
            # It must be one of the two nearest multiples of 4, and on an
            # exact tie (remainder 2) it must be the larger one.
            lower = (value // 4) * 4
            upper = lower + 4
            if value - lower < upper - value:
                self.assertEqual(result, lower)
            elif value - lower > upper - value:
                self.assertEqual(result, upper)
            else:
                self.assertEqual(result, upper, "exact tie must round up")


class DensityCountTests(unittest.TestCase):
    """MG-21: `count = round(base x densityFactor x (N/16)**2)`, rounded
    to a multiple of 4 (and capped at 8 for upgrades).
    """

    def test_density_factors_match_the_spec(self):
        self.assertEqual(set(DENSITY_FACTORS), {"low", "medium", "high"})
        self.assertEqual(DENSITY_FACTORS["low"], Fraction(3, 5))
        self.assertEqual(DENSITY_FACTORS["medium"], Fraction(1, 1))
        self.assertEqual(DENSITY_FACTORS["high"], Fraction(8, 5))

    def test_medium_at_16_reproduces_the_gdd_examples(self):
        # MG-21: "Medium at 16x16 reproduces the GDD's own examples
        # exactly" -- (16/16)**2 == 1 is the formula's anchor point.
        self.assertEqual(gem_count_for_density("medium", 16), round_to_multiple_of_4(GEM_BASE_COUNT))
        self.assertEqual(
            upgrade_count_for_density("medium", 16),
            min(round_to_multiple_of_4(UPGRADE_BASE_COUNT), UPGRADE_CAP),
        )
        self.assertEqual(gem_count_for_density("medium", 16), 12)
        self.assertEqual(upgrade_count_for_density("medium", 16), 8)

    def test_counts_are_always_multiples_of_4(self):
        for n in PRESET_SIZES:
            for density in DENSITY_FACTORS:
                self.assertEqual(gem_count_for_density(density, n) % 4, 0)
                self.assertEqual(upgrade_count_for_density(density, n) % 4, 0)

    def test_upgrade_cap_is_never_exceeded(self):
        for n in PRESET_SIZES:
            for density in DENSITY_FACTORS:
                self.assertLessEqual(upgrade_count_for_density(density, n), UPGRADE_CAP)

    def test_gem_count_is_monotonic_in_density_at_fixed_size(self):
        for n in PRESET_SIZES:
            low = gem_count_for_density("low", n)
            medium = gem_count_for_density("medium", n)
            high = gem_count_for_density("high", n)
            self.assertLessEqual(low, medium)
            self.assertLessEqual(medium, high)

    def test_unknown_density_raises_keyerror(self):
        with self.assertRaises(KeyError):
            gem_count_for_density("ultra", 16)


class ProtectedFromCollectiblesTests(unittest.TestCase):
    def test_protected_set_is_hub_apron_and_spawns_disjoint_union(self):
        n = 16
        protected = protected_from_collectibles(n)
        hub = set(hub_cells(n))
        apron = set(apron_cells(n))
        spawn_set = set(spawns(n))
        self.assertEqual(protected, hub | apron | spawn_set)
        self.assertEqual(len(hub) + len(apron) + len(spawn_set), len(protected))  # no overlap

    def test_protected_set_sizes_for_every_preset(self):
        for n in PRESET_SIZES:
            protected = protected_from_collectibles(n)
            self.assertEqual(len(protected), len(hub_cells(n)) + len(apron_cells(n)) + len(spawns(n)))


class FundamentalDomainCandidatesTests(unittest.TestCase):
    def test_candidate_count_matches_board_minus_protected_over_4(self):
        n = 16
        board = generate_layers_1_and_2(n, 42)  # no rocks exist at this stage
        candidates = fundamental_domain_candidates(board)
        expected = (n * n - len(protected_from_collectibles(n))) // 4
        self.assertEqual(len(candidates), expected)

    def test_every_candidate_is_its_own_canonical_representative(self):
        n = 16
        board = generate_layers_1_and_2(n, 42)
        for c in fundamental_domain_candidates(board):
            self.assertEqual(canonical_representative(c, n), c)

    def test_no_candidate_is_protected(self):
        n = 16
        board = generate_layers_1_and_2(n, 42)
        protected = protected_from_collectibles(n)
        for c in fundamental_domain_candidates(board):
            self.assertNotIn(c, protected)

    def test_rock_on_a_representative_excludes_it(self):
        n = 8
        board = generate_layers_1_and_2(n, 7)
        before = fundamental_domain_candidates(board)
        rep = next(c for c in before if c not in protected_from_collectibles(n))
        self.assertEqual(canonical_representative(rep, n), rep)
        board.set_mask(rep, 0)  # Rock
        after = fundamental_domain_candidates(board)
        self.assertNotIn(rep, after)
        self.assertEqual(len(after), len(before) - 1)

    def test_rock_on_a_non_representative_orbit_member_still_excludes_the_representative(self):
        # Layer 3's rock accretion is not C4-symmetric, so a
        # representative can be open while one of its own rotated
        # siblings is Rock. Placing the orbit anyway would silently put a
        # collectible on a Rock cell the moment it went through layer 3
        # -- the whole orbit, not just the representative's own mask,
        # must be checked (this is the bug this increment's own
        # integration test against generate_board caught; see
        # reference/PROGRESS.md).
        n = 8
        board = generate_layers_1_and_2(n, 7)
        before = fundamental_domain_candidates(board)
        rep = before[0]
        orbit = c4_orbit(rep, n)
        non_rep = next(p for p in orbit if p != rep)
        board.set_mask(non_rep, 0)  # Rock, but not the orbit's representative
        after = fundamental_domain_candidates(board)
        self.assertNotIn(rep, after)
        self.assertEqual(len(after), len(before) - 1)

    def test_deterministic_row_major_order(self):
        n = 16
        board = generate_layers_1_and_2(n, 123)
        candidates = fundamental_domain_candidates(board)
        keys = [(p.y, p.x) for p in candidates]
        self.assertEqual(keys, sorted(keys))


def _assert_whole_c4_orbits(test_case, cells, n):
    """Every cell in `cells` must belong to a group of exactly 4 whose
    members are exactly `c4_orbit` of one representative -- MG-22's "place
    orbits, not individual items", checked on the output side.
    """
    remaining = set(cells)
    test_case.assertEqual(len(remaining), len(cells), "no duplicate cells")
    while remaining:
        cell = next(iter(remaining))
        rep = canonical_representative(cell, n)
        orbit = set(c4_orbit(rep, n))
        test_case.assertTrue(orbit <= remaining, "a full orbit must be present together")
        remaining -= orbit


class PlaceCollectibleOrbitsTests(unittest.TestCase):
    def test_rejects_non_multiple_of_4_totals(self):
        board = generate_layers_1_and_2(8, 1)
        with self.assertRaises(ValueError):
            place_collectible_orbits(board, 1, gem_total=5, upgrade_total=4, gem_min_distance=1, upgrade_min_distance=1)
        with self.assertRaises(ValueError):
            place_collectible_orbits(board, 1, gem_total=4, upgrade_total=3, gem_min_distance=1, upgrade_min_distance=1)

    def test_places_whole_orbits_with_correct_flags_and_no_overlap(self):
        n = 8
        board = generate_layers_1_and_2(n, 55)
        layout = place_collectible_orbits(
            board, 55, gem_total=4, upgrade_total=4, gem_min_distance=2, upgrade_min_distance=2
        )
        self.assertIsInstance(layout, CollectibleLayout)
        self.assertEqual(len(layout.gem_cells), 4)
        self.assertEqual(len(layout.upgrade_cells), 4)
        self.assertEqual(layout.gem_shortfall, 0)
        self.assertEqual(layout.upgrade_shortfall, 0)
        self.assertEqual(set(layout.gem_cells) & set(layout.upgrade_cells), set())

        _assert_whole_c4_orbits(self, layout.gem_cells, n)
        _assert_whole_c4_orbits(self, layout.upgrade_cells, n)

        for cell in layout.gem_cells:
            self.assertTrue(board.flags_at(cell) & TileFlags.HAS_GEM)
        for cell in layout.upgrade_cells:
            self.assertTrue(board.flags_at(cell) & TileFlags.HAS_SLOT)

    def test_deterministic_for_the_same_root_key(self):
        n = 8
        board1 = generate_layers_1_and_2(n, 909)
        board2 = generate_layers_1_and_2(n, 909)
        r1 = place_collectible_orbits(board1, 909, 4, 4, 2, 2)
        r2 = place_collectible_orbits(board2, 909, 4, 4, 2, 2)
        self.assertEqual(r1, r2)

    def test_no_placed_cell_is_protected_or_rock(self):
        n = 16
        board = generate_board(n, 321)  # full pipeline, includes rocks
        layout = place_collectible_orbits(board, 321, 8, 8, 2, 2)
        protected = protected_from_collectibles(n)
        for cell in layout.gem_cells + layout.upgrade_cells:
            self.assertNotIn(cell, protected)
            self.assertNotEqual(shape_of(board.mask_at(cell)), Shape.ROCK)


class GenerateCollectiblesTests(unittest.TestCase):
    def test_custom_requires_explicit_totals(self):
        board = generate_layers_1_and_2(8, 1)
        with self.assertRaises(ValueError):
            generate_collectibles(board, 1, density="custom")
        with self.assertRaises(ValueError):
            generate_collectibles(board, 1, density="custom", gem_total=4)

    def test_preset_density_rejects_explicit_totals(self):
        board = generate_layers_1_and_2(16, 1)
        with self.assertRaises(ValueError):
            generate_collectibles(board, 1, density="medium", gem_total=12)
        with self.assertRaises(ValueError):
            generate_collectibles(board, 1, density="medium", upgrade_total=8)

    def test_custom_rounds_and_caps_the_supplied_totals(self):
        n = 8
        board = generate_layers_1_and_2(n, 2)
        # 5 is not a multiple of 4; 9 upgrades exceeds the cap. Both must
        # be normalised before placement, not rejected outright, since
        # "custom makes the numeric fields authoritative" (MG-21) and the
        # rounding/capping is this module's own structural requirement
        # (OPEN_QUESTIONS.md OQ-15), not a user error.
        layout = generate_collectibles(board, 2, density="custom", gem_total=5, upgrade_total=9)
        self.assertEqual(len(layout.gem_cells), round_to_multiple_of_4(5))
        self.assertEqual(len(layout.upgrade_cells), min(round_to_multiple_of_4(9), UPGRADE_CAP))

    def test_density_presets_at_16_match_the_resolved_counts_with_no_shortfall(self):
        for density in ("low", "medium", "high"):
            board = generate_layers_1_and_2(16, 999)
            layout = generate_collectibles(board, 999, density=density)
            self.assertEqual(len(layout.gem_cells), gem_count_for_density(density, 16))
            self.assertEqual(len(layout.upgrade_cells), upgrade_count_for_density(density, 16))
            self.assertEqual(layout.gem_shortfall, 0)
            self.assertEqual(layout.upgrade_shortfall, 0)

    def test_min_distance_defaults_cover_every_preset_size(self):
        for n in PRESET_SIZES:
            self.assertIn(n, COLLECTIBLE_MIN_DISTANCE_DEFAULTS)
            gem_d, upg_d = COLLECTIBLE_MIN_DISTANCE_DEFAULTS[n]
            self.assertGreaterEqual(gem_d, 1)
            self.assertGreaterEqual(upg_d, 1)

    def test_real_pipeline_smoke_sweep(self):
        # A modest sweep against the full generate_board pipeline (rocks
        # included): no exception, every invariant checked, across a few
        # sizes and seeds -- kept small for the same cost reasons every
        # other integration sweep in this project states explicitly.
        for n in (8, 16):
            for seed in range(3):
                board = generate_board(n, 1000 + seed)
                layout = generate_collectibles(board, 1000 + seed, density="custom", gem_total=4, upgrade_total=4)
                protected = protected_from_collectibles(n)
                all_cells = layout.gem_cells + layout.upgrade_cells
                self.assertEqual(len(set(all_cells)), len(all_cells))
                for cell in all_cells:
                    self.assertTrue(board.in_bounds(cell))
                    self.assertNotIn(cell, protected)
                    self.assertNotEqual(shape_of(board.mask_at(cell)), Shape.ROCK)
                self.assertGreaterEqual(layout.gem_shortfall, 0)
                self.assertGreaterEqual(layout.upgrade_shortfall, 0)


if __name__ == "__main__":
    unittest.main()
