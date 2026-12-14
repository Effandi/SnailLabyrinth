# Snail Labyrinth — headless reference implementation

Pure Python 3, standard library only. This package is an executable oracle
for `SNAIL_LABYRINTH_TECHNICAL_SPEC.md`: the eventual Godot/GDScript port
is checked against it, not the other way around. See the technical spec
(authoritative) and `DECISIONS.md` (locked developer rulings) at the repo
root for the rules this code implements.

Every rule the code implements is cited in a module or test docstring by
its spec id (`TM-`, `GE-`, `MG-`, `MV-`, `CD-`, `AS-`, `MR-`, `MP-`, `FZ-`,
`DS-`, `HT-`, `V1-`, `BO-`). Rules the spec leaves ambiguous are recorded
in `OPEN_QUESTIONS.md`, not resolved silently.

## Running the tests

From the repository root:

```sh
cd reference
python3 -m unittest discover -s tests -t . -v
```

No third-party packages are used or required (no pytest, no pip install).
`python3 -I` (isolated mode) also works and is what CI should use.

## Layout

```
reference/
  snail_labyrinth/     # the simulation core
    tiles.py           # TM-1..TM-5: mask/direction algebra, shape derivation
    grid.py            # TM-1, TM-6, TM-8, TM-9: grid storage, connectivity
  tests/                # one test module per snail_labyrinth module,
                        # citing the spec rule each test verifies
  PROGRESS.md           # what is implemented and what's next (read this first)
  OPEN_QUESTIONS.md     # ambiguities found in the spec, with reasoning
```

## Status

See `PROGRESS.md` for exactly what is implemented, what spec rules are
covered, and what the next increment is.
