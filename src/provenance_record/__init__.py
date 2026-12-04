"""Typed provenance records: where a value came from, and the named graph that carries it.

A :class:`Provenance` records *how* an asserted or measured value came to be: its
typed :class:`ProvenanceStatus` (``measured`` / ``calibrated`` / ``stated`` /
``defaulted`` / ``vacuous``), the :class:`ProvenanceWitness` records that asserted
it, the named graph it is published as, the graphs it was derived from, and the
chain of operations that transformed it. The discipline is honest ignorance over
fabricated confidence: a value says where it came from rather than inventing a
number, and an unknown field is absent, never filled with a made-up default.

Two layers share the one ``Provenance`` spelling:

* The **value object**, a frozen ``msgspec.Struct`` that can nest directly inside
  any msgspec document tree.
* The **named-graph serialization** (Carroll, Bizer, Hayes and Stickler 2005), a
  deterministic JSON-LD ``NamedGraph`` document: :func:`encode_named_graph` and
  :func:`decode_named_graph`. :mod:`provenance_record.notes` stores that payload as
  a git note beside the object it describes, so provenance never changes the
  object's identity.

The semiring provenance algebra (provenance polynomials, why-provenance, nogoods)
is a different thing and lives in the ``provenance-semiring`` package.
"""

from __future__ import annotations

from enum import StrEnum

import msgspec

from provenance_record._jsonld import JSONLD_CONTEXT, URI_SCHEME_PREFIXES

# Composition keeps the *weakest* status visible after fusion: a derived value is
# no more trustworthy than its least-grounded input. Higher rank = less grounded,
# so ``max`` surfaces a ``defaulted`` input rather than laundering it into a
# ``measured``/``calibrated`` result, and a ``vacuous`` input (total ignorance)
# survives composition with anything (Jøsang 2001 on vacuous opinions).
_STATUS_RANK = {
    "stated": 1,
    "measured": 2,
    "calibrated": 3,
    "defaulted": 4,
    "vacuous": 5,
}


class ProvenanceStatus(StrEnum):
    """The typed origin of a value.

    ``MEASURED``: observed or read from a publisher's data. ``STATED``: asserted
    by a document or a person. ``CALIBRATED``: a raw model output mapped onto a
    calibrated scale (Guo et al. 2017). ``DEFAULTED``: a fallback, not an
    observation. ``VACUOUS``: total ignorance, stated honestly (Jøsang 2001),
    never a made-up scalar.
    """

    MEASURED = "measured"
    CALIBRATED = "calibrated"
    STATED = "stated"
    DEFAULTED = "defaulted"
    VACUOUS = "vacuous"


class ProvenanceWitness(
    msgspec.Struct,
    frozen=True,
    forbid_unknown_fields=True,
    omit_defaults=True,
):
    """One witness in a provenance chain.

    ``source_artifact_code`` is the Buneman-style *where* pointer; ``method`` and
    ``asserter`` are the Carroll/SWP-style warrant metadata. ``source_version_id``
    and ``source_content_hash`` pin *which* version of that source was witnessed:
    the where pointer names the source, the hash names its bytes. Both are
    optional because a witness may honestly not know them: an absent hash is
    ``None``, never a fabricated digest.

    ``omit_defaults`` keeps an unknown pin *absent* from the named graph rather
    than serialized as an explicit ``null``: a witness that never knew the source
    version says nothing about it, and payloads written before the pins existed
    stay byte-identical.
    """

    asserter: str
    timestamp: str
    source_artifact_code: str
    method: str
    source_version_id: str | None = None
    source_content_hash: str | None = None


class Provenance(msgspec.Struct, frozen=True, forbid_unknown_fields=True):
    """Typed provenance: a status, its witnesses, lineage, and operation chain.

    ``graph_name`` is the named graph this provenance is published as (Carroll
    2005); ``derived_from`` accumulates the graph names this value was fused from;
    ``operations`` accumulates the deterministic transformations applied (for
    example ``qualia_coercion:telic``), so a derived view can be traced back to its
    source assertion. Provenance never enters the identity of what it describes.
    """

    status: ProvenanceStatus
    witnesses: tuple[ProvenanceWitness, ...] = ()
    graph_name: str | None = None
    derived_from: tuple[str, ...] = ()
    operations: tuple[str, ...] = ()


class _NamedGraphDocument(msgspec.Struct, frozen=True, forbid_unknown_fields=True):
    context: dict[str, str] = msgspec.field(name="@context")
    id: str = msgspec.field(name="@id")
    type: str = msgspec.field(name="@type")
    provenance: Provenance


def _dedupe_preserve_order(values: list[str]) -> tuple[str, ...]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value in seen:
            continue
        seen.add(value)
        result.append(value)
    return tuple(result)


