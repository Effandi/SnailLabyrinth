# Progress

This file is how the next scheduled run knows where to resume. Keep it
precise: exactly what is implemented, exactly which spec rules are
covered, and exactly what the next increment is. Do not summarize vaguely
— a future run reads this cold.

## Done

### Increment 1 — tile model and connectivity

Files: `snail_labyrinth/tiles.py`, `snail_labyrinth/grid.py`.
Tests: `tests/test_tiles.py` (24 tests), `tests/test_grid.py` (13 tests).
All 37 tests pass under `python3 -m unittest discover -s tests -t .`.

Spec rules implemented:

- **TM-1** — `(x, y)` coordinates, East/South-increasing; `Grid.idx()` =
  `y*N + x`.
- **TM-2** — direction bits `N=1, E=2, S=4, W=8`; `cw()`, `ccw()` as
  bit-rotates; `opp()` for single-bit directions; `orbit()`.
- **TM-3** — mask is the only source of truth; `shape(m)` derives shape
  from `popcount` (+ collinearity check for popcount 2); the mask <->
  (shape, rotation) bijection via `CANONICAL_MASK` / `orientation_of()` /
  `mask_for()`. See `OPEN_QUESTIONS.md` for how `orientation` is defined
  for shapes with fewer than 4 distinct rotations (Rock, Cross, Straight).
- **TM-4** — Rock Blocker is mask 0 (`shape(0) == Shape.ROCK`), not a
  separate type; one code path.
- **TM-5** — rotation no-ops on Rock/Cross (`cw(0)==0`, `cw(15)==15`); CW
  and CCW are the same card on a Straight (`cw(5)==ccw(5)==10`).
- **TM-6** — full grid state struct: `mask[N*N]`, `flags[N*N]`,
  `version[N*N]` in `Grid`. `flags` bit constants (`FLAG_FINISH_LOCKED`,
  `FLAG_SPAWN_PAD`, `FLAG_HAS_GEM`, `FLAG_HAS_SLOT`, `FLAG_ROCK_PROTECTED`)
  are declared but **not yet set or read by any rule** — they belong to
  later increments (GE-2, GE-8, MG-*) that need the same array rather than
  a second one. `version` increments on every `set_mask()` call and wraps
  as u16.
- **TM-8** — connectivity is mutual (`connected()`); `usable_exits()` is
  the only connectivity primitive exposed.
- **TM-9** — border is a virtual solid ring: `Grid.mask_at()` returns 0
  (Rock) for any off-grid position, with no wrapping, tested exhaustively
  on a fully-open board's border ring.

Spec rules explicitly **not** implemented here, and why:

- **TM-7** (derive rendering yaw from mask, never accumulate) — rendering
  concern, no headless behaviour to test. Not modelled.
- **TM-9's rendering requirement** (capped border stubs) — same reason.
- **TM-10** (rotating a border tile is legal whenever the mask changes,
  even if effective connectivity does not) — this is a legality statement
  that rides on the card system's general no-op rule (CD-8, `result !=
  mask[cell]`), not a grid-level rule. No new code is needed for it; it
  will be exercised by the card-system increment's tests against a
  border-tile fixture.

Section 12.1 invariants covered by this increment's tests: the tile-algebra
property tests (`cw⁴(m)==m`, `ccw(cw(m))==m`, `opp(opp(d))==d`), the
popcount-invariant-under-rotation property, the mask<->(shape,rotation)
exhaustive bijection test, the `connected(a,d) ⟺ connected(a+δ(d), opp(d))`
property test (random boards), and the off-grid-never-connected exhaustive
border test.

## Next increment

**TM-11, TM-12 — the transit graph.** This is the one the rest of the
build order leans on hardest (MG-6, AS-2, CD-13 condition 6 are all BFS
over it), so get it right before anything else touches it.

- Add a `transit.py` module (or extend `grid.py` — decide based on how
  much shared state it needs) implementing:
  - `carries(shape, a, b)` — TM-11/TM-12: does some rotation of this
    shape have both direction `a` and direction `b` open? (`a != b`, both
    single-bit). Table: Straight carries only the collinear pair; Elbow
    carries only turning pairs; Tee and Cross carry every pair; Dead End
    and Rock carry no pair, ever, at any rotation. This is a function of
    *shape*, not of the current mask/orientation — rotation cards can
    always re-orient, so what matters is which pairs the shape's orbit
    can ever carry together.
  - The transit graph `G_T` itself: nodes are `(cell, entryDir)` pairs
    (`4*N*N` of them). Build edges per TM-12's definition:
    `edge (v, a) --b--> (u, opp(b))` for `u = v + delta(b)`,
    `mask[u] != 0`, `carries(shape(mask[v]), a, b)`.
  - `source(s)` and a Hub/sink predicate — these need GE-1's Hub cell set,
    which does not exist yet in this codebase. **Either stub the sink as
    an injected set of cells for this increment's tests** (so TM-11/TM-12
    can be tested in isolation before GE-* lands), **or pull GE-1 forward**
    into this increment. Recommendation: stub it — keep this increment to
    TM-11/TM-12 only, take a `sinks: set[GridPos]` parameter rather than
    hardcoding Hub geometry, and let the GE-* increment pass in the real
    Hub cells later. Record that choice in `OPEN_QUESTIONS.md` if it's
    taken.
  - A BFS over `G_T` from `source(s)` to any sink, returning reachability
    (and ideally distance, since MG-2/MG-3 will want it) — this is "is
    this board still solvable by rotation cards alone?"

- Tests to write (citing section 12.1's "Transit graph" and "Topology
  legality" rows where applicable):
  - `carries()` matches the §1.4 table for all 6 shapes × 12 ordered
    direction pairs (exhaustive).
  - A Dead End carries no pair; a Straight carries only the collinear
    pair; an Elbow carries only turning pairs (exhaustive, restates the
    above from the shape side rather than the table side — keep both,
    they catch different bugs).
  - A hand-built small board (e.g. a corridor with one Dead End blocking
    the only route) is reachable under plain open-cell 4-connectivity but
    **unreachable** over `G_T` — this is the concrete case TM-11 exists to
    catch, and it should be the first test written, before the general
    BFS, as a sanity check that the graph construction is actually using
    `carries()` and not plain adjacency.
  - The symmetric case: a board where plain connectivity says *no* route
    exists but is wrong, is not expected to arise (plain connectivity is a
    superset of `G_T` reachability — anything disconnected in the open-cell
    grid is certainly disconnected in `G_T` too). Don't write a test
    expecting the opposite; if one is tempted, that's a sign the graph
    construction has a bug.
  - BFS correctness on a few more hand-built fixtures: a board with two
    disjoint routes (both reachable), a board where only a Wildcard retype
    could ever open a route (unreachable, and should stay unreachable
    under any rotation-only exploration — `G_T` as defined has no
    Wildcard edges, which is correct per TM-12: "orientation is always
    fixable by cards, topology is not").

After the transit graph: board geometry and spawns (GE-1..GE-8), which is
where the Hub/spawn constants this increment stubbed around finally get
defined for real.

## Not started

Everything from map generation (MG-*) onward: movement state machine
(MV-*), cards and legality (CD-*), anti-softlock (AS-*), Freeze (FZ-*),
match rules (MR-*), multiplayer authority model (MP-* — out of scope for
a headless single-process reference beyond keeping `SimCore` pure per
HT-1), developer settings (DS-*), and the full §12.1 invariant suite
beyond what's listed as covered above.
