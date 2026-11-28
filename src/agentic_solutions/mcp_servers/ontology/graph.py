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
from pathlib import Path

import owlrl
from rdflib import OWL, RDF, RDFS, BNode, Graph, Literal, URIRef
from rdflib.namespace import SH, XSD

REASON_TIMEOUT_S = 30
MAX_TRIPLES = 2_000_000
_STANDARD = tuple(str(ns) for ns in (RDF, RDFS, OWL, XSD, SH))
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
        self.status = {"file": self.path.name, "loaded_at": None, "stated_triples": 0, "inferred_triples": 0,
                       "error": None, "reasoning": "none"}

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
        used = {p for p in stated.predicates() if isinstance(p, URIRef) and not str(p).startswith(_STANDARD)}
        self._properties = declared | used
        self._loaded = True
        self.status.update(loaded_at=time.strftime("%Y-%m-%dT%H:%M:%S"), stated_triples=len(stated),
                           inferred_triples=len(inferred), error=None, reasoning=reasoning)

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
        value = self.stated.value(term, RDFS.label)
        return str(value) if value is not None else None

    def _known(self, term: URIRef) -> bool:
        return (term, None, None) in self.stated or (None, None, term) in self.stated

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
        matches = sorted({s for s, o in self.stated.subject_objects(RDFS.label)
                          if isinstance(s, URIRef) and str(o).lower() == wanted}
                         | {s for s in set(self.stated.subjects()) | set(self.stated.objects())
                            if isinstance(s, URIRef) and _local(s).lower() == wanted})
        if len(matches) == 1:
            return matches[0]
        if matches:
            raise ValueError(f"'{text}' matches several entities: "
                             + ", ".join(self.compact(m) for m in matches) + ". Use one of these names.")
        raise ValueError(f"'{text}' not found in the ontology. Try find_entities to search by name.")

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

    def run():
        try:
            owlrl.DeductiveClosure(owlrl.OWLRL_Semantics).expand(closure)
        except BaseException as err:  # reported as "no reasoning"
            failure.append(err)
        finally:
            done.set()

    threading.Thread(target=run, daemon=True).start()
    if not done.wait(REASON_TIMEOUT_S) or failure or len(closure) > MAX_TRIPLES:
        return stated, "none"
    return closure, "owl2rl"
