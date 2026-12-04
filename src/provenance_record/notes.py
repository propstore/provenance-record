"""The physical carrier: a provenance named graph stored as a git note.

The note rides on ``refs/notes/provenance``, keyed by the sha of the object it
describes. The annotated object is never rewritten, so provenance stays out of
that object's identity. Notes are written and read through ``quire.notes``.
"""

from __future__ import annotations

from dulwich.refs import Ref
from dulwich.repo import BaseRepo
from quire.notes import NotesRef, read_git_note, write_git_note

from provenance_record import Provenance, decode_named_graph, encode_named_graph

PROVENANCE_NOTES_REF = Ref(b"refs/notes/provenance")
PROVENANCE_NOTES = NotesRef("refs/notes/provenance")


def _object_sha_bytes(object_sha: bytes | str) -> bytes:
    if isinstance(object_sha, bytes):
        return object_sha
    return object_sha.encode("ascii")


def write_provenance_note(
    repo: BaseRepo,
    object_sha: bytes | str,
    provenance: Provenance,
    *,
    author: bytes,
    committer: bytes | None = None,
    message: bytes = b"Record provenance named graph",
) -> bytes:
    """Attach ``provenance`` to the git object ``object_sha`` as a named-graph note.

    ``author`` (and ``committer``, which defaults to the author) are git identities
    such as ``b"name <email>"``: the program writing the note says who it is.
    Returns the sha of the notes commit.
    """

    return write_git_note(
        repo,
        PROVENANCE_NOTES,
        _object_sha_bytes(object_sha),
        encode_named_graph(provenance),
        author=author,
        committer=author if committer is None else committer,
        message=message,
    )


def read_provenance_note(
    repo: BaseRepo,
    object_sha: bytes | str,
) -> Provenance | None:
    """The provenance attached to ``object_sha``, or ``None`` when it has no note."""

    payload = read_git_note(repo, PROVENANCE_NOTES, _object_sha_bytes(object_sha))
    if payload is None:
        return None
    return decode_named_graph(payload)


__all__ = [
    "PROVENANCE_NOTES",
    "PROVENANCE_NOTES_REF",
    "read_provenance_note",
    "write_provenance_note",
]
