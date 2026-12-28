# Open questions

Ambiguities found while implementing the spec, recorded per the task rule:
"if the spec is silent or ambiguous on something you need, do not invent a
rule silently — implement the most defensible reading and record it here."

---

## OQ-1 — `TM-12`'s `source(s)` formula, fed literally into the `edge` rule,
## would make any snail resting on a Dead End unable to reach the Hub in
## `G_T`, even in the ordinary, unattacked case

**The literal text (`TM-12`):**

```
carries(c, a, b) = ∃ m ∈ orbit(mask[c]) : (m & a) && (m & b)        // a ≠ b, both single-bit
edge (v,a) --b--> (u, opp(b))   for u = v + delta(b), mask[u] ≠ 0, carries(v, a, b)
source(s) = { (s.cell, d) : ∃ m ∈ orbit(mask[s.cell]) with (m & d) }   // the snail is already on its cell
```

`source(s)` produces bare `(cell, d)` pairs shaped exactly like the `(v, a)`
nodes the one stated `edge` rule consumes. Read completely literally — feed
`source(s)`'s output straight into that same `edge` rule as `(v=s.cell,
a=d)` — the very first hop out of the source cell would require
`carries(mask[s.cell], d, b)` for some second direction `b`: i.e. *some
single rotation of the source tile must have both `d` and `b` open at once*.

For a Dead End (`popcount(mask) == 1`), no rotation ever has two bits set,
so `carries` is `False` for every `(a, b)` pair regardless of the tile's
current facing (this is exactly `TM-11`'s "a Dead End carries no pair" —
verified exhaustively in `tests/test_transit.py::CarriesTableTests`). Taken
literally, this would mean: the instant any live snail comes to rest on a
Dead End — including the ordinary case where it just walked in through that
Dead End's one opening from a neighbour that was, by `TM-8`'s mutual
openness rule, open toward it a moment ago — `G_T` reachability from that
snail's current cell is permanently `False`, with no rotation able to fix
it (rotating a Dead End only changes *which* single direction is open;
`CD-7` says rotation cards are shape-preserving, so it is still a Dead End
afterwards).

That contradicts the document's own theorem. `AS-3` step 2 states, as an
unconditional property that must hold at *every* instant for *every* live
snail (`P1a`, `AS-1`): "By I there is a path `P = (c0 = snail cell, c1, …,
ck ∈ HUB)` in the transit graph" — with `c0` explicitly the snail's own
current cell. If resting on a Dead End made `G_T` reachability from that
cell impossible by construction, `P1a` would fail every time *any* snail
merely walks into *any* Dead End during ordinary, non-adversarial play —
not just under the one-card-kill attack `CD-5`/`AS-2` rule II is written to
fix. The spec clearly does not intend that: `MV-10` treats entering a Dead
End as a normal, recoverable event (stop, then reverse or re-route), not as
an instant liveness violation.

**Resolution implemented (`transit.py`):** `source(s)` is treated as a
one-hop *departure* rule, distinct from the `carries`-gated `edge` rule used
for interior nodes. `TransitGraph.first_departures(cell)` enumerates every
direction `d` achievable by some rotation of the origin tile (exactly
`source(s)`'s direction set) and hops **directly** to the neighbour in that
direction — `(cell + delta(d), opp(d))` — with no requirement that a second
direction `b` be simultaneously open at the origin. From that neighbour
onward, the standard `carries`-gated `edges_from` (the literal `edge` rule)
applies unchanged.

This reading is supported by the source formula's own comment — "the snail
is already on its cell" — which is precisely the fact that makes a paired
entry/exit requirement inapplicable: the snail is not passing *through* its
own cell, it is *departing from* it, so there is no "entry side" for the
current tile to reconcile with an "exit side" in one fixed rotation. It also
reproduces `TM-11`'s table exactly as stated: a Dead End can be an *origin*
(this resolution allows it) but is never an *interior* path cell (unchanged
— `edges_from` on a real interior node with a real entry direction still
requires `carries`, which a Dead End never satisfies). See
`tests/test_transit.py::test_TM12_a_dead_end_can_be_an_origin_but_never_an_interior_cell`
for both halves of this distinction as an executable test.

**What would falsify this reading:** if a future section of the spec (not
yet implemented — e.g. the movement state machine's interaction with
`CD-13` condition 6, or the `FREEZE_UNDER_SIEGE` integration test) turns out
to *require* the literal every-node-through-`edges_from` reading, this
resolution should be revisited before that module ships, and this entry
updated.

---

## OQ-2 — `TM-10`'s statement is a legality principle, not a connectivity fact

`TM-10` ("Rotating a border tile is legal whenever the mask changes, even if
effective connectivity does not") is stated in section 1.3 (connectivity)
but its actual normative content — "legal whenever" — belongs to the card
mutation-legality rules (`CD-8`'s no-op rule, evaluated on `mask` equality,
not on `usable_exits` equality) which are not implemented yet. This
increment implements and tests only the observable fact `TM-10` depends on
(a border tile can change mask while its outward opening remains
permanently uncrossable, `TM-9`) and leaves the actual legality predicate
(`CD-8`) to the card-system increment, where it will be implemented as
`before_mask != after_mask`, not as a connectivity comparison. Not a
resolved ambiguity so much as a forward pointer, recorded so the next
increment doesn't have to rediscover the connection between the two rules.

---

## OQ-3 — `MG-2`'s `TAU[c][a][b]` formula uses `ori(c)` and `MASK[shape(c)][o]`,
## neither of which this increment gives a concrete representation

**The literal formula:**

```
TAU[c][a][b] = min over o of ACT[(o - ori(c)) mod 4] where MASK[shape(c)][o] ⊇ {a,b}
```

`ori(c)` ("the current orientation index of cell `c`, 0..3, relative to some
canonical reference mask for its shape") and `MASK[shape][o]` ("the mask you
get by rotating that canonical reference `o` quarter-turns") are never
defined concretely elsewhere in the document — there is no stated convention
for which mask is "canonical" per shape, nor for how `ori` is computed for a
shape whose rotation period is less than 4 (Straight repeats every 2 steps;
Rock and Cross are fixed points).

**Resolution implemented (`transit.tau_milli`): re-derive the formula over
quarter-turn deltas from the cell's own current mask, with no canonical
reference and no `ori()` at all.** For any `o`, by definition `MASK[shape(c)]
[o] == cw^o(canonical)`, and `ori(c)` is defined by `cw^ori(c)(canonical) ==
mask[c]`. Substituting one into the other: `MASK[shape(c)][o]` evaluated at
`Delta = (o - ori(c)) mod 4` equals `cw^Delta(mask[c])`, **for every `o`** —
the canonical reference and `ori(c)` cancel out algebraically regardless of
what convention you'd have picked for either. So the whole formula collapses
to: let `Delta` itself range over `0..3` and test `cw^Delta(mask[c])` for the
pair `{a,b}` directly, taking the minimum `ACT[Delta]` over the `Delta`s that
qualify. `tau_milli(mask, a, b)` implements exactly that, and returns `None`
(infinite cost) exactly when no `Delta` qualifies, i.e. exactly when
`carries(mask, a, b)` is false — this is checked directly in
`tests/test_transit.py::WeightedCostModelTests::test_MG2_tau_milli_is_none_exactly_when_carries_is_false`.

This is a re-expression, not an interpretive choice: the two formulas are
provably identical for every possible canonical-mask/`ori` convention, so
there is nothing left to get wrong by picking one.

---

## OQ-4 — `MG-2`'s Dijkstra edge weight and its own reported scalar `C` use
## two different weightings of `R` and `L`

**The tension.** `MG-2` states:

```
edgeCost = TAU[v][a][b] + STEP_MILLI
SolveCost(s) = shortest-path distance in G_T from source(s) to any HUB cell
             = the pair (R = card-actions, L = tiles), scalar C = 2·R + L  cost units (CU)
