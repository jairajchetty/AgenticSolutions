"""An overview of everything an ontology holds: its entities and the relations stated between them,
laid out in one column per class so that relations mostly point left to right.

Generic: classes are the file's own defined classes, relations its own defined properties. Only
stated triples are drawn; the reasoner's inferred ones would double the lines.
"""
from __future__ import annotations

from collections import defaultdict
from statistics import mean

from rdflib import RDF, URIRef

from .graph import OntologyStore

MAX_ENTITIES = 400
SWEEPS = 3


def _local_name(short: str) -> str:
    """A property's own name: after the prefix of a prefixed name, else after the IRI's last # or /."""
    if "://" not in short and ":" in short:
        return short.split(":", 1)[1]
    return short.rstrip("/#").rsplit("#", 1)[-1].rsplit("/", 1)[-1]


def _class_depths(classes: list[URIRef], links: set[tuple[URIRef, URIRef]]) -> dict[URIRef, int]:
    """Longest path from each class to a class with no outgoing links. An edge back to a class still
    being explored is ignored, which breaks cycles; self-loops are left out by the caller."""
    out = defaultdict(set)
    for a, b in links:
        out[a].add(b)
    depth: dict[URIRef, int] = {}
    on_stack: set[URIRef] = set()

    def visit(c: URIRef) -> int:
        if c in depth:
            return depth[c]
        on_stack.add(c)
        best = 0
        for nxt in sorted(out[c]):
            if nxt not in on_stack:
                best = max(best, visit(nxt) + 1)
        on_stack.discard(c)
        depth[c] = best
        return best

    for c in classes:
        visit(c)
    return depth


def _order_rows(columns: list[list[URIRef]], neighbours: dict[URIRef, set[URIRef]],
                name: dict[URIRef, str]) -> dict[URIRef, int]:
    """Barycenter ordering: each sweep re-sorts a column by the mean row of its entities' neighbours."""
    for col in columns:
        col.sort(key=lambda e: (name[e], str(e)))
    row = {e: i for col in columns for i, e in enumerate(col)}
    order = list(range(len(columns)))
    for sweep in range(SWEEPS * 2):
        for ci in (order if sweep % 2 == 0 else reversed(order)):
            col = columns[ci]
            members = set(col)
            def key(e):
                others = [row[n] for n in neighbours[e] if n not in members]
                return (mean(others) if others else row[e], name[e], str(e))
            col.sort(key=key)
            for i, e in enumerate(col):
                row[e] = i
    return row


def build_overview(store: OntologyStore, limit: int = MAX_ENTITIES) -> dict:
    """The overview payload: classes with their columns, entities with their rows, stated relations."""
    stated = store.stated
    defined = store.defined_classes()
    properties = store.defined_properties()

    cls_of: dict[URIRef, URIRef] = {}
    for s, _, c in stated.triples((None, RDF.type, None)):
        if c in defined and isinstance(s, URIRef) and (s not in cls_of or str(c) < str(cls_of[s])):
            cls_of[s] = c

    edges = sorted({(s, p, o) for s, p, o in stated if p in properties and s in cls_of and o in cls_of},
                   key=lambda t: tuple(map(str, t)))

    members: dict[URIRef, list[URIRef]] = defaultdict(list)
    for e, c in cls_of.items():
        members[c].append(e)
    classes = sorted(members, key=str)
    links = {(cls_of[s], cls_of[o]) for s, _, o in edges if cls_of[s] != cls_of[o]}
    depth = _class_depths(classes, links)
    classes.sort(key=lambda c: (-depth[c], str(c)))
    column = {c: i for i, c in enumerate(classes)}

    payload = {
        "classes": [{"id": store.compact(c), "label": store.label(c) or store.compact(c),
                     "count": len(members[c]), "column": column[c]} for c in classes],
        "nodes": [], "edges": [],
        "too_large": len(cls_of) > limit, "entities": len(cls_of),
        "error": store.status.get("error"),
    }
    if payload["too_large"]:
        return payload

    name = {e: store.label(e) or store.compact(e) for e in cls_of}
    neighbours: dict[URIRef, set[URIRef]] = defaultdict(set)
    for s, _, o in edges:
        if s != o:
            neighbours[s].add(o)
            neighbours[o].add(s)
    row = _order_rows([members[c] for c in classes], neighbours, name)

    payload["nodes"] = [{"id": store.compact(e), "label": name[e], "cls": store.compact(cls_of[e]), "row": row[e]}
                        for c in classes for e in members[c]]
    payload["edges"] = [{"source": store.compact(s), "target": store.compact(o),
                         "label": _local_name(store.compact(p))} for s, p, o in edges]
    return payload
