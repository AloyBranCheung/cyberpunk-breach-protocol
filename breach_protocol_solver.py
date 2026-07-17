#!/usr/bin/env python3
"""
Breach Protocol solver -- the hacking minigame from Cyberpunk 2077.

The puzzle
----------
* An N x N code matrix of byte values (the game uses 1C, 55, 7A, BD, E9, FF).
* A buffer that holds up to B bytes (whatever your cyberdeck gives you).
* A set of daemons: short byte sequences, each with a reward.

You build the buffer by picking cells from the matrix:
  * the first pick must come from the top row;
  * picks then alternate axis -- the 2nd pick must share the 1st pick's
    column, the 3rd shares the 2nd pick's row, and so on;
  * no cell may be picked twice;
  * you may stop before the buffer is full.

A daemon uploads if its sequence appears *contiguously* anywhere in the
buffer. Matches may overlap ("1C 55 BD" completes both "1C 55" and
"55 BD"), and junk filler bytes between two matches are fine.

The solver
----------
Exhaustive depth-first search over all legal paths. The space is tiny:
at most N choices per pick and at most B picks => <= N^B (~7^8 ~ 5.8M)
nodes worst case, so optimality is cheap.

Each daemon is tracked with a KMP string-matching automaton whose state is
"length of the longest prefix of this daemon that is a suffix of the bytes
picked so far". That makes matching incremental and overlap-aware, and the
states give an admissible upper bound used to prune the search.

Result: maximum total reward, tie-broken by fewest picks used.
Daemons longer than the buffer are silently dropped (impossible to upload).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Sequence, Tuple

Cell = Tuple[int, int]


@dataclass(frozen=True)
class Daemon:
    name: str
    seq: Tuple[str, ...]
    reward: int  # relative value; weight the daemons you actually care about


@dataclass
class Solution:
    score: int
    path: List[Cell]        # picks in order, as (row, col)
    buffer: List[str]       # bytes those picks produce
    completed: List[Daemon]


# ---------------------------------------------------------------------------
# KMP machinery: one automaton per daemon.
# State s means "the last s bytes fed equal the first s bytes of the daemon".
# Reaching s == len(seq) means the daemon just finished uploading.
# ---------------------------------------------------------------------------

def _failure(seq: Sequence[str]) -> List[int]:
    fail = [0] * len(seq)
    k = 0
    for i in range(1, len(seq)):
        while k > 0 and seq[i] != seq[k]:
            k = fail[k - 1]
        if seq[i] == seq[k]:
            k += 1
        fail[i] = k
    return fail


def _transition_table(seq: Sequence[str]) -> List[Dict[str, int]]:
    """trans[state][token] -> next state; tokens absent from the map go to 0."""
    fail = _failure(seq)
    table: List[Dict[str, int]] = []
    for state in range(len(seq)):
        row: Dict[str, int] = {}
        for tok in set(seq):
            s = state
            while s > 0 and seq[s] != tok:
                s = fail[s - 1]
            row[tok] = s + 1 if seq[s] == tok else 0
        table.append(row)
    return table


# ---------------------------------------------------------------------------
# Search
# ---------------------------------------------------------------------------

def solve(grid: List[List[str]], buffer_size: int,
          daemons: List[Daemon]) -> Solution:
    R, C = len(grid), len(grid[0])
    ds = [d for d in daemons if 0 < len(d.seq) <= buffer_size]
    trans = [_transition_table(d.seq) for d in ds]
    lens = [len(d.seq) for d in ds]
    n = len(ds)
    ALL = (1 << n) - 1

    best_score = 0
    best_path: List[Cell] = []
    best_mask = 0

    def feed(prog: List[int], mask: int, score: int, tok: str):
        """Advance every still-incomplete daemon automaton by one byte."""
        out = list(prog)
        for i in range(n):
            if mask >> i & 1:
                continue
            st = trans[i][prog[i]].get(tok, 0)
            if st == lens[i]:
                mask |= 1 << i
                score += ds[i].reward
                out[i] = 0
            else:
                out[i] = st
        return out, mask, score

    def dfs(r: int, c: int, pick_in_col: bool, used: int, path: List[Cell],
            prog: List[int], mask: int, score: int) -> None:
        nonlocal best_score, best_path, best_mask

        # We may stop at any point, so every node is a candidate solution.
        if score > best_score or (
            score == best_score and best_path and len(path) < len(best_path)
        ):
            best_score, best_path, best_mask = score, path.copy(), mask

        if len(path) == buffer_size or mask == ALL:
            return

        # Admissible bound: daemon i needs at least lens[i]-prog[i] more picks.
        left = buffer_size - len(path)
        ub = sum(
            ds[i].reward for i in range(n)
            if not mask >> i & 1 and lens[i] - prog[i] <= left
        )
        if ub == 0 or score + ub < best_score:
            return

        cells = (
            ((rr, c) for rr in range(R)) if pick_in_col
            else ((r, cc) for cc in range(C))
        )

        options = []
        for nr, nc in cells:
            bit = 1 << (nr * C + nc)
            if used & bit:
                continue
            nprog, nmask, nscore = feed(prog, mask, score, grid[nr][nc])
            # Try promising picks first: completions, then automaton progress.
            gain = (nscore - score) * 1000 + sum(nprog) - sum(prog)
            options.append((-gain, nr, nc, bit, nprog, nmask, nscore))
        options.sort(key=lambda o: o[0])

        for _, nr, nc, bit, nprog, nmask, nscore in options:
            path.append((nr, nc))
            dfs(nr, nc, not pick_in_col, used | bit, path,
                nprog, nmask, nscore)
            path.pop()

    zero = [0] * n
    for c0 in range(C):  # first pick: anywhere in the top row
        nprog, nmask, nscore = feed(zero, 0, 0, grid[0][c0])
        dfs(0, c0, True, 1 << c0, [(0, c0)], nprog, nmask, nscore)

    return Solution(
        score=best_score,
        path=best_path,
        buffer=[grid[r][c] for r, c in best_path],
        completed=[ds[i] for i in range(n) if best_mask >> i & 1],
    )


# ---------------------------------------------------------------------------
# Sanity checking + pretty printing
# ---------------------------------------------------------------------------

def validate(grid: List[List[str]], buffer_size: int, sol: Solution) -> None:
    R, C = len(grid), len(grid[0])
    assert len(sol.path) <= buffer_size, "path exceeds buffer"
    seen = set()
    for i, (r, c) in enumerate(sol.path):
        assert 0 <= r < R and 0 <= c < C, "cell out of bounds"
        assert (r, c) not in seen, "cell reused"
        seen.add((r, c))
        if i == 0:
            assert r == 0, "first pick must be in the top row"
        elif i % 2 == 1:
            assert c == sol.path[i - 1][1], "pick must share previous column"
        else:
            assert r == sol.path[i - 1][0], "pick must share previous row"
    buf = sol.buffer
    for d in sol.completed:
        k = len(d.seq)
        assert any(
            tuple(buf[j:j + k]) == d.seq for j in range(len(buf) - k + 1)
        ), f"{d.name} not actually in buffer"


def render(grid: List[List[str]], path: List[Cell]) -> str:
    order = {cell: i + 1 for i, cell in enumerate(path)}
    rows = []
    for r, row in enumerate(grid):
        cells = [
            f"[{tok}]{order[(r, c)]}" if (r, c) in order else f" {tok}  "
            for c, tok in enumerate(row)
        ]
        rows.append(" ".join(cell.ljust(6) for cell in cells))
    return "\n".join(rows)


# ---------------------------------------------------------------------------
# Demo -- swap in your own puzzle here
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    grid = [row.split() for row in [
        "E9 BD 55 1C 7A",
        "55 E9 1C BD FF",
        "1C BD E9 55 55",
        "7A FF BD 1C 55",
        "55 E9 7A BD 7A",
    ]]
    daemons = [
        Daemon("DATAMINE_V1", tuple("1C 55".split()), reward=1),
        Daemon("DATAMINE_V2", tuple("55 BD".split()), reward=2),
        Daemon("DATAMINE_V3", tuple("BD E9 7A".split()), reward=5),
    ]
    BUFFER = 7

    sol = solve(grid, BUFFER, daemons)
    validate(grid, BUFFER, sol)

    print(render(grid, sol.path), end="\n\n")
    print("picks  :", " -> ".join(f"({r},{c})" for r, c in sol.path))
    print(f"buffer : {' '.join(sol.buffer)}   ({len(sol.path)}/{BUFFER} used)")
    print("uploads:", ", ".join(d.name for d in sol.completed) or "none")
    print("score  :", sol.score)