```

Summing `edgeCost` along a path gives `ΣTAU + L·STEP_MILLI`, i.e. a 1:1
weighting of `R` (in milli-card-actions) against `L` (in milli-tiles, since
`STEP_MILLI` is added once per edge). But the reported scalar is `2·R + L` —
a 2:1 weighting. A Dijkstra run with `edgeCost` as literally stated therefore
does not necessarily find the path that *minimises* `2·R + L`; it finds the
path that minimises `R + L`. These can disagree (a path with one extra tile
but one fewer required rotation could score better under `R+L` while scoring
worse, or the same, under `2R+L`, depending on exact values).

**Resolution implemented:** treat the two formulas as serving two different
purposes, both taken literally rather than reconciled into one weighting.
`TransitGraph.solve_cost` runs Dijkstra with the stated `edgeCost` (`R+L`
weighting) to find *a* shortest path — this is the `SolveCost` "shortest-path
distance" the spec names — and then reports that path's own `(R, L)` pair
and `C = 2·R + L`, computed from that specific path, as the stated formula
defines. It does not search for the path that separately minimises `2R+L`.

**Why this reading over re-deriving a 2:1-weighted Dijkstra:** the spec gives
`edgeCost` as a single, explicit, named formula for the graph traversal, and
separately gives `C` as a labelled *reporting* statistic ("scalar C = 2R+L
cost units"), not as a second edge-weight formula to re-run Dijkstra with.
Nothing in `§3` asks for two different shortest-path searches per spawn. If
a future increment (`MG-8`'s concrete per-size bounds, `MG-11`'s ratio, or
the accretion/repair loop in `MG-17`/`MG-19`, all of which consume `C`)
reveals that this disagreement actually changes which map configurations
pass or fail those guarantees, revisit this entry before that increment
ships — it is the one place the two SolveCost formulas could, in principle,
pick different "optimal" routes.

---

## OQ-5 — `MG-17` layer 1's "radius-2 wedge" has no concrete definition

**The literal text:** "The 4 corridor regions (Start Pad + a radius-2
wedge) and the Apron ring are generated once in a quarter-turn fundamental
domain and replicated by the C4 orbit (`GE-6`)." Neither "radius-2" nor
"wedge" is defined elsewhere — there is no stated distance metric, and no
stated shape for the region beyond "wedge" (as opposed to, say, a full
disc or a rectangle).

**Resolution implemented (`generator.canonical_corridor_wedge`):**
"radius-2" read as **Chebyshev distance <= 2** from the spawn cell. This
matches the document's own house convention for grid distance elsewhere —
`CD-9`: "Rock range: Chebyshev 3" — rather than Manhattan or Euclidean
distance, neither of which this document uses anywhere else. "Wedge" is
read as "every in-bounds cell within that radius, minus whatever the Hub/
Apron/Spawn-pad geometry already claims" — i.e. the full square
neighbourhood clipped by what's already reserved, not a quarter-disc or
other explicitly wedge-shaped subset, since nothing in the text gives a
boundary for a narrower reading and the clipping against reserved cells
already prevents overlap with the Hub/Apron/other spawns at every preset
size (checked directly: `CorridorWedgeTests` in `tests/test_generator.py`).

**What would falsify this reading:** a later increment (the rock-accretion
loop, `MG-17` layer 3, or the repair loop, `MG-19`) finding that the
radius-2 region is either too large (crowding out layer 2's "free"
interior near the spawn) or too small (failing to anchor enough of the
route cost near each spawn to make `MG-11`/`MG-14` achievable, which is
the whole stated point of layer 1) would be a sign to revisit the radius
or the "full square, clipped" shape, not necessarily the Chebyshev metric
itself.

---

## OQ-6 — layers 1-2 alone do not reliably satisfy `MG-6`, `MG-8`, `MG-11`,
## or `MG-14`; this corrects the previous increment's `PROGRESS.md`

The consolidated PR's `PROGRESS.md` (increment 3) described the next
increment's deliverable as "a map with no rocks and no collectibles [that]
is already fully testable against `MG-6`/`MG-8`/`MG-11`/`MG-14`". Having
now built layers 1-2 and measured it empirically (fixed, deterministic
seed sweeps; see `tests/test_generator.py`'s
`MG6PreRepairCharacterizationTests` and the numbers below), that phrasing
is true only in the narrow sense that the *code path* to check these
guarantees now exists and runs without error — it is not true that the
guarantees themselves are expected to *hold* yet:

- **`MG-6`** (every spawn's `SolveCost` finite): ~97.75% of spawns across
  40 seeds x all 5 preset sizes (18/800 unsolved in the measurement that
  produced this note). A concrete, reproducible failure — `N=8`, seed 31,
  spawn `S0` — is pinned down as
  `test_a_concrete_pre_repair_failure_exists`. This is exactly the failure
  mode `MG-18` ("dead-end repair is mandatory ... a 10% dead-end field
  alone seals spawns") describes, and it occurs with **zero rocks
  anywhere on the board** — layer 2's ~10% Dead-End weight is sufficient
  on its own, without any rock accretion at all.
- **`MG-8`** (`C_min <= C(s) <= C_max`): ~77% pass rate (903/1176
  reachable spawns, same sweep). Expected: layer 3's accretion loop
  deliberately grows rocks *until* `mean C >= C_target` (`MG-17`), so a
  rock-free board has no mechanism pushing cost up toward the target band
  at all; passing this often is incidental to layer 2's Dead-End/Elbow mix
  already adding some rotation cost, not a guarantee.
- **`MG-11`** (`max C / min C <= 1.15`): ~30% pass rate (88/291 boards
  where all 4 spawns were reachable). Expected and explicitly foretold by
  the spec's own framing: `GE-6` says layer 1's symmetry is what makes
  `MG-11` "achievable rather than aspirational" — not automatically true —
  and `MG-19`'s repair loop exists specifically to close the residual gap
  layer 2's independently-hashed free interior reopens. Asserting `MG-11`
  here would be asserting something the design does not yet claim.
- **`MG-14`** (`|R(s) - mean R| <= 2`): not separately measured, but tied
  to the same mechanism as `MG-11` and expected to be similarly unreliable
  pre-repair.

**No code change requested** — this is a documentation correction, not a
bug. Recorded so the next scheduled run does not write assertion tests for
`MG-6`/`MG-8`/`MG-11`/`MG-14` passing against a layers-1-2-only board, and
instead treats them as the acceptance criteria for the *next* increment
(`MG-18` dead-end repair, then `MG-19`'s repair loop, then layer 3's
accretion actually reaching `C_target`) — see `reference/PROGRESS.md`.

---

## OQ-7 — `MG-18`'s "deterministic hash order" could mean a stateless
## per-cell hash or a draw from `MG-24`'s sequential "repair" stream

**The tension.** `MG-18`'s own text says: "convert the frontier dead-end
nearest the Hub component (**deterministic hash order**)." Separately,
`MG-24` lists `repair` as one of the **sequential** stream labels
("Streams: `types, orient, walls, gems, upgrades, repair`... Stateless
hashing for anything indexed by cell... streams only for genuinely
sequential processes (darts, accretion order, **repair**)"). Those two
read as contradictory guidance for the *same* rule: `MG-18`'s own
parenthetical names a *hash*, but `MG-24`'s classification puts "repair"
specifically in the *stream* (sequential, stateful) bucket, not the
stateless-hash bucket.

**Resolution implemented (`repair.repair_dead_ends`):** every frontier
Dead End candidate at a given repair step is tied for "nearest" (each is
found by `find_frontier_dead_ends`, which only looks one step out from the
current component — see that function's docstring), so the tie-break is
the *entire* selection rule at that step, and `cell_hash(root_key, "repair",
x, y)` is used as a plain, stateless sort key over the current candidate
set. This is "deterministic hash order" taken completely literally.

**Why this reading over `rng.make_stream(root_key, "repair").next_below(...)`:**
a stateless hash keeps the result of repairing a board independent of
*which* candidates happened to exist at a prior step (since the hash of a
given cell never changes), whereas a sequential stream's output at step
`k` depends on exactly how many draws happened at steps `0..k-1` — i.e. on
how many frontier candidates existed each time, not just on cell identity.
Nothing in `MG-18` suggests the choice of *which* cell to repair next
should depend on the history of a repair run in that way; `MG-24`'s own
listed purpose for streams ("genuinely sequential processes") reads more
naturally as describing *accretion* and *darts*, where draws legitimately
consume state across iterations for reasons the spec states explicitly
(e.g. `MG-20`'s relaxation ladder), not as a blanket rule that the string
"repair" in that list must mean *this* rule reaches for a stream. The
`cell_hash` label argument is `"repair"` either way, so nothing about
`MG-24`'s stream-vs-hash *label namespace* is violated by this choice.

**What would falsify this reading:** if `MG-19`'s repair loop (not yet
implemented — a different, later rule, also using the word "repair") turns
out to need the sequential stream specifically (e.g. because its own text,
unlike `MG-18`'s, does not say "hash order"), that would be independent
evidence that `MG-24`'s `repair` stream label was reserved for `MG-19`,
not `MG-18` — revisit this entry if so, but it would not retroactively
change what `MG-18` itself asks for.

---

## OQ-8 — a frontier Dead End that four different directions press on at
## once cannot be fit into a Tee (3 openings); `MG-18` doesn't say what to
## do then

**The tension.** `MG-18` says to convert a frontier Dead End "to a TEE" —
unconditionally, with no fallback. A Tee has exactly 3 openings (`TM-3`).
`find_frontier_dead_ends` can, in principle, accumulate up to 4 required
directions for one cell: its own pre-existing single opening, plus up to
3 more from distinct component neighbours each independently pressing an
opening toward it from a different side. Four required directions cannot
fit in a 3-opening shape.

**Resolution implemented (`repair.choose_repair_mask`):** when exactly 4
directions are required, the lowest-priority one in fixed `N, E, S, W`
order is dropped, and the result is the Tee covering the other 3. The
connection(s) that direction would have made are simply not realised on
this repair step.

**Why this is safe, not a correctness gap:** dropping a connection never
*un-solves* anything — the cell was a Dead End a moment ago, carrying
nothing as an interior path cell either way (`TM-11`); every connection
the chosen Tee makes is strictly new. The dropped side, if it still
matters, remains a legitimate frontier opportunity (that neighbour is
still pressing an opening toward this now-Tee cell) — except this cell is
no longer a Dead End, so `find_frontier_dead_ends` will never re-offer it.
In practice this case has not been observed to matter: it requires three
*distinct* component cells to each already independently happen to face
the same single Dead End from three different sides, which is rare on the
boards this increment's sweep covers (`tests/test_repair.py`'s
`ChooseRepairMaskTests` covers the 4-required case directly as a unit
test, since the full-generator sweep may never happen to exercise it).

**What would falsify this reading:** if a future increment's measurement
shows this truncation measurably hurts `MG-6`/`MG-11`, the fix would be to
escalate to a Cross instead of a Tee in exactly the 4-required case —
`MG-18`'s text would then be read as "Tee, except when nothing less than
a Cross will do," which is a defensible fallback but not what the text
says outright, so it is not implemented pre-emptively.

---

## OQ-9 — `MG-17` layer 3's "ordered by hash" / "hash-chosen direction" vs
## `MG-24`'s explicit "accretion order" sequential-stream listing

**The tension, sharper than OQ-7's.** `MG-17` layer 3's own pseudocode
says, in one short passage: `candidates = cells outside protected regions,
ordered by hash`, then `grow a straight segment of length 2..4 from c in a
hash-chosen direction`. Both explicitly say "hash." But `MG-24` lists
`accretion order` by name as one of the processes streams are "reserved"
for: "Labelled stream splitting... Streams: `types, orient, walls, gems,
upgrades, repair`... streams only for genuinely sequential processes
(**darts, accretion order, repair**)." Unlike OQ-7's "repair" (which could
plausibly mean `MG-18` *or* the not-yet-implemented `MG-19`), "accretion
order" has only one possible referent — `MG-17` layer 3's own candidate
loop — so this is direct, unambiguous evidence that `MG-24` wants *this*
rule's candidate iteration to consume a sequential stream, not a stateless
per-cell hash. This is a stronger case for the stream reading than OQ-7's
was.

**Resolution implemented (`generator.generate_layer3`): stateless
`CellHash`, three independent labels (`"walls"` for candidate order,
`"walls_dir"` for growth direction, `"walls_len"` for segment length),
consistent with OQ-7's precedent rather than `MG-24`'s stream listing.**
Three reasons, weighed against the sharper tension above:

1. **The local rule's own text is unambiguous and says "hash" twice in
   the same short passage**, for both the two sub-decisions it explicitly
   names (order, direction). A rule that meant "stream" for its own
   mechanism would not plausibly phrase itself this way twice in a row.
2. **A sequential stream for candidate *order* would make the result
   order-of-discovery-dependent in a way deterministic hashing avoids**:
   `MG-24`'s own stated purpose for stateless hashing — "the interior is
   independent of iteration order" — is a correctness property worth
   keeping for *which cells layer 3 even considers*, the same way it
   matters for layer 2's types/orientations. A stream numbered off some
   externally-fixed candidate list would still be deterministic, but only
   as "deterministic given this exact enumeration order", a strictly
   weaker and more fragile property than CellHash's "deterministic given
   only `(label, x, y)`."
3. **`MG-24`'s own stream-label list is evidently not a perfectly precise
   taxonomy** — `OQ-7` already found "repair" ambiguous between two
   different rules that both use the word. Given the list has already
   been shown to be loosely drafted in one entry, a second entry
   ("accretion order") being loose in a different way (naming the right
   *rule* but the wrong *mechanism*, when that rule's own text says
   "hash" twice) is the more parsimonious reading than treating `MG-24`'s
   list as the more authoritative source and overriding `MG-17`'s own
   explicit words.

**What would falsify this reading:** if a future playtest-driven change to
layer 3 needs candidate selection to depend on accretion history (e.g. "do
not re-consider a cell adjacent to one already rejected this run" — a
genuinely sequential, state-carrying rule), that would be real evidence
`MG-24` meant a stream here after all, and this entry should be revisited
before making that change. Nothing in `MG-17`'s present text asks for that,
so it is not implemented pre-emptively.

---

## OQ-10 — `GE-3`'s "Apron... rockable" vs `MG-17`'s "protected from
## rocks at generation **and at runtime**: HUB union APRON union..."

**The tension.** `GE-3` (section 2.1) states plainly: "Apron cells are
ordinary, contestable, rotatable, and **rockable** — that chokepoint is
the most interesting blocking play in the game and blanket-immunising it
deletes it. The unwinnable state is prevented instead by `CD-13`: a Rock
placement that would leave the Hub with zero non-Rock apron cells is
illegal." `MG-17` (section 3.3), introducing layer 3's accretion loop,
says: "Protected from rocks at generation **and at runtime**: `HUB union
APRON union StartPads union StartPad-inward-neighbours`." Read literally,
these directly contradict each other on whether a *player's* Rock card
(`CD-13`, not yet implemented) may ever land on an Apron cell at runtime.

**Resolution implemented, scoped to what this increment actually
builds.** This increment (`generate_layer3`, the *generator's own*
rock-placement pass) only needs to resolve the **generation-time** half of
this tension, where both rules agree: Apron is protected from rocks the
*generator* places (`GE-3` is silent on generation-time placement; `MG-17`
states it outright). `generator.protected_from_rocks` therefore includes
Apron, matching `MG-17`'s literal list. `routes.exempt_cells` (`MG-7`,
used for this increment's vertex-disjointness check) deliberately
**excludes** Apron, matching `GE-3`'s "rockable" — because `MG-7`'s own
stated purpose is defending routes against a *future player's* Rock
placement, and a cell `GE-3` says *will* remain legally rockable needs
exactly that defence, unlike Hub/Spawn/StartPad-inward which `GE-2`/`GE-8`
place genuinely beyond any card's reach.

**What is deliberately left unresolved:** whether `MG-17`'s "and at
runtime" clause is simply wrong (a drafting error that should read
"at generation" only, matching `GE-3`), or whether it is `GE-3` that is
incomplete (e.g. only describing Apron cells *not already* part of an
accreted rock segment, with `MG-17`'s runtime protection meant to apply
only to generator-placed Apron rocks specifically — though layer 3 as
built here never actually places one, since Apron is excluded from its
candidates, making that reading currently vacuous anyway). This is
squarely `CD-13`'s problem: the actual Rock-card legality predicate
decides, at runtime, whether a target cell carrying `SPAWN_PAD` or
similar is targetable, and `CD-13` is not implemented yet. Flagging here
rather than guessing now, so the `CD-13` increment resolves it with the
real targeting-legality code in front of it instead of in the abstract.

---

## OQ-11 — `MG-19`'s pseudocode presupposes every spawn already has a
## route; its own stated job includes the case where one doesn't

**The literal pseudocode (section 3.3):**

```
for iter in 1..256:
    C, P = solveAll()
    if MG-11 and MG-14 hold: return OK
    hi = argmax C ; lo = argmin C
    candidates = sorted(P[hi] \ P[lo])
    apply the single edit minimising (max C / min C), from:
        1. re-orient a cell          (cheapest, try first)
        2. retype ELBOW <-> TEE      (never create a DEADEND)
        3. revert one accreted rock segment
    if no edit improves the ratio: break
