"""Property tests over arbitrary provenance records."""

from __future__ import annotations

import json

import pytest
from dulwich.objects import Blob
from dulwich.repo import MemoryRepo
from hypothesis import given, settings
from hypothesis import strategies as st

from provenance_record import (
    Provenance,
    ProvenanceStatus,
    ProvenanceWitness,
    compose_provenance,
    decode_named_graph,
    encode_named_graph,
)
from provenance_record.notes import read_provenance_note, write_provenance_note

RANK = ["stated", "measured", "calibrated", "defaulted", "vacuous"]

texts = st.text(min_size=1, max_size=12)
def _urn(tail: str) -> str:
    return f"urn:test:{tail}"


uris = st.builds(_urn, st.text(alphabet="abcdefghij0123456789:-", min_size=1, max_size=12))

witnesses = st.builds(
    ProvenanceWitness,
    asserter=texts,
    timestamp=texts,
    source_artifact_code=texts,
    method=texts,
    source_version_id=st.none() | texts,
    source_content_hash=st.none() | texts,
)


@st.composite
def records(draw: st.DrawFn, named: bool = False) -> Provenance:
    return Provenance(
        status=draw(st.sampled_from(tuple(ProvenanceStatus))),
        witnesses=tuple(draw(st.lists(witnesses, max_size=4))),
        graph_name=draw(uris) if named else draw(st.none() | uris),
        derived_from=tuple(draw(st.lists(uris, max_size=4))),
        operations=tuple(draw(st.lists(texts, max_size=4))),
    )


@pytest.mark.property
@given(records(named=True))
def test_named_graph_round_trip_is_a_fixed_point(record: Provenance) -> None:
    once = encode_named_graph(record)
    decoded = decode_named_graph(once)
    assert encode_named_graph(decoded) == once
    assert decoded.status == record.status
    assert set(decoded.witnesses) == set(record.witnesses)
    assert set(decoded.derived_from) == set(record.derived_from)
    assert decoded.graph_name == record.graph_name


@pytest.mark.property
@given(records(named=True))
def test_an_unknown_pin_is_absent_not_null(record: Provenance) -> None:
    for witness in json.loads(encode_named_graph(record))["provenance"]["witnesses"]:
        assert None not in witness.values()


@pytest.mark.property
@given(st.lists(records(), min_size=1, max_size=4), texts)
def test_composition_keeps_the_weakest_status(inputs: list[Provenance], operation: str) -> None:
    composed = compose_provenance(*inputs, operation=operation)
    assert composed.status.value == max((item.status.value for item in inputs), key=RANK.index)


@pytest.mark.property
@given(st.lists(records(), min_size=1, max_size=4), texts)
def test_composition_keeps_every_witness_and_lineage(inputs: list[Provenance], operation: str) -> None:
    composed = compose_provenance(*inputs, operation=operation)
    assert set(composed.witnesses) == {witness for item in inputs for witness in item.witnesses}
    expected = {name for item in inputs for name in item.derived_from} | {
        item.graph_name for item in inputs if item.graph_name is not None
    }
    assert set(composed.derived_from) == expected
    chained = [name for item in inputs for name in item.operations] + [operation]
    assert composed.operations == tuple(dict.fromkeys(chained))
    assert composed.graph_name is None


@pytest.mark.property
@given(records(), texts)
def test_composing_one_record_changes_only_the_operation_chain(record: Provenance, operation: str) -> None:
    composed = compose_provenance(record, operation=operation)
    assert composed.status == record.status
    assert set(composed.witnesses) == set(record.witnesses)
    assert operation in composed.operations


@pytest.mark.property
@given(records(named=True), st.binary(min_size=1, max_size=32))
@settings(deadline=None, max_examples=25)
def test_a_note_reads_back_what_was_written(record: Provenance, content: bytes) -> None:
    repo = MemoryRepo()
    blob = Blob.from_string(content)
    repo.object_store.add_object(blob)
    write_provenance_note(repo, blob.id, record, author=b"tests <tests@example.com>")
    stored = read_provenance_note(repo, blob.id)
    assert stored == decode_named_graph(encode_named_graph(record))
    assert repo.get_object(blob.id).as_raw_string() == content


def test_a_missing_note_is_none() -> None:
    repo = MemoryRepo()
    blob = Blob.from_string(b"no note")
    repo.object_store.add_object(blob)
    assert read_provenance_note(repo, blob.id) is None


def test_compose_needs_a_record() -> None:
    with pytest.raises(ValueError, match="at least one record"):
        compose_provenance(operation="nothing")


def test_the_readme_example_holds() -> None:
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
    assert derived.status is ProvenanceStatus.DEFAULTED
    assert derived.derived_from == ("urn:example:default", "urn:example:reading:fred:DGS10:2026-12-01")
    assert derived.operations == ("difference",)
    assert decode_named_graph(encode_named_graph(reading)) == reading