def _dedupe_sorted(values: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(sorted(set(values)))


def _witness_key(witness: ProvenanceWitness) -> tuple[str, str, str, str, str, str]:
    # Two witnesses that name the same source at different versions are distinct
    # witnesses, so the pinning fields are part of the dedupe key.
    return (
        witness.asserter,
        witness.method,
        witness.source_artifact_code,
        witness.timestamp,
        witness.source_version_id or "",
        witness.source_content_hash or "",
    )


def _canonical_witnesses(
    witnesses: tuple[ProvenanceWitness, ...],
) -> tuple[ProvenanceWitness, ...]:
    by_key = {_witness_key(witness): witness for witness in witnesses}
    return tuple(by_key[key] for key in sorted(by_key))


def _require_graph_name(value: str | None) -> str:
    graph_name = "" if value is None else value.strip()
    if graph_name == "":
        raise ValueError("provenance graph_name must be explicit")
    if not graph_name.startswith(URI_SCHEME_PREFIXES):
        raise ValueError("provenance graph_name must be a URI")
    return graph_name


def _canonical_provenance(
    provenance: Provenance,
    *,
    require_graph_name: bool,
) -> Provenance:
    graph_name = (
        _require_graph_name(provenance.graph_name)
        if require_graph_name
        else provenance.graph_name
    )
    return Provenance(
        status=provenance.status,
        witnesses=_canonical_witnesses(provenance.witnesses),
        graph_name=graph_name,
        # Derived source pointers are a set; causal operation chains are not.
        derived_from=_dedupe_sorted(provenance.derived_from),
        operations=_dedupe_preserve_order(list(provenance.operations)),
    )


def compose_provenance(*records: Provenance, operation: str) -> Provenance:
    """Compose provenance for a value derived from ``records`` by ``operation``.

    Witnesses compose by set union with a deterministic order (Buneman-style). The
    resulting status is the weakest status present, so a defaulted input stays
    visible after fusion instead of being laundered into a measured or calibrated
    result. Operations keep their first-observed causal order across the input
    chains, then ``operation`` is appended; each operation appears once, at its
    first position, so an operation already in an input's chain is not repeated
    (this is what makes composition associative). Each input's ``graph_name`` and
    ``derived_from`` become the result's ``derived_from``; the result itself has
    no graph name until one is given.
    """

    if not records:
        raise ValueError("compose_provenance requires at least one record")

    status = max(records, key=lambda item: _STATUS_RANK[item.status.value]).status
    witnesses: list[ProvenanceWitness] = []
    witness_keys: set[tuple[str, str, str, str, str, str]] = set()
    derived_from: list[str] = []
    operations: list[str] = []

    for record in records:
        if record.graph_name is not None:
            derived_from.append(record.graph_name)
        derived_from.extend(record.derived_from)
        operations.extend(record.operations)
        for witness in record.witnesses:
            key = _witness_key(witness)
            if key in witness_keys:
                continue
            witness_keys.add(key)
            witnesses.append(witness)

    operations.append(operation)
    return _canonical_provenance(
        Provenance(
            status=status,
            witnesses=tuple(witnesses),
            derived_from=_dedupe_preserve_order(derived_from),
            operations=_dedupe_preserve_order(operations),
        ),
        require_graph_name=False,
    )


def encode_named_graph(provenance: Provenance) -> bytes:
    """Serialize provenance as a deterministic JSON-LD named graph.

    The provenance must name its graph with a URI (``urn:``, ``ni://``, ``http://``
    or ``https://``). Witnesses and derived graph names are written as sorted sets;
    operations keep their order. Equal provenance gives byte-identical payloads.
    """

    canonical = _canonical_provenance(provenance, require_graph_name=True)
    graph_id = _require_graph_name(canonical.graph_name)
    document = _NamedGraphDocument(
        context=JSONLD_CONTEXT,
        id=graph_id,
        type="NamedGraph",
        provenance=canonical,
    )
    return msgspec.json.encode(document)


def decode_named_graph(payload: bytes) -> Provenance:
    """Decode a JSON-LD named graph payload written by :func:`encode_named_graph`."""

    document = msgspec.json.decode(payload, type=_NamedGraphDocument, strict=True)
    if document.type != "NamedGraph":
        raise ValueError(f"Unsupported provenance graph type: {document.type!r}")
    provenance = document.provenance
    graph_id = _require_graph_name(document.id)
    if provenance.graph_name is not None and provenance.graph_name != graph_id:
        raise ValueError("provenance graph_name must match named graph id")
    return _canonical_provenance(
        Provenance(
            status=provenance.status,
            witnesses=provenance.witnesses,
            graph_name=graph_id,
            derived_from=provenance.derived_from,
            operations=provenance.operations,
        ),
        require_graph_name=True,
    )


__all__ = [
    "JSONLD_CONTEXT",
    "URI_SCHEME_PREFIXES",
    "Provenance",
    "ProvenanceStatus",
    "ProvenanceWitness",
    "compose_provenance",
    "decode_named_graph",
    "encode_named_graph",
]