return REJECT -> retry with AttemptKey(i+1)
```

`argmax C`/`P[hi]` presuppose a finite `C` and a real path for every
spawn, but `TransitGraph.solve_cost_with_path` returns `None` for a spawn
with no `G_T` route at all -- exactly the residual failure mode increment
6's `PROGRESS.md` named as `MG-19`'s own job ("closes residual block-free
disconnection from misoriented tiles"), and the one its own pinned
regression test (`test_the_previously_pinned_concrete_failure_needs_more_than_mg18`,
`tests/test_repair.py`) exists to eventually close. The pseudocode has no
branch for "a spawn is unreachable."

**A second, related fact the pseudocode doesn't mention but this
implementation depends on:** `TM-12`'s `carries()` depends only on a
cell's *shape*, never its current rotation (`orbit(mask)`) -- so
vocabulary item 1, "re-orient a cell", can **never** change which cells
any spawn's `G_T` route can reach. It can only change the *card-action
cost* of using a cell from its current facing (`tau_milli`, `MG-2`). This
means item 1 is pure fairness machinery (`MG-11`/`MG-14`) and item 2
("retype `ELBOW` <-> `TEE`") is the *only* vocabulary item that can ever
restore a genuinely unreachable spawn.

**Resolution implemented (`balance.py`):** split the loop into two
phases that share one edit budget and one protected-cell set:

1. **Reachability phase**, while some spawn's `solve_cost_with_path` is
   `None`: target the lowest-hash unreachable spawn; candidates are
   `ELBOW` cells on the boundary of that spawn's `G_T`-reachable cell set
   (`_frontier_elbow_candidates` -- a generalisation of
   `repair.find_frontier_dead_ends`'s own boundary-pressure pattern, from
   frontier *Dead Ends* specifically to frontier *Elbows* generally);
   retype the first one whose `ELBOW -> TEE` upgrade strictly grows that
   spawn's reachable set. Vocabulary item 1 is skipped entirely here,
   since it is provably a no-op for reachability (previous paragraph).
2. **Fairness phase**, once every spawn has a route: the pseudocode
   exactly as written, with `_score`/`_score_better`'s
   `(unreachable_count, ratio)` lexicographic comparison used only as the
   acceptance test for a tentative edit (never compared across the two
   phases, since phase 1 never runs once the switch to phase 2 happens).

**What would falsify this reading:** if a future test shows a board whose
only path to full solvability needs re-orientation to matter for
reachability itself (which `TM-12`'s own stated rotation-invariance says
cannot happen for `G_T`), or if `MG-20`'s collectible placement or a later
rule turns out to depend on the *literal* single unified loop rather than
two sequential phases with the same net effect.

**Also recorded here, not a resolved ambiguity so much as a scope limit:**
vocabulary item 3, "revert one accreted rock segment", is **not
implemented**. `generator.generate_layer3` already discards each rejected
segment's identity once it moves to the next candidate (it only remembers
*masks to restore on revert*, not *which accepted segments exist* after
the loop finishes) -- there is currently no record for a later pass to
revert *one specific* accepted segment by. Implementing this would need
`generate_layer3` itself to return (or `generate_board` to thread through)
the list of accepted segments, which this increment did not add since
`repair_balance` is not wired into `generate_board` yet (same reason).
`repair_balance` is a complete, independently tested module on its own
terms otherwise -- this is a known gap for whichever increment does the
wiring, not a silently-missing rule.

**Retype direction.** `MG-19`'s "retype `ELBOW` <-> `TEE`" is read here as
upgrade-only (`ELBOW -> TEE`), never the reverse. A `TEE`'s orbit is a
strict superset of an `ELBOW`'s orbit for every direction pair (`TM-11`'s
table: `TEE` always carries, `ELBOW` only turns) -- retyping `TEE -> ELBOW`
can only ever *remove* a carried pair, which would only ever help by
deliberately slowing the *fast* spawn down (narrowing a ratio from the
other side) rather than speeding the slow one up. Nothing else in this
codebase's repair/accretion machinery ever makes a board *worse* for any
spawn to fix fairness (`MG-18`, layer 3: "only ever helps or does
nothing") and `MG-19` gives no separate criterion for choosing when a
downgrade would be the intended fix rather than an accident, so downgrade
is not implemented. Revisit if a real board is found where no upgrade-only
sequence of edits can satisfy `MG-11`/`MG-14` within the edit budget but a
downgrade could.

---

## OQ-12 — `MG-19` vocabulary item 3 ("revert one accreted rock segment")
## cannot be driven by the pseudocode's own candidate-generation line, and
## `generate_balanced_board`'s retry-on-reject needs an attempt-0 convention
## the spec does not spell out

This increment implements the two pieces OQ-11 left open: vocabulary item
3 itself, and wiring `repair_balance` into the real generator pipeline
with `MG-19`'s own stated retry ("return REJECT -> retry with
`AttemptKey(i+1)`"). Both needed a judgment call.

### Item 3 cannot come from `candidates = sorted(P[hi] \ P[lo])`

The literal pseudocode generates **one** candidate list, shared by all
three vocabulary items: cells on the slow spawn's current shortest path
but not the fast spawn's. Items 1 (re-orient) and 2 (retype) genuinely
operate on such a cell. Item 3 cannot: a Rock cell has `mask == 0`, so
`TransitGraph` never routes through it (`carries(0, a, b)` is `False` for
every `a, b` -- `TM-11`'s own table, "Rock: never"), which means **a Rock
cell can never appear in any spawn's shortest path**. If item 3 were
filtered through the same `P[hi] \ P[lo]` candidate set items 1-2 use, it
would never fire for any board, ever -- the exact "undrawable card"
failure mode `CD-18`'s own reasoning elsewhere in the spec warns about by
analogy (a rule that is fully implemented, wired in, and never reachable).

This was caught empirically, not by inspection: the first hand-built test
for item 3 (a Rock blocking the slow spawn's only direct route, with a
longer detour already open) converged with `edits_applied == 0` --
`_repair_fairness_step` never even tried the segment, because its
candidate cell was never a member of `hi_path - lo_path` to begin with.

**Resolution implemented (`balance.py`, `_repair_fairness_step`):** item 3
is tried as a *second, separate pass* after the path-driven items 1-2 both
fail for every path candidate -- every segment in the caller-supplied
`rock_segments` is tried directly (not filtered by path membership),
in a deterministic hash order keyed by each segment's first cell. This is
the most defensible reading available: it is the only way item 3 can ever
execute at all, it reuses the exact same `improves()`/`_score_better`
acceptance test as items 1-2 (so the net effect on `MG-11`/`MG-14` is
judged identically regardless of which vocabulary item produced it), and
it needs no new concept beyond "try reverting what you've recorded, keep
it if it helps."

**What would falsify this reading:** if a future test shows a board where
trying *every* recorded segment unconditionally (rather than some
narrower, path-proximity-based subset) causes a performance problem at
real board sizes, or where it accepts a revert that a human reviewer
would consider the wrong fix for the specific gap at hand. Measured
against the real pipeline (`generate_balanced_board`, 5 sizes x 10 seeds,
see `reference/PROGRESS.md`), this did not happen: `MG-6`, `MG-11` and
`MG-14` all reached 100% and no case needed `max_attempts`'s own fallback.

**No separate `MG-7` re-check is needed for a revert**, for the same
reason `_try_retype_elbow_to_tee` needs none: reverting a segment is the
literal inverse of `generate_layer3`'s own accretion, which only ever
rocked that segment after confirming `MG-6` and `MG-7` both still held
for every spawn -- undoing it can only ever restore carried pairs, never
remove any, so it is monotonically connectivity-improving in the same
sense `MG-18` and layer 3 already are ("only ever helps or does
nothing").

**`edits_applied` counts loop iterations, not raw cells touched.** Items
1-2 always edit exactly one cell, so this distinction never mattered
before. A segment revert can touch 2-4 cells in a single counted
iteration. Re-reading `MG-19`'s "capped at 3% of cells" as "capped at 3%
of *edit iterations*" is a deliberate choice, not an oversight: the
alternative (counting every cell a revert touches against the budget)
would need `_repair_fairness_step`'s return type to change from "the
edited cell" to "cells touched", which an existing test
(`test_oscillation_guard_excludes_cells_used_by_three_or_more_spawns`)
already asserts is a `GridPos` it compares directly against a candidate
cell -- changing that contract to fix an edge case this item newly
introduces was judged the worse trade. Revisit if a real board is found
where this reading lets the 3%-of-cells intent be meaningfully exceeded
in raw cell count.

### `generate_balanced_board`'s attempt-key convention and retry bound

`MG-24` defines `AttemptKey(i) = splitmix64(RootKey ^ 0xD1B54A32D192ED03*(i+1))`
and `MG-19` says only "retry with `AttemptKey(i+1)`" on rejection -- it
never states whether the *first* attempt uses the raw `RootKey` or
`AttemptKey(0)` already. Both are internally consistent readings (the
retry instruction only constrains what happens *after* a rejection).

**Resolution implemented:** every attempt, `0 <= i < max_attempts`,
including the first, runs under `attempt_key(root_key, i)` -- never the
raw `root_key` directly. This was chosen over the alternative (raw
`root_key` for attempt 0, `AttemptKey(0)` only from the first retry
onward) for one reason: it needs no special case. A single `for
attempt_index in range(max_attempts): key = attempt_key(root_key,
attempt_index)` loop is the entire retry mechanism, with no branch
distinguishing "the first try" from "a retry" -- which is also truer to
`MG-24`'s own framing of `AttemptKey` as *the* per-attempt seed, not as a
fallback that only exists once something has already gone wrong. This
does **not** change `generator.generate_board`'s existing behaviour or
any existing test of it: `generate_board(n, root_key)` is untouched and
still takes `root_key` directly, because `generate_balanced_board` is a
new function alongside it, not a replacement in place (see
`reference/PROGRESS.md`).

**`max_attempts` (default 8) exists because the spec states no retry
bound at all.** An unbounded retry loop is a real risk this codebase has
already named once (`MG-20`'s "never an unbounded loop ... never fails a
match start", about collectible placement) and the same defensive posture
applies here by analogy, even though `MG-20` itself is about a different
rule: a function that could in principle loop forever on an unlucky
`RootKey` is worse than one that eventually gives up and honestly reports
`converged=False`. 8 was chosen, not derived: the measured sweep in
`reference/PROGRESS.md` (5 sizes x 10 seeds, 50 boards total) needed at
most 7 attempts for any board and converged 50/50 within that budget, so
8 is headroom over an empirical maximum, not a value with its own
justification from the spec text. Revisit if a real board is ever found
that needs more.

---

## OQ-13 — `MG-9`'s "edge-disjoint over >= 50% of their length" is
## inherently a pairwise relation, and the spec does not say over which
## pair it must hold, nor whether `MG-10`'s Hub cells are meant to be
## excluded from its own count

**The literal text:**

```
MG-9:  >= 2 routes within 1.25 x C(s) that are edge-disjoint over
       >= 50% of their length (k-shortest-paths, k=4).
