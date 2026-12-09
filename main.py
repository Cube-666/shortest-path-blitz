"""Shortest Path Blitz solver.

Reads one case from /input/<id>.in (the only file there) and writes answers
to /output/<id>.out, one exact integer per query line, -1 when unreachable.
Falls back to stdin/stdout when /input is absent (local testing).

Input:  N M Q, then M directed edges "u v w" (0 <= u,v < N, 0 <= w <= 10**12),
then Q queries "s t".  Nodes are 0-based.  Bounds: N <= 25000, M <= 60000,
Q <= 50000, and the summed reach over distinct sources is at most 160000.

Method
------
* Parse every integer in one C-speed pass: list(map(int, data.split())).
* Adjacency as one list per node of packed ints (w << 15) | v.  Node ids fit
  in 15 bits (N <= 25000 < 32768), so packing is exact for any weight and a
  relaxation is just a mask and a shift.  Self-loops are dropped: with
  non-negative weights they can never improve a distance, and s == t is 0.
* Queries are grouped by source; one search per distinct source, stopping as
  soon as every distinct target of that source has been settled.
* Heap entries are packed ints (dist << 15) | node, so the binary heap
  compares plain ints and never allocates tuples.
* When the largest edge weight is small (<= 64) Dial's bucket algorithm
  replaces the heap: tentative distances always lie within [d, d + max_w],
  so a circular array of max_w + 1 buckets holds them exactly, zero-weight
  edges included.
* One distance array is reused across sources.  Nodes whose distance is set
  are recorded in a touched list and reset afterwards, so a case with many
  sources never pays O(N) clearing per source.  Answers are exact Python
  ints, correct well past 2**53.
"""

import os
import sys
from heapq import heappop, heappush

INF = 1 << 62
MASK = 32767  # 2**15 - 1, node ids are < 25000


def solve() -> None:
    # ---- locate input / output -------------------------------------------
    try:
        names = os.listdir("/input")
    except OSError:
        names = []
    if names:
        name = names[0]
        with open("/input/" + name, "rb") as fh:
            data = fh.read()
        stem = name[:-3] if name.endswith(".in") else name
        out_path = "/output/" + stem + ".out"
    else:
        data = sys.stdin.buffer.read()
        out_path = None

    ints = list(map(int, data.split()))
    if not ints:
        return
    n, m, q = ints[0], ints[1], ints[2]
    answers = [-1] * q
    qstart = 3 + 3 * m

    # Strided slices are built in C and zip unpacks triples/pairs faster
    # than stepping an index through the flat int list by hand.
    if m == 0:
        # No edges: only s == t is reachable, at distance 0.
        sources = ints[qstart:qstart + 2 * q:2]
        targets = ints[qstart + 1:qstart + 2 * q:2]
        for idx, (s, t) in enumerate(zip(sources, targets)):
            if s == t:
                answers[idx] = 0
        emit(answers, out_path)
        return

    # ---- adjacency (packed edges) -----------------------------------------
    adj = [[] for _ in range(n)]
    us = ints[3:qstart:3]
    vs = ints[4:qstart:3]
    ws = ints[5:qstart:3]
    max_w = max(ws)
    for u, v, w in zip(us, vs, ws):
        if u != v:
            adj[u].append((w << 15) | v)
    del us, vs, ws

    # ---- group queries by source ------------------------------------------
    groups = {}
    sources = ints[qstart:qstart + 2 * q:2]
    targets = ints[qstart + 1:qstart + 2 * q:2]
    for idx, (s, t) in enumerate(zip(sources, targets)):
        g = groups.get(s)
        if g is None:
            g = groups[s] = ([], [])
        g[0].append(t)
        g[1].append(idx)
    del ints, data, sources, targets

    dist = [INF] * n
    is_target = bytearray(n)
    use_dial = max_w <= 64

    for s, (targets, indices) in groups.items():
        # Distinct targets still needing a search (s itself answers 0).
        needed = set(targets)
        needed.discard(s)
        if needed:
            for t in needed:
                is_target[t] = 1
            remaining = len(needed)
            dist[s] = 0
            touched = [s]
            if use_dial:
                remaining = dial(
                    s, adj, dist, is_target, remaining, touched, max_w
                )
            else:
                remaining = dijkstra(
                    s, adj, dist, is_target, remaining, touched
                )
            for t in needed:
                is_target[t] = 0
        # Fill this source's answers before resetting distances.
        for t, qi in zip(targets, indices):
            if t == s:
                answers[qi] = 0
            else:
                d = dist[t]
                if d != INF:
                    answers[qi] = d
        if needed:
            for v in touched:
                dist[v] = INF

    emit(answers, out_path)


def dijkstra(s, adj, dist, is_target, remaining, touched):
    """Binary-heap Dijkstra from s; stops when all targets are settled."""
    heap = [s]  # packed (0 << 15) | s
    push = heappush
    pop = heappop
    while heap:
        e = pop(heap)
        u = e & MASK
        d = e >> 15
        if d != dist[u]:
            continue  # stale heap entry, u already settled cheaper
        if is_target[u]:
            remaining -= 1
            if not remaining:
                break
        for pe in adj[u]:
            v = pe & MASK
            nd = d + (pe >> 15)
            if nd < dist[v]:
                if dist[v] == INF:
                    touched.append(v)
                dist[v] = nd
                push(heap, (nd << 15) | v)
    return remaining


def dial(s, adj, dist, is_target, remaining, touched, max_w):
    """Dial's algorithm for small integer weights (max_w <= 64).

    Tentative distances lie in [cur, cur + max_w], so max_w + 1 circular
    buckets are enough.  Zero-weight edges push into the current bucket,
    which is drained before cur advances.
    """
    width = max_w + 1
    buckets = [[] for _ in range(width)]
    buckets[0].append(s)
    pending = 1
    cur = 0
    bi = 0  # bucket index for cur
    while remaining and pending:
        bucket = buckets[bi]
        if not bucket:
            cur += 1
            bi += 1
            if bi == width:
                bi = 0
            continue
        while bucket:
            u = bucket.pop()
            pending -= 1
            if dist[u] != cur:
                continue  # stale entry from an earlier, dearer push
            if is_target[u]:
                remaining -= 1
                if not remaining:
                    return remaining
            for pe in adj[u]:
                v = pe & MASK
                w = pe >> 15
                nd = cur + w
                if nd < dist[v]:
                    if dist[v] == INF:
                        touched.append(v)
                    dist[v] = nd
                    # bi + w < 2 * width, so one conditional wrap replaces
                    # the modulo for the target bucket.
                    nbi = bi + w
                    if nbi >= width:
                        nbi -= width
                    buckets[nbi].append(v)
                    pending += 1
        cur += 1
        bi += 1
        if bi == width:
            bi = 0
    return remaining


def emit(answers, out_path):
    text = "\n".join(map(str, answers))
    if answers:
        text += "\n"
    if out_path is None:
        sys.stdout.write(text)
    else:
        with open(out_path, "wb") as fh:
            fh.write(text.encode())


if __name__ == "__main__":
    solve()
