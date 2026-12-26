"""Algoritmos sobre grafos dirigidos en memoria. Iterativos para soportar repositorios profundos."""

from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Callable, Iterable

Adjacency = dict[str, set[str]]


def strongly_connected(adj: Adjacency) -> list[list[str]]:
    """Tarjan iterativo. Devuelve componentes con ciclo (tamaño > 1 o autoarista)."""
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    on_stack: set[str] = set()
    stack: list[str] = []
    out: list[list[str]] = []
    for start in sorted(adj):
        if start in index:
            continue
        work = [(start, iter(sorted(adj.get(start, ()))))]
        index[start] = low[start] = len(index)
        stack.append(start)
        on_stack.add(start)
        while work:
            node, children = work[-1]
            for c in children:
                if c not in index:
                    index[c] = low[c] = len(index)
                    stack.append(c)
                    on_stack.add(c)
                    work.append((c, iter(sorted(adj.get(c, ())))))
                    break
                if c in on_stack:
                    low[node] = min(low[node], index[c])
            else:
                work.pop()
                if work:
                    low[work[-1][0]] = min(low[work[-1][0]], low[node])
                if low[node] == index[node]:
                    comp = []
                    while True:
                        w = stack.pop()
                        on_stack.discard(w)
                        comp.append(w)
                        if w == node:
                            break
                    if len(comp) > 1 or node in adj.get(node, ()):
                        out.append(sorted(comp))
    return sorted(out, key=lambda c: (-len(c), c))


def shortest_cycle(adj: Adjacency, component: list[str]) -> list[str]:
    """Ciclo concreto más corto que pasa por el primer nodo del componente que lo permita."""
    inside = set(component)
    best: list[str] = []
    for start in component[:25]:
        parent: dict[str, str] = {}
        queue = deque([start])
        while queue:
            n = queue.popleft()
            for c in sorted(adj.get(n, set()) & inside):
                if c == start:
                    path = [n]
                    while path[-1] != start:
                        path.append(parent[path[-1]])
                    path.reverse()
                    if not best or len(path) < len(best):
                        best = path
                    queue.clear()
                    break
                if c not in parent:
                    parent[c] = n
                    queue.append(c)
    return best


def reach(adj: Adjacency, starts: Iterable[str], depth: int = 50, limit: int = 5000) -> dict[str, tuple[int, str]]:
    """BFS: nodo -> (distancia, predecesor). No incluye los puntos de partida."""
    starts = list(starts)
    out: dict[str, tuple[int, str]] = {}
    queue = deque((s, 0) for s in starts)
    origin = set(starts)
    while queue and len(out) < limit:
        n, d = queue.popleft()
        if d >= depth:
            continue
        for c in sorted(adj.get(n, ())):
            if c not in out and c not in origin:
                out[c] = (d + 1, n)
                queue.append((c, d + 1))
    return out


def path_to(tree: dict[str, tuple[int, str]], node: str) -> list[str]:
    path = [node]
    while path[-1] in tree:
        path.append(tree[path[-1]][1])
    return path[::-1]


def group_edges(edges: Iterable[tuple[str, str]], group: Callable[[str], str]) -> dict[tuple[str, str], int]:
    out: dict[tuple[str, str], int] = defaultdict(int)
    for a, b in edges:
        ga, gb = group(a), group(b)
        if ga != gb:
            out[ga, gb] += 1
    return dict(out)
