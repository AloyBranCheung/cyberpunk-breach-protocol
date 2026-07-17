# Solving Breach Protocol

*An optimal solver for Cyberpunk 2077's hacking minigame — companion write-up to `breach_protocol_solver.py`.*

Breach Protocol looks like a memory-and-reflex test, but underneath it's a small, well-defined combinatorial search problem — small enough that a provably optimal solution can be found in milliseconds. This document walks through the formalization, why exhaustive search is the right tool, the string-matching trick that makes the implementation clean, and the pruning that makes it fast.

## The puzzle, formalized

Every breach gives you three things. First, a **code matrix**: an N×N grid over six byte values (`1C`, `55`, `7A`, `BD`, `E9`, `FF`), with N running from 5 to 7 depending on the access point. Second, a **buffer** that holds up to B bytes, where B is whatever your cyberdeck provides. Third, a list of **daemons**: short byte sequences (typically two to four bytes), each carrying some reward.

You fill the buffer by picking cells from the matrix under a strict movement rule. The first pick must come from the top row. After that, picks alternate axis: the second pick must share the first pick's column, the third must share the second's row, the fourth the third's column, and so on. No cell may ever be picked twice, and you may stop before the buffer is full.

A daemon uploads if its byte sequence appears *contiguously* anywhere in the buffer. Two properties of this rule matter enormously for strategy. Matches may overlap: the buffer `1C 55 BD` completes both `1C 55` and `55 BD` in three picks instead of four. And matches don't have to be adjacent to each other: junk bytes between two daemon segments are perfectly fine, as long as each daemon itself is unbroken. Skilled human players exploit both — chaining daemons through shared bytes, and burning a "wasted" pick purely to reposition on the grid.

The objective is to choose a legal pick sequence of length at most B that maximizes the total reward of uploaded daemons, preferring fewer picks among equal-reward solutions.

## Why exhaustive search is the right tool

Bound the search tree: every pick offers at most N candidate cells, and you make at most B picks, so the tree has at most N^B nodes. The worst case in the game is roughly 7^8 ≈ 5.8 million — trivial for a modern machine. A depth-bounded depth-first search therefore yields a *provably optimal* answer; heuristics are only needed for speed, never for correctness.

It's worth noting why this isn't a cleaner shortest-path or dynamic-programming problem. The reward isn't additive per move — it's a substring property of the entire pick sequence — and the no-reuse rule means the search state must include the set of consumed cells. A full node is really the tuple *(current cell, which axis is next, used-cell set, per-daemon match progress, completed set)*. That combined state almost never repeats across the tree, so memoization buys nothing. Plain bounded DFS with good pruning is the honest tool for the job.

## Tracking matches with KMP automata

The naive way to score a node is to rebuild the buffer string and substring-scan every daemon. That works at this scale, but there's a much more elegant formulation: give each daemon its own **KMP string-matching automaton**, whose state is defined as *the length of the longest prefix of the daemon that equals a suffix of the bytes picked so far*.

Feeding a picked byte into an automaton is then a single lookup in a precomputed transition table (the alphabet is only six symbols, so the tables are tiny). When an automaton's state reaches the daemon's full length, that daemon has just uploaded: mark it done, bank its reward, and ignore it for the rest of the branch.

A concrete example with the daemon `1C 55`: feed `55` and the state stays 0 (no prefix ends here); feed `1C` and it moves to 1; feed another `1C` and the failure link keeps it at 1 rather than resetting to 0; feed `55` and it reaches 2 — uploaded.

This formulation captures both human tricks with zero special-case code. Overlap chaining works because the automata are independent, so a single byte can advance several daemons simultaneously. Filler and repositioning picks work because a junk byte merely *partially* resets an automaton via its failure links — and daemons sitting in disjoint chunks of the buffer with garbage between them match exactly as the rules intend.

The automaton states pay one more dividend: daemon *i* needs at least `len(i) − state(i)` more picks to finish, which is exactly the ingredient for an admissible pruning bound.

## Pruning, move ordering, and tie-breaks

The search visits each node as follows. Since stopping early is always legal, every node is first recorded as a candidate solution — best score wins, and among equal scores the shorter pick sequence wins. If the buffer is full or every daemon is done, the branch ends.

Otherwise compute an optimistic bound: the sum of rewards of all incomplete daemons whose remaining need (`len − state`) still fits in the remaining picks. If the current score plus that bound cannot *strictly* beat the best score found so far, prune the branch. (The comparison is strict so that branches with merely equal potential survive — they might reach the same score in fewer picks.)

