"""The ontology store: any Turtle ontology, with its OWL 2 RL inferences.

`OntologyStore(path)` keeps two RDF graphs: `stated`, the file as written, and
`inferred`, the file plus everything the OWL 2 RL rules derive from it (owlrl,
pure Python). `refresh()` reloads when the file's modification time or size
changes. A file that fails to parse keeps the last good graphs and reports the
error in `status`, so an edit in progress never takes the tools down.

Nothing here knows any particular ontology: the classes and properties are
whatever the file declares.
"""
from __future__ import annotations

import threading
import time
from collections import deque
from pathlib import Path

import owlrl
from pyshacl import validate as shacl_validate
from rdflib import OWL, RDF, RDFS, BNode, Graph, Literal, URIRef
from rdflib.collection import Collection
from rdflib.namespace import SH, SKOS, XSD
from rdflib.plugins.sparql import prepareQuery

REASON_TIMEOUT_S = 20  # well under the MCP client's 30 s, so a slow reload is not reported as unavailable
MAX_TRIPLES = 2_000_000
MAX_ROWS = 200
MAX_QUERY_CHARS = 5000
QUERY_TIMEOUT_S = 10
MAX_PATH = 6
# One reasoning run at a time, process-wide: a run that timed out keeps going in its
# thread (owlrl cannot be interrupted), so a reload while it runs skips reasoning.
_REASONING = threading.Lock()
_TARGETS = (SH.targetClass, SH.targetNode, SH.targetSubjectsOf, SH.targetObjectsOf)
_STANDARD = tuple(str(ns) for ns in (RDF, RDFS, OWL, XSD, SH))
# Properties that name an entity rather than relate it: read as names, not listed as relations.
_LABELS = (RDFS.label, SKOS.prefLabel)
_ALIASES = (SKOS.altLabel, SKOS.hiddenLabel)
_NAMING = _LABELS + _ALIASES
_ERROR = URIRef("http://www.daml.org/2002/03/agents/agent-ont#ErrorMessage")  # how owlrl reports a clash
_ERROR_TEXT = URIRef("http://www.daml.org/2002/03/agents/agent-ont#error")
MAX_REPORTED_INCONSISTENCIES = 10
_CLASS_TYPES = (OWL.Class, RDFS.Class)
_PROPERTY_TYPES = (OWL.ObjectProperty, OWL.DatatypeProperty, OWL.AnnotationProperty, RDF.Property)


class OntologyStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.stated = Graph()
        self.inferred = Graph()
        self._signature: tuple[int, int] | None = None
        self._loaded = False
        self._classes: set[URIRef] = set()
        self._properties: set[URIRef] = set()
        self._query_lock = threading.Lock()  # one query at a time, including one that timed out
        self.status = {"file": self.path.name, "loaded_at": None, "stated_triples": 0, "inferred_triples": 0,
                       "error": None, "reasoning": "none", "inconsistencies": []}

    @property
    def available(self) -> bool:
        return self._loaded

    # ------------------------------------------------------------------ loading

    def refresh(self) -> None:
        """Reload if the file changed since the last load. Never raises."""
        try:
            stat = self.path.stat()
        except OSError:
            self.status["error"] = f"Ontology file not found: {self.path.name}"
            return
        signature = (stat.st_mtime_ns, stat.st_size)
        if signature == self._signature:
            return
        self._signature = signature
        stated = Graph()
        try:
            stated.parse(self.path, format="turtle")
        except Exception as err:  # keep the last good graphs
            self.status["error"] = f"Could not parse {self.path.name}: {err}"
            return
        inferred, reasoning = _reason(stated)
        self.stated, self.inferred = stated, inferred
        self._classes = {s for t in _CLASS_TYPES for s in stated.subjects(RDF.type, t) if isinstance(s, URIRef)}
        declared = {s for t in _PROPERTY_TYPES for s in stated.subjects(RDF.type, t) if isinstance(s, URIRef)}
        used = {p for p in stated.predicates()
                if isinstance(p, URIRef) and not str(p).startswith(_STANDARD) and p not in _NAMING}
        self._properties = declared | used
        self._loaded = True
        clashes = sorted({str(inferred.value(e, _ERROR_TEXT)) for e in inferred.subjects(RDF.type, _ERROR)})
        self.status.update(loaded_at=time.strftime("%Y-%m-%dT%H:%M:%S"), stated_triples=len(stated),
                           inferred_triples=len(inferred), error=None, reasoning=reasoning,
                           inconsistencies=clashes[:MAX_REPORTED_INCONSISTENCIES])

    # ------------------------------------------------------------------ naming

    def defined_classes(self) -> set[URIRef]:
        return set(self._classes)

    def defined_properties(self) -> set[URIRef]:
        return set(self._properties)

    def compact(self, term) -> str:
        """A short name: a prefixed name from the file's own prefixes, else the full IRI."""
        if isinstance(term, URIRef):
            short = term.n3(self.stated.namespace_manager)
            return short[1:-1] if short.startswith("<") else short
        if isinstance(term, Literal):
            return str(term)
        return str(term)

    def label(self, term) -> str | None:
        """The entity's main name: its first label (rdfs:label or skos:prefLabel, sorted)."""
        labels = sorted({str(o) for prop in _LABELS for o in self.stated.objects(term, prop)})
        return labels[0] if labels else None

    def names(self, term) -> list[str]:
        """Every name an entity goes by: its rdfs:labels, then its skos:altLabel aliases."""
        labels = sorted({str(o) for prop in _LABELS for o in self.stated.objects(term, prop)})
        aliases = sorted({str(o) for prop in _ALIASES for o in self.stated.objects(term, prop)} - set(labels))
        return labels + aliases

    def aliases(self, term) -> list[str]:
        first = self.label(term)
        return [n for n in self.names(term) if n != first]

    def _known(self, term: URIRef) -> bool:
        """Used anywhere: as a subject, object or predicate, stated or inferred (so rdf:type
        and properties used without being declared resolve too)."""
        g = self.inferred
        return (term, None, None) in g or (None, None, term) in g or (None, term, None) in g

    def resolve(self, name: str) -> URIRef:
        """A prefixed name, a full IRI or a label (any case). Raises ValueError otherwise."""
        text = str(name or "").strip()
        if not text:
            raise ValueError("Give an entity: a prefixed name, a full IRI or a label.")
        if text.startswith(("http://", "https://", "urn:")):
            term = URIRef(text.strip("<>"))
            if self._known(term):
                return term
        elif ":" in text and " " not in text:
            try:
                term = self.stated.namespace_manager.expand_curie(text)
            except ValueError:
                term = None
            if term is not None and self._known(term):
                return term
        wanted = text.lower()
        matches = sorted({s for prop in _NAMING
                          for s, o in self.stated.subject_objects(prop)
                          if isinstance(s, URIRef) and str(o).lower() == wanted}
                         | {s for s in set(self.stated.subjects()) | set(self.stated.objects())
                            if isinstance(s, URIRef) and _local(s).lower() == wanted})
        if len(matches) == 1:
            return matches[0]
        if matches:
            raise ValueError(f"'{text}' matches several entities: "
                             + ", ".join(self.compact(m) for m in matches) + ". Use one of these names.")
        raise ValueError(f"'{text}' not found in the ontology. Try find_entities to search by name.")

    # ------------------------------------------------------------------ the six operations

    def _names(self, terms) -> list[str]:
        return sorted(self.compact(t) for t in terms if isinstance(t, URIRef))

    def _inverse(self, prop: URIRef) -> URIRef | None:
        other = self.stated.value(prop, OWL.inverseOf) or self.stated.value(None, OWL.inverseOf, prop)
        return other if isinstance(other, URIRef) else None

    def _chain(self, prop: URIRef) -> list[URIRef]:
        head = self.stated.value(prop, OWL.propertyChainAxiom)
        return [t for t in Collection(self.stated, head)] if head is not None else []

    def schema(self) -> dict:
        """The ontology's classes and properties, as the file declares them."""
        g = self.stated
        onto = next(iter(g.subjects(RDF.type, OWL.Ontology)), None)
        classes = [{
            "name": self.compact(c), "label": self.label(c),
            "comment": str(g.value(c, RDFS.comment)) if g.value(c, RDFS.comment) else None,
            "superclasses": self._names(g.objects(c, RDFS.subClassOf)),
            "instances": len(set(self.inferred.subjects(RDF.type, c))),
        } for c in sorted(self._classes)]
        properties = []
        for prop in sorted(self._properties):
            types = set(g.objects(prop, RDF.type))
            kind = ("object" if OWL.ObjectProperty in types else "datatype" if OWL.DatatypeProperty in types
                    else "annotation" if OWL.AnnotationProperty in types else "other")
            supers = {o for o in self.inferred.objects(prop, RDFS.subPropertyOf) if o != prop}
            inverse = self._inverse(prop)
            properties.append({
                "name": self.compact(prop), "label": self.label(prop),
                "comment": str(g.value(prop, RDFS.comment)) if g.value(prop, RDFS.comment) else None,
                "kind": kind,
                "domain": self._names(g.objects(prop, RDFS.domain)), "range": self._names(g.objects(prop, RDFS.range)),
                "transitive": OWL.TransitiveProperty in types, "functional": OWL.FunctionalProperty in types,
                "symmetric": OWL.SymmetricProperty in types,
                "inverse": self.compact(inverse) if inverse is not None else None,
                "superproperties": self._names(supers),
                "chain": [self.compact(t) for t in self._chain(prop)],
            })
        used = {str(t) for triple in g for t in triple if isinstance(t, URIRef)}
        prefixes = {prefix: str(ns) for prefix, ns in g.namespace_manager.namespaces()
                    if prefix and any(u.startswith(str(ns)) for u in used)}
        return {
            "ontology": {"iri": str(onto) if onto is not None else None,
                         "label": self.label(onto) if onto is not None else None,
                         "version": str(g.value(onto, OWL.versionInfo)) if onto is not None and g.value(onto, OWL.versionInfo) else None},
            "classes": classes, "properties": properties, "prefixes": prefixes, "ontology_status": dict(self.status),
        }

    def _entities(self) -> set[URIRef]:
        """Individuals (anything typed with a defined class) and the classes themselves."""
        typed = {s for s, o in self.stated.subject_objects(RDF.type) if isinstance(s, URIRef) and o in self._classes}
        return typed | self._classes

    def find(self, text: str, limit: int = 20) -> list[dict]:
        wanted = str(text or "").strip().lower()
        if not 1 <= len(wanted) <= 200:
            raise ValueError("The search text must be 1 to 200 characters.")
        if not 1 <= int(limit) <= 50:
            raise ValueError("limit must be 1 to 50.")
        hits = [e for e in sorted(self._entities())
                if wanted in _local(e).lower() or any(wanted in n.lower() for n in self.names(e))]
        return [{"name": self.compact(e), "label": self.label(e), "aliases": self.aliases(e),
                 "types": self._names(o for o in self.stated.objects(e, RDF.type) if o in self._classes)}
                for e in hits[:int(limit)]]

    def describe(self, name: str) -> dict:
        term = self.resolve(name)
        g, inf = self.stated, self.inferred
        types = [{"type": self.compact(o), "inferred": (term, RDF.type, o) not in g}
                 for o in sorted(inf.objects(term, RDF.type)) if o in self._classes]
        outgoing = [{"property": self.compact(p), "value": self.compact(o), "inferred": (term, p, o) not in g}
                    for p, o in sorted(inf.predicate_objects(term))
                    if p != RDF.type and p not in _NAMING and self.is_reported((term, p, o))]
        incoming = [{"subject": self.compact(s), "property": self.compact(p), "inferred": (s, p, term) not in g}
                    for s, p in sorted(inf.subject_predicates(term))
                    if p != RDF.type and self.is_reported((s, p, term))]
        return {"entity": self.compact(term), "label": self.label(term), "aliases": self.aliases(term),
                "types": types,
                "outgoing": outgoing, "incoming": incoming}

    def query(self, sparql: str, inferred: bool = True) -> dict:
        text = str(sparql or "")
        if not text.strip():
            raise ValueError("Give a SPARQL SELECT or ASK query.")
        if len(text) > MAX_QUERY_CHARS:
            raise ValueError(f"The query is longer than {MAX_QUERY_CHARS} characters.")
        namespaces = dict(self.stated.namespace_manager.namespaces())
        try:
            prepared = prepareQuery(text, initNs=namespaces)
        except Exception as err:
            raise ValueError(f"Only SELECT and ASK queries are allowed, and this one could not be parsed: {err}") from None
        kind = prepared.algebra.name
        if kind not in ("SelectQuery", "AskQuery"):
            raise ValueError("Only SELECT and ASK queries are allowed.")
        if _uses_service(prepared.algebra):
            raise ValueError("SERVICE is not allowed: queries run only against this ontology.")
        graph = self.inferred if inferred else self.stated
        box: dict = {}
        if not self._query_lock.acquire(blocking=False):
            raise ValueError("A previous query is still running. Wait a moment, or ask a more specific question.")

        def run():
            try:
                box["result"] = graph.query(prepared)
                if kind == "SelectQuery":
                    rows = []
                    for row in box["result"]:
                        rows.append(row)
                        if len(rows) > MAX_ROWS:
                            break
                    box["rows"] = rows
            except Exception as err:
                box["error"] = err
            finally:
                self._query_lock.release()

        worker = threading.Thread(target=run, daemon=True)
        worker.start()
        worker.join(QUERY_TIMEOUT_S)
        if worker.is_alive():
            raise ValueError(f"The query took longer than {QUERY_TIMEOUT_S} s. Make it more specific.")
        if "error" in box:
            raise ValueError(f"The query failed: {box['error']}")
        if kind == "AskQuery":
            return {"boolean": bool(box["result"].askAnswer)}
        variables = [str(v) for v in box["result"].vars]
        rows = box["rows"]
        return {"variables": variables,
                "rows": [{v: (self.compact(r[v]) if r[v] is not None else None) for v in variables}
                         for r in rows[:MAX_ROWS]],
                "truncated": len(rows) > MAX_ROWS}

    def _edges(self, node: URIRef):
        """Stated facts linking `node` to another entity, walked either way."""
        for p, o in self.stated.predicate_objects(node):
            if p in self._properties and isinstance(o, URIRef) and p not in (RDF.type,):
                yield (node, p, o, False), o
        for s, p in self.stated.subject_predicates(node):
            if p in self._properties and isinstance(s, URIRef):
                yield (s, p, node, True), s

    def _axioms(self, props: set[URIRef]) -> list[str]:
        """Plain sentences for the property axioms that connect `props`."""
        seen, queue, out = set(), deque(sorted(props)), []
        while queue:
            prop = queue.popleft()
            if prop in seen:
                continue
            seen.add(prop)
            name = self.compact(prop)
            inverse = self._inverse(prop)
            if inverse is not None:
                out.append(f"{name} is the inverse of {self.compact(inverse)}.")
                queue.append(inverse)
            for sup in sorted(self.stated.objects(prop, RDFS.subPropertyOf)):
                if isinstance(sup, URIRef):
                    out.append(f"{name} is a sub-property of {self.compact(sup)}.")
                    queue.append(sup)
            if (prop, RDF.type, OWL.TransitiveProperty) in self.stated:
                out.append(f"{name} is transitive.")
            if (prop, RDF.type, OWL.SymmetricProperty) in self.stated:
                out.append(f"{name} is symmetric: it holds in both directions.")
            for other in set(self.stated.objects(prop, OWL.equivalentProperty)) | set(
                    self.stated.subjects(OWL.equivalentProperty, prop)):
                if isinstance(other, URIRef):
                    out.append(f"{name} is equivalent to {self.compact(other)}.")
                    queue.append(other)
            chain = self._chain(prop)
            if chain:
                out.append(f"{name} is the property chain " + " then ".join(self.compact(c) for c in chain) + ".")
                queue.extend(chain)
        return list(dict.fromkeys(out))

    def _class_axioms(self, entity: URIRef, target: URIRef) -> list[str]:
        """Why `entity` is a `target`: sub-class steps from its stated types, and domains or
        ranges of the properties it takes part in."""
        out, queue, seen = [], deque(self.stated.objects(entity, RDF.type)), set()
        while queue:
            cls = queue.popleft()
            if cls in seen or not isinstance(cls, URIRef):
                continue
            seen.add(cls)
            for sup in self.stated.objects(cls, RDFS.subClassOf):
                if isinstance(sup, URIRef):
                    out.append(f"{self.compact(cls)} is a sub-class of {self.compact(sup)}.")
                    queue.append(sup)
            for eq in self.stated.objects(cls, OWL.equivalentClass):
                if isinstance(eq, URIRef):
                    out.append(f"{self.compact(cls)} is equivalent to {self.compact(eq)}.")
                    queue.append(eq)
        for prop in set(self.stated.predicates(entity)):
            if (prop, RDFS.domain, target) in self.stated:
                out.append(f"Whatever has {self.compact(prop)} is a {self.compact(target)} (its domain).")
        for prop in set(self.stated.predicates(None, entity)):
            if (prop, RDFS.range, target) in self.stated:
                out.append(f"Whatever {self.compact(prop)} points to is a {self.compact(target)} (its range).")
        return list(dict.fromkeys(out))

    def explain(self, subject: str, prop: str, obj: str) -> dict:
        s, p, o = self.resolve(subject), self.resolve(prop), self.resolve(obj)
        if (s, p, o) not in self.inferred:
            return {"holds": False, "inferred": False, "path": [], "axioms": [],
                    "note": "This fact does not hold, stated or inferred."}

        def step(edge):
            a, q, b, reversed_ = edge
            return {"subject": self.compact(a), "property": self.compact(q), "object": self.compact(b),
                    "reversed": reversed_}

        if (s, p, o) in self.stated:
            return {"holds": True, "inferred": False, "path": [step((s, p, o, False))], "axioms": [],
                    "note": "This fact is stated in the file."}
        if p == RDF.type:
            return {"holds": True, "inferred": True, "path": [], "axioms": self._class_axioms(s, o),
                    "note": "Inferred by the reasoner from the class and property axioms below."}
        previous = {s: None}
        queue = deque([(s, 0)])
        while queue:
            node, depth = queue.popleft()
            if node == o or depth >= MAX_PATH:
                continue
            for edge, nxt in sorted(self._edges(node), key=lambda e: (self.compact(e[1]), self.compact(e[0][1]))):
                if nxt not in previous:
                    previous[nxt] = (node, edge)
                    queue.append((nxt, depth + 1))
        path = []
        node = o
        while node in previous and previous[node] is not None:
            node, edge = previous[node]
            path.append(edge)
        path.reverse()
        if not path or (path and path[0][0] != s and path[0][2] != s):
            path = []
        note = ("Inferred by the reasoner from the stated facts and the property axioms below." if path else
                "Inferred by the reasoner, but not from a chain of stated facts between these two; "
                "it follows from the axioms below or from class axioms.")
        return {"holds": True, "inferred": True, "path": [step(e) for e in path],
                "axioms": self._axioms({e[1] for e in path} | {p}), "note": note}

    def validate(self) -> dict:
        typed = set(self.stated.subjects(RDF.type, SH.NodeShape)) | set(self.stated.subjects(RDF.type, SH.PropertyShape))
        targeted = {s for t in _TARGETS for s in self.stated.subjects(t, None)}
        shapes = len(typed | targeted)
        if shapes == 0:
            return {"shapes": 0, "conforms": None, "violations": [], "note": "No SHACL shapes are defined."}
        conforms, results, _text = shacl_validate(self.stated, shacl_graph=self.stated, inference="rdfs")
        violations = []
        for result in results.subjects(RDF.type, SH.ValidationResult):
            focus = results.value(result, SH.focusNode)
            path = results.value(result, SH.resultPath)
            message = results.value(result, SH.resultMessage)
            violations.append({"focus": self.compact(focus) if focus is not None else None,
                               "path": self.compact(path) if isinstance(path, URIRef) else None,
                               "message": str(message) if message is not None else None})
        violations.sort(key=lambda v: (v["focus"] or "", v["path"] or ""))
        return {"shapes": shapes, "conforms": bool(conforms), "violations": violations}

    def is_reported(self, triple) -> bool:
        """Whether a fact is worth showing: one about the ontology's own terms, not
        a reasoner by-product such as `x owl:sameAs x` or `x rdf:type owl:Thing`."""
        s, p, o = triple
        if not isinstance(s, URIRef) or isinstance(o, BNode):
            return False
        if p in (RDFS.label, RDFS.comment):
            return True
        if p == RDF.type:
            return o in self._classes
        return p in self._properties


