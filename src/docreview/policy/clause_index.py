"""Clause index: clause_id -> Clause. The rules and the clause quote check read this.

A plain dict, not the PolicyLens graph: the rules need lookup by id only, and the
graph loader needs structlog, which is not a prototype dependency (SPEC 9).
"""

from __future__ import annotations

from src.docreview.policy.clause_extractor import CLAUSE_HEAD, SwasthyaClauseExtractor
from src.docreview.schemas import Clause

ClauseIndex = dict[str, Clause]


def from_key(key: dict) -> ClauseIndex:
    """Prototype source: answer_key.json["policy_clauses"]."""
    return {c["id"]: Clause(**c) for c in key["policy_clauses"]}


def to_text(index: ClauseIndex) -> str:
    """Render as the policy sheet prints it: 'C3.2 - Room rent limit' then the clause text."""
    return "".join(f"{c.id} - {c.title}\n{c.text}\n\n" for c in index.values())


def from_text(text: str, policy_id: str = "demo-policy") -> ClauseIndex:
    """Split policy text with the PolicyLens extractor. Blocks without a C-style id are skipped."""
    index: ClauseIndex = {}
    for block in SwasthyaClauseExtractor().extract(text, policy_id):
        m = CLAUSE_HEAD.match(block.raw_text)
        if not m:
            continue
        if m[1] in index:
            raise ValueError(f"clause {m[1]} appears twice in the policy text")
        index[m[1]] = Clause(id=m[1], title=m[2].strip(), text=block.raw_text[m.end():].strip())
    return index