Finally, order the children before recursing: picks that complete a daemon first, then picks by how much total automaton progress they generate. This move ordering is what makes the bound bite — a strong solution is found within the first few descents, after which the vast majority of the tree is cut without being visited.

## The algorithm, sketched

```text
best = (score = 0, picks = ∞)

def dfs(cell, next_axis, used, picks, automata, done_mask, score):
    best = max(best, (score, -picks))          # stopping early is always legal
    if picks == B or done_mask == ALL:
        return
    if score + optimistic_remaining(automata, B - picks) < best.score:
        return                                  # admissible bound — prune
    for nxt in unused cells sharing cell's row/column (axis flips each pick),
               ordered by completions then automaton progress:
        a2, d2, s2 = advance_all_automata(automata, done_mask, score, byte[nxt])
        dfs(nxt, flip(next_axis), used ∪ {nxt}, picks + 1, a2, d2, s2)

for c in top_row:                               # first pick: anywhere in row 0
    dfs((0, c), COLUMN, {(0, c)}, 1, fed_with(byte[0][c]), ...)
```

The reference implementation in `breach_protocol_solver.py` follows this shape directly, using a bitmask for the used-cell set, a bitmask for completed daemons, and a small integer vector for the automaton states.

## Results

The demo puzzle in the script is a 5×5 board with buffer 7 and three daemons: `1C 55` (reward 1), `55 BD` (reward 2), and `BD E9 7A` (reward 5). The solver's output:

```text
 E9     BD     55    [1C]1   7A
 55     E9     1C     BD     FF
 1C    [BD]3   E9    [55]2   55
 7A     FF     BD     1C     55
 55    [E9]4  [7A]5   BD     7A

picks  : (0,3) -> (2,3) -> (2,1) -> (4,1) -> (4,2)
buffer : 1C 55 BD E9 7A   (5/7 used)
uploads: DATAMINE_V1, DATAMINE_V2, DATAMINE_V3
score  : 8
```

Note that it uploaded all three daemons in only five of the seven available picks by chaining them through overlaps — `1C 55` and `55 BD` share the `55`, and `55 BD` hands off into `BD E9 7A` — behavior that falls out of the automata for free rather than being special-cased.

On a benchmark of twenty random worst-size boards (7×7, buffer 8, four daemons of lengths 2–4), the solver ran in roughly 40–130 ms per puzzle in pure Python, with every result passing an independent legality validator. Typical in-game boards are smaller and solve essentially instantly. A Rust or TypeScript port of the same hot loop would land comfortably in the sub-millisecond range.

## Using the solver

Edit the `__main__` block at the bottom of `breach_protocol_solver.py`: enter the grid rows as space-separated strings, set the buffer size, and list the daemons with reward weights reflecting what you actually value (for access points, the highest-tier Datamine is usually worth far more than the others, so weight it accordingly).

```python
grid = [row.split() for row in [
    "E9 BD 55 1C 7A",
    "55 E9 1C BD FF",
    "1C BD E9 55 55",
    "7A FF BD 1C 55",
    "55 E9 7A BD 7A",
]]
daemons = [
    Daemon("DATAMINE_V1", tuple("1C 55".split()),    reward=1),
    Daemon("DATAMINE_V2", tuple("55 BD".split()),    reward=2),
    Daemon("DATAMINE_V3", tuple("BD E9 7A".split()), reward=5),
]
sol = solve(grid, buffer_size=7, daemons=daemons)
```

The solver silently drops any daemon longer than the buffer, since it can never upload. `render()` prints the pick order overlaid on the grid, and `validate()` asserts that the returned path obeys every movement rule and that each claimed daemon really appears in the buffer.

## Extensions and alternatives

The natural next step is a full auto-solver that reads the screen. Because the matrix only ever contains six distinct glyphs, OpenCV template matching on cropped cells is far more reliable than general OCR — capture, match each cell against six templates, feed the solver, and print the click order. Conveniently, the in-game timer doesn't start until your first selection, so there is no rush between screenshot and solution.

An alternative algorithm seen in community solvers is worth knowing: enumerate subsets and orderings of the daemons, merge each into a shortest common superstring by exploiting suffix–prefix overlaps, and then search the grid for a path matching that exact target string, trying subsets in descending reward order. It produces the same answers, but it needs extra machinery to handle filler picks between daemon segments and it's simply more code — the DFS-plus-automata design gets overlap merging and repositioning for free, and the search space is small enough that nothing faster is needed.
