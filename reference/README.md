# Snail Labyrinth — headless reference implementation

A pure Python 3 (standard library only) reference implementation of the
Snail Labyrinth simulation core, built directly against
`SNAIL_LABYRINTH_TECHNICAL_SPEC.md`. This is the oracle the eventual Godot
port is checked against — it is not a game, has no rendering, and does not
depend on Godot.

## Running the tests

From the `reference/` directory:

```
python3 -m unittest discover -v
```

No third-party packages are used or required. `python3 -m unittest
discover` (without `-v`) or `python3 -m unittest <module>` also work.

## Layout

```
reference/
  snail_labyrinth/     the implementation package
    tiles.py           TM-1 .. TM-10: the tile model and connectivity
    transit.py         TM-11, TM-12, MG-2, MG-3: the transit graph G_T and
                       its weighted SolveCost model
    geometry.py        GE-1 .. GE-8: Hub, Apron, spawns, Start Pads
    rng.py             MG-24: determinism/reproducibility primitives
    generator.py       MG-16, MG-17 layers 1-3: C4-symmetric corridors, the
                       free interior, and rock accretion; generate_board is
                       layers 1-3 + MG-18 only (no MG-19 -- see balance.py)
    repair.py          MG-18: dead-end repair
    flow.py            a small generic max-flow primitive (Edmonds-Karp)
    routes.py          MG-7: two vertex-disjoint routes per spawn
    balance.py         MG-19: the symmetry/misorientation repair loop, all
                       three vocabulary items. generate_balanced_board is
                       the real, full generator entry point -- MG-5 + MG-17
                       layers 1-3 + MG-18 + MG-19, with MG-24's own
                       retry-on-reject -- use this, not generate_board,
                       unless you specifically need the pre-MG-19 pipeline
    diversity.py       MG-9, MG-10: k-shortest-paths route diversity and
                       the non-Apron route-overlap cap. A measurement, not
                       (yet) a repair -- see PROGRESS.md
    collectibles.py    MG-20, MG-21, MG-22 (orbit half): the dart-throwing
                       relaxation ladder, density-driven gem/upgrade
                       counts, and C4-orbit placement. MG-22's single
                       contested-diagonal orbit and all of MG-23 are not
                       yet implemented -- see PROGRESS.md/OPEN_QUESTIONS.md
  tests/
    test_tiles.py
    test_transit.py
    test_geometry.py
    test_rng.py
    test_generator.py
    test_repair.py
    test_flow.py
    test_routes.py
    test_layer3.py
    test_balance.py
    test_diversity.py
    test_collectibles.py
  OPEN_QUESTIONS.md     ambiguities found in the spec and how they were resolved
  PROGRESS.md           what's implemented, what's next
```

Running the full suite takes roughly a minute and a half: layer 3's
accept/revert loop runs a `solve_cost` Dijkstra and an `MG-7` max-flow
check per candidate it tries, and `balance.py`'s own tests add further
`repair_balance`/`generate_balanced_board` calls on top of that, each
potentially re-running the whole pipeline once per retry attempt. See
`PROGRESS.md` for the per-size timings this was measured against.

## Conventions

- Every test cites the spec rule id(s) it verifies, in its name or docstring.
- All arithmetic is integer; there is no floating point and no wall-clock
  dependency anywhere in `snail_labyrinth/`.
- See `PROGRESS.md` for exactly which spec rules are covered so far and what
  the next increment should build.
