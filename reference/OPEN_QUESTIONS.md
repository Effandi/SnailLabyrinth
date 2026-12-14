# Open questions against the spec

Format: rule id, the ambiguity, the reading implemented, and why. Nothing
here overrides the spec; it is a record for the developer to confirm or
correct. Entries are appended, never rewritten, as later increments find
more.

## TM-3 — what does "orientation" mean for a mask whose shape has fewer
than 4 distinct rotations?

**Ambiguity.** TM-3 states the mask <-> (shape, rotation) mapping is a
bijection over all 16 masks, with per-shape distinct-rotation counts
1/4/2/4/4/1 (Rock/Dead End/Straight/Elbow/Tee/Cross) summing to 16. MG-2
separately defines `ori(c)` as `CellHash("orient", c) & 3`, i.e. a value
uniformly in `[0, 3]`, and indexes `MASK[shape(c)][o]` with it — for a
shape whose orbit has only 1 or 2 distinct masks (Rock, Cross, Straight),
not all 4 values of `o` can denote distinct masks. The spec never states
how `o` folds down for those shapes.

**Reading implemented.** `orientation_of(m)` returns the index of `m`
within `orbit(CANONICAL_MASK[shape(m)])` (length 1, 2, or 4, matching the
TM-3 table exactly, so the bijection claim holds verbatim). `mask_for(shape,
o)` takes `o` modulo that same orbit length, so `o` in `[0, 3]` folds onto
the orbit the same way repeated `cw()` would (e.g. for Straight,
`o ∈ {0, 2}` and `o ∈ {1, 3}` each land on the same mask) — consistent with
`o` being "how many quarter-turns from canonical", which is the only
reading of `ori(c)` that makes `MASK[shape(c)][o]` well-defined for every
shape without a second table.

**Where this will need revisiting.** MG-2's `TAU[c][a][b]` table (the
per-cell card-cost model) is the next place this choice is load-bearing;
when that increment lands, confirm the folding rule above reproduces
`TAU`'s `min over o` correctly for Rock/Cross/Straight cells, not just for
the 4-distinct-rotation shapes.
