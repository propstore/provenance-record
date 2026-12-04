# provenance-record

Typed provenance records for Python: where a value came from, who asserted it,
what it was derived from and what was done to it. A record has a deterministic
JSON-LD named-graph form, and it can be stored as a git note beside the object
it describes.

The discipline is honest ignorance over fabricated confidence. A value says where
it came from rather than inventing a number, an unknown field is absent rather
than defaulted, and composing provenance never hides a weak input.

```python
from provenance_record import (
    Provenance,
    ProvenanceStatus,
    ProvenanceWitness,
    compose_provenance,
    decode_named_graph,
    encode_named_graph,
)

reading = Provenance(
    status=ProvenanceStatus.MEASURED,
    witnesses=(
        ProvenanceWitness(
            asserter="Federal Reserve Bank of St. Louis",
            timestamp="2026-12-02T17:40:00Z",
            source_artifact_code="fred:DGS10",
            method="fred",
            source_content_hash="sha256:...",
        ),
    ),
    graph_name="urn:example:reading:fred:DGS10:2026-12-01",
)
fallback = Provenance(status=ProvenanceStatus.DEFAULTED, graph_name="urn:example:default")

derived = compose_provenance(reading, fallback, operation="difference")
assert derived.status is ProvenanceStatus.DEFAULTED   # the weakest input stays visible
assert derived.derived_from == ("urn:example:default", "urn:example:reading:fred:DGS10:2026-12-01")
assert derived.operations == ("difference",)

payload = encode_named_graph(reading)               # deterministic bytes
assert decode_named_graph(payload) == reading
```

## The record

| Type | What it says |
| --- | --- |
| `ProvenanceStatus` | How the value came to be: `measured`, `stated`, `calibrated`, `defaulted` or `vacuous`. |
| `ProvenanceWitness` | One witness: the `asserter`, the `timestamp`, the `source_artifact_code` it points at (the *where*), the `method`, and optionally the `source_version_id` and `source_content_hash` that pin which bytes were read. |
| `Provenance` | A status, its witnesses, the `graph_name` it is published as, the graphs it was `derived_from`, and the `operations` applied in order. |

All three are frozen `msgspec.Struct` values, so they nest inside any msgspec
document tree and encode with msgspec directly. An unknown witness pin is left
out of the encoded form, not written as `null`.

## Composition

`compose_provenance(*records, operation=...)` gives the provenance of a value
derived from several inputs:

- The status is the **weakest** present, ranked `stated` < `measured` <
  `calibrated` < `defaulted` < `vacuous`. A defaulted or vacuous input is never
  laundered into a measured result.
- Witnesses are the set union, in a deterministic order.
- Each input's `graph_name` and `derived_from` become the result's `derived_from`.
- Operations keep their first-observed causal order, then `operation` is appended.
  Each operation appears once, at its first position: an operation already in an
  input's chain is not repeated.

Composition is associative in status, witnesses, lineage and operations; the
property tests check this.

## Named graphs

`encode_named_graph` writes a JSON-LD `NamedGraph` document (Carroll, Bizer, Hayes
and Stickler 2005) whose `@id` is the record's `graph_name`, which must be a URI
(`urn:`, `ni://`, `http://` or `https://`). Witnesses and derived graph names are
written as sorted sets and operations in order, so equal provenance gives equal
bytes. `decode_named_graph` reads it back and refuses a payload whose graph id
and graph name disagree.

## Git notes

`provenance_record.notes` stores the named graph as a git note on
`refs/notes/provenance`, keyed by the sha of the described object, through
[quire](https://github.com/propstore/quire):

```python
from dulwich.repo import MemoryRepo
from provenance_record.notes import read_provenance_note, write_provenance_note

write_provenance_note(repo, blob.id, reading, author=b"my-tool <tool@example.com>")
assert read_provenance_note(repo, blob.id) == reading
```

The described object is never rewritten, so provenance never changes its identity.

## Related packages

- [provenance-semiring](https://github.com/propstore/provenance-semiring): the
  semiring provenance algebra (provenance polynomials, why-provenance, nogoods).
  It answers *which facts a result rests on*; this package records *where each
  fact came from*.
- [propstore](https://github.com/propstore/propstore) and econtop use these records.

## Development

```
uv sync
uv run --frozen pytest
uv run --frozen pyright
```

The tests include Hypothesis property tests (`-m property`).

## License

MIT
