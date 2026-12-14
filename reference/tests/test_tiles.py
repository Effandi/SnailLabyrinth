"""Tests for snail_labyrinth.tiles -- spec rules TM-1..TM-5 and the
tile-algebra invariants listed in spec section 12.1.
"""
import unittest

from snail_labyrinth.tiles import (
    CANONICAL_MASK,
    DIRS,
    E,
    N,
    S,
    W,
    Shape,
    ccw,
    cw,
    mask_for,
    opp,
    orbit,
    orientation_of,
    popcount,
    shape,
    validate_dir,
    validate_mask,
)

ALL_MASKS = range(16)


class TestDirectionAlgebra(unittest.TestCase):
    """TM-2."""

    def test_cw_verbatim_spec_example(self):
        # TM-2 worked example: cw(0b0101 /* N-S */) == 0b1010 /* E-W */.
        self.assertEqual(cw(N | S), E | W)

    def test_cw_is_order_4(self):
        # Section 12.1: cw^4(m) == m, over all 16 masks.
        for m in ALL_MASKS:
            cur = m
            for _ in range(4):
                cur = cw(cur)
            self.assertEqual(cur, m, f"cw^4({m}) != {m}")

    def test_ccw_is_cw_inverse(self):
        # Section 12.1: ccw(cw(m)) == m.
        for m in ALL_MASKS:
            self.assertEqual(ccw(cw(m)), m)
            self.assertEqual(cw(ccw(m)), m)

    def test_opp_is_involution(self):
        # Section 12.1: opp(opp(d)) == d.
        for d in DIRS:
            self.assertEqual(opp(opp(d)), d)

    def test_opp_values(self):
        self.assertEqual(opp(N), S)
        self.assertEqual(opp(S), N)
        self.assertEqual(opp(E), W)
        self.assertEqual(opp(W), E)

    def test_opp_rejects_multi_bit_direction(self):
        # TM-2: opp(d) is defined for single-bit d only.
        with self.assertRaises(ValueError):
            opp(N | S)
        with self.assertRaises(ValueError):
            opp(0)
        with self.assertRaises(ValueError):
            opp(15)

    def test_cw_ccw_reject_out_of_range_masks(self):
        for bad in (-1, 16, 100):
            with self.assertRaises(ValueError):
                cw(bad)
            with self.assertRaises(ValueError):
                ccw(bad)

    def test_validate_dir_rejects_non_directions(self):
        for bad in (0, 3, 15, "N", 1.0):
            with self.assertRaises(ValueError):
                validate_dir(bad)


class TestPopcountInvariant(unittest.TestCase):
    """Section 12.1: popcount is invariant under cw/ccw -- the assertable
    form of CD-7's "ANY preserves popcount" statement, at the mask-algebra
    level (CD-7 itself is a card-system rule for a later increment).
    """

    def test_popcount_invariant_under_rotation(self):
        for m in ALL_MASKS:
            p = popcount(m)
            self.assertEqual(popcount(cw(m)), p)
            self.assertEqual(popcount(ccw(m)), p)


class TestShapeDerivation(unittest.TestCase):
    """TM-3, TM-4, TM-5."""

    def test_rock_is_mask_zero_not_a_separate_type(self):
        # TM-4.
        self.assertEqual(shape(0), Shape.ROCK)

    def test_shape_table_matches_spec_exactly(self):
        # TM-3's mask/shape table, transcribed.
        expected = {
            0: Shape.ROCK,
            1: Shape.DEAD_END, 2: Shape.DEAD_END, 4: Shape.DEAD_END, 8: Shape.DEAD_END,
            5: Shape.STRAIGHT, 10: Shape.STRAIGHT,
            3: Shape.ELBOW, 6: Shape.ELBOW, 12: Shape.ELBOW, 9: Shape.ELBOW,
            7: Shape.TEE, 14: Shape.TEE, 13: Shape.TEE, 11: Shape.TEE,
            15: Shape.CROSS,
        }
        self.assertEqual(sorted(expected), list(ALL_MASKS))
        for m, s in expected.items():
            self.assertEqual(shape(m), s, f"shape({m}) should be {s}")

    def test_shape_rejects_out_of_range_mask(self):
        with self.assertRaises(ValueError):
            shape(16)
        with self.assertRaises(ValueError):
            shape(-1)

    def test_tm5_rotation_is_a_noop_on_rock_and_cross(self):
        self.assertEqual(cw(0), 0)
        self.assertEqual(cw(15), 15)
        self.assertEqual(ccw(0), 0)
        self.assertEqual(ccw(15), 15)

    def test_tm5_cw_and_ccw_are_identical_on_a_straight(self):
        self.assertEqual(cw(5), ccw(5))
        self.assertEqual(cw(5), 10)
        self.assertEqual(cw(10), ccw(10))
        self.assertEqual(cw(10), 5)


class TestOrbit(unittest.TestCase):
    """TM-2 (orbit definition) and TM-3 (distinct-rotation-count table)."""

    def test_orbit_sizes_match_spec_table(self):
        expected_sizes = {
            Shape.ROCK: 1,
            Shape.DEAD_END: 4,
            Shape.STRAIGHT: 2,
            Shape.ELBOW: 4,
            Shape.TEE: 4,
            Shape.CROSS: 1,
        }
        for s, base in CANONICAL_MASK.items():
            self.assertEqual(len(orbit(base)), expected_sizes[s], s)

    def test_orbit_sizes_sum_to_16(self):
        # TM-3: "1 + 4 + 2 + 4 + 4 + 1 = 16."
        total = sum(len(orbit(base)) for base in CANONICAL_MASK.values())
        self.assertEqual(total, 16)

    def test_specific_orbits_match_spec_rows(self):
        self.assertEqual(set(orbit(1)), {1, 2, 4, 8})          # Dead End
        self.assertEqual(set(orbit(5)), {5, 10})               # Straight
        self.assertEqual(set(orbit(3)), {3, 6, 12, 9})         # Elbow
        self.assertEqual(set(orbit(7)), {7, 14, 13, 11})       # T-Junction
        self.assertEqual(set(orbit(0)), {0})                   # Rock
        self.assertEqual(set(orbit(15)), {15})                 # Cross

    def test_orbit_preserves_rotation_order(self):
        # orbit(m) = distinct[m, cw(m), cw^2(m), cw^3(m)] -- order matters,
        # not just membership.
        o = orbit(1)
        self.assertEqual(o, (1, cw(1), cw(cw(1)), cw(cw(cw(1)))))


class TestMaskShapeBijection(unittest.TestCase):
    """Section 12.1: mask <-> (shape, rotation) is a bijection, exhaustive
    over all 16 masks.
    """

    def test_round_trip_every_mask(self):
        for m in ALL_MASKS:
            s = shape(m)
            o = orientation_of(m)
            self.assertEqual(mask_for(s, o), m, f"round-trip failed for mask {m}")

    def test_bijection_has_no_collisions_and_covers_all_16(self):
        seen = {}
        for m in ALL_MASKS:
            key = (shape(m), orientation_of(m))
            self.assertNotIn(
                key, seen,
                f"{key} maps to both mask {seen.get(key)} and mask {m}",
            )
            seen[key] = m
        self.assertEqual(len(seen), 16)

    def test_validate_mask_rejects_bad_input(self):
        for bad in (-1, 16, 100, "5", 2.5, True, False):
            with self.assertRaises(ValueError):
                validate_mask(bad)


if __name__ == "__main__":
    unittest.main()
