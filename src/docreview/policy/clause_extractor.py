"""PolicyLens clause splitter, taught the 'C3.2 - Room rent limit' heading style (SPEC 9).

The base class splits on '1.' or 'Section N' headings, so these clauses would come
out as 'Block 4' and a finding could not cite C3.2. Subclassed, PolicyLens untouched.
"""

from __future__ import annotations

import re

from src.policylens.nlp.extractor import PolicyClauseExtractor

CLAUSE_HEAD = re.compile(r"(?m)^(C\d+\.\d+)\s+-\s+(.+)$")


class SwasthyaClauseExtractor(PolicyClauseExtractor):
    def _split_into_blocks(self, text: str) -> list[str]:
        starts = [m.start() for m in CLAUSE_HEAD.finditer(text)]
        if not starts:
            return super()._split_into_blocks(text)
        # text before the first heading (policy number, insured name) is not a clause
        return [text[s:e] for s, e in zip(starts, starts[1:] + [len(text)])]

    def _detect_clause_ref(self, text: str) -> str | None:
        m = CLAUSE_HEAD.search(text)
        return m.group(1) if m else super()._detect_clause_ref(text)