MG-10: No non-Apron cell lies on the optimal route of more than 2
       of the 4 spawns.
```

**`MG-9`'s gap.** "Edge-disjoint over >= 50% of their length" describes a
relationship *between two routes*, not a property either route has on its
own, and not a property of a whole candidate set taken together. The
clause names neither which two routes nor how many pairs must satisfy it.
`k-shortest-paths, k=4` reads as "search a small pool of 4 near-optimal
candidates for a satisfying pair", not "every pair among the 4 must
qualify" -- a stricter reading would make the guarantee fail on boards
with, say, one genuinely novel detour and three trivial near-duplicates of
it, which is exactly the kind of board the guarantee exists to flag as
*not yet* diverse enough, so demanding all-pairs would make the check
reject boards for the wrong reason (lack of universal diversity among
near-duplicates) instead of the right one (lack of any real alternative at
all).

**Resolution implemented (`diversity.py`, `mg9_holds`):** take the
`k_shortest_paths_to_hub` pool, restrict to those within `1.25 x C(s)`,
and accept if **any single pair** is edge-disjoint over `>= 50%` of
**each** route's own length (`_edge_disjoint_over_half_its_length` is
checked both directions, since the two routes can differ in length). "Of
their length" is read as edge *count*, matching `MG-2`'s own `L` (tile
count, i.e. edges traversed) rather than cost-weighted length -- the
phrase sits right after `C(s)`'s own cost-based budget clause, but a
second, cost-weighted notion of "length" for the disjointness fraction
itself would need its own threshold and the spec gives none; plain edge
count is the simpler reading and is what `MG-10`'s sibling clause ("lies
on... more than 2... spawns", a plain count) already treats "how much of a
route" as meaning elsewhere in the same guarantee table.

**What would falsify this reading:** a future increment that needs `MG-9`
wired into the repair loop (the way `MG-11`/`MG-14` were in increment 8)
and finds the "any one satisfying pair" acceptance criterion produces
boards a human playtester would call monotonous despite passing. The
measurement in `reference/PROGRESS.md` only observes the current
generator's (`MG-16`..`MG-19`) pass rate under this reading; it does not
validate the reading itself against actual play.

**`MG-10`'s Hub-exclusion gap, resolved the same way `GE-1`/`GE-2` already
settle it:** "no **non-Apron** cell" is explicit that Apron is exempted,
but every spawn's optimal route ends *at* a Hub cell by construction
(`GE-2`), so if Hub cells counted, this guarantee would fail on every
single board, unconditionally -- clearly not the intent. `mg10_holds`
exempts `hub_cells(n)` together with `apron_cells(n)`, read as the
guarantee implicitly inheriting `GE-1`'s framing of Hub-and-Apron as the
one shared endpoint neighbourhood every route is expected to converge on,
not a "non-Apron" congestion problem. `GE-4`'s own point -- the Hub's 8
outward edges are deliberately *not* a bottleneck -- supports this: the
guarantee's entire purpose is to catch congestion the generator could
plausibly avoid, and the Hub's convergence is not avoidable by any
generator, so excluding it from the count is the only reading under which
the guarantee can ever be *useful* rather than vacuously false.

---

## OQ-14 — the k-shortest-paths search applies each spur's "forbidden
## next step" everywhere in the spur sub-search, not only at the spur's
## own first edge (Yen's algorithm's textbook placement)

Textbook Yen's algorithm removes a candidate-blocking edge **only** from
the spur node's own outgoing edge set for that one spur attempt -- the
rest of the spur sub-search graph is left untouched, because in a plain
edge-weighted graph a node carries no memory of how it was entered, so
there is nothing else to restrict.

`G_T`'s nodes are `(cell, entryDir)` pairs (`TM-12`), not bare cells, and
`k_shortest_paths_to_hub`'s `root_path`/`excluded_cells` bookkeeping is
expressed in **cells**, projected down from the node-level graph for
simplicity (matching `solve_cost_with_path`'s own cell-sequence return
type, which this module builds directly on). Re-deriving the *exact*
textbook placement -- excluded only at the one specific node-level edge
leaving the spur node, keyed by its actual entry direction, and nowhere
else in the sub-search -- would need the exclusion set to carry entry
directions too, and `restricted_shortest_path`'s `excluded_edges` parameter
intentionally does not (it is checked by `(from_cell, to_cell)`, applied at
every node the spur search visits, not only the spur node itself).

**Why this is safe rather than merely convenient:** the effect is to
additionally forbid the exact `(from_cell, to_cell)` step *anywhere* it
might recur deeper in the spur search, not only at the spur node. This can
only ever **shrink** the search's option set relative to the textbook
placement -- it never allows a step textbook Yen's would forbid, and the
one thing it can do wrong is occasionally miss a legitimate shortest path
that happens to reuse that exact directed cell-pair step somewhere
unrelated later in the route. `k_shortest_paths_to_hub` is already an
approximate tool for `MG-9`'s own stated purpose (populating a diversity
pool to search for *one* satisfying pair within, not a provably-exact
enumeration the rest of the spec depends on for correctness the way
`MG-6`/`MG-7` do), so a documented conservative narrowing is an acceptable
trade for not needing a second, direction-aware exclusion mechanism.

**What would falsify this reading:** a board where this conservative
exclusion causes `k_shortest_paths_to_hub` to return fewer than 4 routes
even though a human given the same board could find 4 genuinely distinct
ones by hand -- i.e. a case where the narrowing actually costs something
observable, not merely a theoretical gap. None of this increment's test
fixtures or the measurement sweep in `reference/PROGRESS.md` hit this;
revisit if one is found.

## OQ-15 — `MG-21`'s count/rounding formula and `MG-23`'s own same-type
## min-distance formula each disagree with section 3.5's per-size table,
## at small N, and the spec gives no rule for which one wins

Three independent places in the document each state numbers for "how many
gems/upgrades, and how far apart", and they do not all agree once you
actually compute them:

1. **`MG-21`**: `count = round(base x densityFactor x (N/16)**2)`,
   rounded to a multiple of 4 (gems) or capped at 8 (upgrades), with
   `base` read as the GDD's own "10 gems, 8 upgrades" (also stated
   directly in `MG-21`'s own text as the medium-density anchor).
2. **`MG-23`**: same-type min distance `max(2, N/8)` for gems,
   `max(4, N/3)` for upgrades.
3. **Section 3.5's own per-size table**: a directly-authored
   `(gems, upgrades, gem-min-dist, upg-min-dist)` quadruple per preset
   size, stated as "starting values to tune from playtest, not
   measurements to preserve".
4. **Section 10.4 (`DS-4`)**: a *third*, differently-shaped formula
   (`ceil(cells/K)` for density-dependent `K`) for the same "count"
   quantity `MG-21` already defines -- not yet in scope (`DS-*` is a much
   later increment, section 10, Developer Settings), noted here only so
   whoever implements it is not surprised to find a second formula.

Computing (1) and (2) at every preset size and comparing against (3):
gems match (3) closely (exactly at `N=16`, the formula's own anchor
point, where `(16/16)**2 == 1`); upgrades diverge more as `N` moves away
from 16 (e.g. `MG-21`'s formula gives upgrades=4 at `N=12`, the table
says 8); and `MG-23`'s min-distance formula disagrees with the table's
own `upg-min-dist` column specifically at `N=8` (formula: `max(4, round(
8/3)) = 4`; table: `2`) while matching exactly at every other preset size
(`12, 16, 20, 24`).

**Reading taken:** these are two different *authorities* for two
different *modes*, not one formula with arithmetic errors in it --
`MG-21` itself resolves an almost identical tension for the raw GDD
numbers ("density is a preset that *drives* the numbers; `custom` makes
the numbers authoritative") and `DS-4`'s own text hedges with "close to
the same configuration", not "exactly" -- an acknowledgement, not an
oversight. Section 3.5's table is read as the literal, directly-authored
numbers for the shipped `custom` density (what section 10.2's schema
default, `scatterDensity: "custom"`, actually ships with); `MG-21`'s
formula (and, when it lands, `MG-23`'s own same-type spacing formula) is
read as governing only the `low`/`medium`/`high` *preset* path, where no
other authoritative number exists. The two are allowed to diverge away
from the `N=16` anchor, and that is not a bug to reconcile here.

**Consequence for this increment** (`collectibles.py`): `gem_count_for_
density`/`upgrade_count_for_density` implement `MG-21`'s formula
literally, for the preset-density path only. `COLLECTIBLE_MIN_DISTANCE_
DEFAULTS` uses section 3.5's own table directly (the same pattern
`generator.ACCRETION_DEFAULTS` already established for `C_target`/rock
ceiling) as a stand-in for `MG-23`'s same-type spacing in **both** modes,
for now -- `MG-23` itself (not yet implemented) is the increment that
should decide whether its own formula ever applies instead of the table,
and inherits the `N=8` upgrade-distance disagreement above as a known
finding to resolve, not rediscover.

**What would falsify this reading:** a later section of the spec stating
explicitly that `MG-21`/`MG-23`'s formulas and section 3.5's table are
meant to be identical (in which case one of the two sides has a plain
arithmetic slip that should be corrected, not preserved), or developer
guidance to that effect. Nothing found elsewhere in the document says
this; `DS-4`'s own "close to" phrasing is the strongest signal available
and points the other way.

**Rounding tie-break**, a smaller sub-decision bundled into the same
place: `MG-21` says "round" without specifying a tie-break, for either
the count formula's own `round()` or the separate "round to nearest
multiple of 4" step. Both are read as "round half away from zero" in
`collectibles._round_half_up`/`round_to_multiple_of_4`, the ordinary
everyday meaning of "round" -- not Python's own `round()`, which is
banker's rounding, and not used here at all so that every step stays
exact `Fraction` arithmetic (`MG-24`: "no float accumulation anywhere").
This choice is not forced by anything else in the document; it was
checked against section 3.5's table at the `N=16` anchor (where it
reproduces 12 gems / 8 upgrades exactly) as the only available
cross-check, and recorded here since a different tie-break convention
would only show up as a difference at an exact half-integer boundary,
easy to miss without this note.

## OQ-16 — `MG-22`'s "one deliberately contested orbit placed on the
## diagonals, equidistant between each adjacent pair of spawns" has no
## defensible precise geometric reading, and is deferred rather than
## guessed

`MG-22`'s gem placement adds, beyond the ordinary C4 quadruples: "plus
one deliberately contested orbit placed on the diagonals, equidistant
between each adjacent pair of spawns". Working this out literally --
solve for a cell equidistant (Manhattan) from two adjacent spawns (e.g.
`S0` and `S1`) that also lies on one of the board's two main diagonals --
runs into a real obstruction, not merely an aesthetic ambiguity: for
every even preset `N`, the exact equidistant point along the relevant
diagonal is at a non-integer coordinate (`t = (N-1)/2`), and the two
nearest integer cells it rounds to **are Hub cells** (e.g. at `N=16` the
two nearest candidates are `(7,8)` and `(8,7)`, both inside `HUB`).
`FINISH_LOCKED` Hub cells cannot carry a gem, so the literal
"equidistant, on the diagonal" reading degenerates to exactly the cells
this rule cannot use, for every preset size -- which strongly suggests
"equidistant" here is not meant in the strict full-board-diagonal sense,
but the spec gives no alternative, more local, definition (e.g. "at the
same radial distance from the Hub as the spawns, but along the diagonal
direction" is a plausible intent, but is itself an inference, not a
reading of stated text, in the same way `OQ-5`'s wedge radius was).

**Decision taken:** rather than ship a formula this low-confidence (a
guess dressed up as a derivation), this one sub-clause of `MG-22` is
**deferred**, alongside all of `MG-23` (which this increment also defers
in full -- see `reference/PROGRESS.md`). The ordinary C4-quadruple
placement for both gems and upgrades, which has a clear, defensible
reading and is the overwhelming majority of `MG-22`'s actual content, is
implemented and tested this increment (`collectibles.place_collectible_
orbits`). This is a narrower deferral than it might first look: of
`MG-22`'s two sentences, only the second (one single orbit, described in
one clause, with no load-bearing test anywhere in section 12.1's own
invariant table) is deferred; the first (ordinary orbits, `MG-15`
holding by construction) is not.

**What the next increment needs to resolve this:** either a precise
restatement of "equidistant... on the diagonals" that does not collapse
onto the Hub (most likely: equidistant in a *local* sense, parameterised
by each spawn's own radial distance from the Hub, swept along the
diagonal direction instead of the axis-aligned direction `GE-5`'s spawns
already use), or developer confirmation that the four cells nearest the
Hub along each diagonal (the ones this derivation finds) are intended
and that "equidistant between spawns" was never meant literally in
Manhattan distance at all.