def _uses_service(node) -> bool:
    """Whether a parsed SPARQL algebra tree contains a SERVICE clause."""
    if getattr(node, "name", None) == "ServiceGraphPattern":
        return True
    if isinstance(node, dict):
        return any(_uses_service(v) for v in node.values())
    if isinstance(node, (list, tuple)):
        return any(_uses_service(v) for v in node)
    return False


def _local(term: URIRef) -> str:
    text = str(term)
    return text.rsplit("#", 1)[-1].rsplit("/", 1)[-1]


def _reason(stated: Graph) -> tuple[Graph, str]:
    """The OWL 2 RL closure of a copy of `stated`, or `stated` itself if reasoning
    takes too long or produces too much."""
    closure = Graph()
    closure.namespace_manager = stated.namespace_manager
    for triple in stated:
        closure.add(triple)
    done = threading.Event()
    failure: list[BaseException] = []
    if not _REASONING.acquire(blocking=False):
        return stated, "none"  # an earlier run that timed out is still going

    def run():
        try:
            owlrl.DeductiveClosure(owlrl.OWLRL_Semantics).expand(closure)
        except BaseException as err:  # reported as "no reasoning"
            failure.append(err)
        finally:
            _REASONING.release()
            done.set()

    threading.Thread(target=run, daemon=True).start()
    if not done.wait(REASON_TIMEOUT_S) or failure or len(closure) > MAX_TRIPLES:
        return stated, "none"
    return closure, "owl2rl"
