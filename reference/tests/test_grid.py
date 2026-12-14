"""Tests for snail_labyrinth.grid -- spec rules TM-1, TM-6, TM-8, TM-9."""
import random
import unittest

from snail_labyrinth.grid import Grid, connected, pos_add, usable_exits
from snail_labyrinth.tiles import DIRS, E, N, S, W, opp

ALL_MASKS = range(16)


class TestGridIndexing(unittest.TestCase):
    """TM-1: cells are (x, y); index i = y*N + x."""

    def test_idx_formula(self):
        g = Grid(4)
        for y in range(4):
            for x in range(4):
                self.assertEqual(g.idx((x, y)), y * 4 + x)

    def test_in_bounds(self):
        g = Grid(4)
        self.assertTrue(g.in_bounds((0, 0)))
        self.assertTrue(g.in_bounds((3, 3)))
        self.assertFalse(g.in_bounds((-1, 0)))
        self.assertFalse(g.in_bounds((4, 0)))
        self.assertFalse(g.in_bounds((0, 4)))
        self.assertFalse(g.in_bounds((0, -1)))


class TestGridState(unittest.TestCase):
    """TM-6: mask[N*N], flags[N*N], version[N*N]; mask is authoritative."""

    def test_default_grid_is_all_rock_with_zeroed_flags_and_versions(self):
        g = Grid(3)
        self.assertEqual(g.mask, [0] * 9)
        self.assertEqual(g.flags, [0] * 9)
        self.assertEqual(g.version, [0] * 9)

    def test_constructing_from_an_explicit_mask_list(self):
        g = Grid(2, mask=[1, 2, 4, 8])
        self.assertEqual(g.mask[g.idx((0, 0))], 1)
        self.assertEqual(g.mask[g.idx((1, 0))], 2)
        self.assertEqual(g.mask[g.idx((0, 1))], 4)
        self.assertEqual(g.mask[g.idx((1, 1))], 8)

    def test_grid_rejects_wrong_length_or_bad_values_in_initial_mask(self):
        with self.assertRaises(ValueError):
            Grid(2, mask=[0, 1, 2])  # wrong length (n*n == 4)
        with self.assertRaises(ValueError):
            Grid(2, mask=[0, 1, 2, 99])  # out-of-range mask value

    def test_grid_rejects_non_positive_size(self):
        with self.assertRaises(ValueError):
            Grid(0)
        with self.assertRaises(ValueError):
            Grid(-1)

    def test_set_mask_validates_range_and_bounds(self):
        g = Grid(2)
        g.set_mask((0, 0), N | S)
        self.assertEqual(g.mask[g.idx((0, 0))], N | S)
        with self.assertRaises(ValueError):
            g.set_mask((0, 0), 99)
        with self.assertRaises(ValueError):
            g.set_mask((5, 5), N)

    def test_version_increments_on_every_mutation(self):
        g = Grid(2)
        p = (0, 0)
        self.assertEqual(g.version[g.idx(p)], 0)
        g.set_mask(p, N)
        self.assertEqual(g.version[g.idx(p)], 1)
        g.set_mask(p, S)
        self.assertEqual(g.version[g.idx(p)], 2)

    def test_version_wraps_as_u16(self):
        g = Grid(1)
        g.version[0] = 0xFFFF
        g.bump_version((0, 0))
        self.assertEqual(g.version[0], 0)


class TestConnectivity(unittest.TestCase):
    """TM-8: connectivity is mutual; a one-sided opening is a wall."""

    def test_one_sided_opening_is_a_wall(self):
        g = Grid(2)
        g.set_mask((0, 0), E)  # opens East...
        g.set_mask((1, 0), N)  # ...but the neighbour does not open West.
        self.assertFalse(connected(g, (0, 0), E))
        self.assertFalse(connected(g, (1, 0), W))

    def test_mutual_opening_is_connected(self):
        g = Grid(2)
        g.set_mask((0, 0), E)
        g.set_mask((1, 0), W)
        self.assertTrue(connected(g, (0, 0), E))
        self.assertTrue(connected(g, (1, 0), W))

    def test_connectivity_is_symmetric_property(self):
        # Section 12.1: connected(a,d) <=> connected(a+delta(d), opp(d)),
        # checked over random boards.
        rng = random.Random(1234)
        for _ in range(500):
            n = rng.randint(2, 8)
            mask = [rng.randint(0, 15) for _ in range(n * n)]
            g = Grid(n, mask=mask)
            a = (rng.randrange(n), rng.randrange(n))
            d = rng.choice(DIRS)
            b = pos_add(a, d)
            forward = connected(g, a, d)
            backward = connected(g, b, opp(d)) if g.in_bounds(b) else False
            self.assertEqual(forward, backward, f"n={n} a={a} d={d} b={b}")

    def test_offgrid_neighbours_are_never_connected_exhaustive_on_border(self):
        # TM-9: off-grid is a virtual solid ring, no wrapping. Every tile is
        # fully open (mask 15) so any failure to connect across the border
        # can only be the border rule, not a closed tile.
        n = 5
        g = Grid(n, mask=[15] * (n * n))
        for x in range(n):
            self.assertFalse(connected(g, (x, 0), N))
            self.assertFalse(connected(g, (x, n - 1), S))
        for y in range(n):
            self.assertFalse(connected(g, (0, y), W))
            self.assertFalse(connected(g, (n - 1, y), E))

    def test_mask_at_offgrid_is_zero_with_no_wrapping(self):
        g = Grid(3, mask=[15] * 9)
        # A naive modulo/wrap implementation would read the opposite edge
        # (mask 15, open) instead of treating off-grid as Rock (mask 0).
        self.assertEqual(g.mask_at((-1, 0)), 0)
        self.assertEqual(g.mask_at((3, 0)), 0)
        self.assertEqual(g.mask_at((0, -1)), 0)
        self.assertEqual(g.mask_at((0, 3)), 0)

    def test_usable_exits(self):
        g = Grid(2)
        g.set_mask((0, 0), E | S)
        g.set_mask((1, 0), W)
        g.set_mask((0, 1), N)
        # (1, 1) is left as Rock (mask 0).
        self.assertEqual(usable_exits(g, (0, 0)), E | S)
        self.assertEqual(usable_exits(g, (1, 0)), W)
        self.assertEqual(usable_exits(g, (0, 1)), N)
        self.assertEqual(usable_exits(g, (1, 1)), 0)

    def test_usable_exits_matches_connected_for_every_direction(self):
        rng = random.Random(99)
        for _ in range(200):
            n = rng.randint(2, 6)
            g = Grid(n, mask=[rng.randint(0, 15) for _ in range(n * n)])
            a = (rng.randrange(n), rng.randrange(n))
            expected = 0
            for d in DIRS:
                if connected(g, a, d):
                    expected |= d
            self.assertEqual(usable_exits(g, a), expected)


if __name__ == "__main__":
    unittest.main()
