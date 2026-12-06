"""Score the pipeline against answer_key.json (SPEC 10.1).

    python scoring/score.py --model qwen3-vl:4b-instruct --variant both

Each claim runs through the real pipeline (pipeline.process_claim_file) in a throwaway
in-memory database, so the numbers are what the review screen would show.
The policy page is read too: it is the only page with the policy inception date.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # run as a script from the repo root

from src.docreview import db, pipeline  # noqa: E402
from src.docreview.policy import clause_index  # noqa: E402

DOC_FILES = [("hospital_bill", "bill_{v}.png"), ("discharge_summary", "discharge_summary_{v}.png"),
             ("policy_clauses", "policy_clauses_clean.png")]
BARS = {"field_accuracy": 0.90, "claim3_false_alarms": 0, "flag_recall": 1.0}  # AT-12, clean set, proposed


def same(got: str | None, want) -> bool:
    """Numbers compare as numbers ('34 years' == 34, '121900.00' == 121900); text ignores case and spacing."""
    if got is None:
        return False
    if isinstance(want, (int, float)) and not isinstance(want, bool):
        m = re.search(r"\d[\d,]*(?:\.\d+)?", got)
        return bool(m) and abs(float(m[0].replace(",", "")) - want) < 0.005
    def norm(s):
        return re.sub(r"\s+", " ", str(s)).strip().casefold().rstrip(".")
    return norm(got) == norm(want)


def score_claim(reader, claim: dict, root: Path, variant: str, clauses, fuzzy_threshold: float = 0.90) -> dict:
    conn = db.connect(":memory:")
    folder = root / claim["documents"]["hospital_bill"]["clean"].split("/")[0]
    docs = [(n.format(v=variant), str(folder / n.format(v=variant)), t, variant) for t, n in DOC_FILES]
    cid = pipeline.create_claim_file(conn, "demo-policy", claim["claim_id"], docs)
    pipeline.process_claim_file(conn, cid, reader, clauses, fuzzy_threshold)
    status, error = conn.execute("SELECT status, error_code FROM claim_file WHERE id = ?", (cid,)).fetchone()

    pages = conn.execute("SELECT p.id, p.doc_class, p.seconds, d.doc_type FROM page p "
                         "JOIN document d ON d.id = p.document_id").fetchall()
    rows = conn.execute("SELECT name, value, quote_status FROM extracted_field ORDER BY rowid").fetchall()
    seen_by_rules = pipeline.claim_facts(conn, cid).fields
    fields = {}
    for name, want in ((n, f["value"]) for n, f in claim["fields"].items()):
        got = [r for r in rows if r["name"] == name]
        usable = [r for r in got if r["quote_status"] != "could_not_verify"]
        fields[name] = {
            "usable_correct": same(seen_by_rules.get(name), want),
            "any_correct": any(same(r["value"], want) for r in got),
            "returned": len(got),
            "verified_but_wrong": sum(not same(r["value"], want) for r in usable),
        }
    items = conn.execute("SELECT description, amount, quote_status FROM line_item ORDER BY rowid").fetchall()
    key_items = claim["bill_line_items"]
    item_hits = []
    for it in key_items:
        m = next((x for x in items if same(x["description"], it["description"])), None)
        item_hits.append({"correct": bool(m) and abs(m["amount"] - it["amount"]) < 0.5,
                          "usable": bool(m) and m["quote_status"] != "could_not_verify"})
    findings = conn.execute("SELECT clause_id, shown FROM finding").fetchall()
    shown = {f["clause_id"] for f in findings if f["shown"]}
    expected = {f["clause_id"] for f in claim["expected_flags"]}
    conn.close()
    return {
        "claim_id": claim["claim_id"], "variant": variant, "status": status, "error_code": error,
        "pages": [{"doc_type": p["doc_type"], "doc_class": p["doc_class"], "seconds": round(p["seconds"] or 0, 1)}
                  for p in pages],
        "fields": fields,
        "line_items": {"key": len(key_items), "correct": sum(h["correct"] for h in item_hits),
                       "usable": sum(h["usable"] for h in item_hits), "returned": len(items),
                       "sum_matches_subtotal": abs(sum(x["amount"] for x in items)
                                                   - sum(it["amount"] for it in key_items)) < 0.5},
        "flags": {"expected": sorted(expected), "shown": sorted(shown),
                  "could_not_verify": sorted(f["clause_id"] for f in findings if not f["shown"]),
                  "true_pos": len(shown & expected), "false_pos": len(shown - expected),
                  "missed": sorted(expected - shown)},
    }


def summarise(results: list[dict]) -> dict:
    n_fields = sum(len(r["fields"]) for r in results)
    fields = [f for r in results for f in r["fields"].values()]
    usable = sum(f["usable_correct"] for f in fields)
    tp = sum(r["flags"]["true_pos"] for r in results)
    fp = sum(r["flags"]["false_pos"] for r in results)
    expected = sum(len(r["flags"]["expected"]) for r in results)
    secs = [p["seconds"] for r in results for p in r["pages"]]
    per_field = {name: sum(r["fields"][name]["usable_correct"] for r in results) for name in results[0]["fields"]}
    return {
        "claims_ready": sum(r["status"] == "ready" for r in results), "claims": len(results),
        "field_accuracy": usable / n_fields if n_fields else 0,
        "field_any_correct": sum(f["any_correct"] for f in fields) / n_fields if n_fields else 0,
        "fields_verified_but_wrong": sum(f["verified_but_wrong"] for f in fields),
        "per_field_correct": per_field,
        "line_items_correct": sum(r["line_items"]["correct"] for r in results),
        "line_items_usable": sum(r["line_items"]["usable"] for r in results),
        "line_items_key": sum(r["line_items"]["key"] for r in results),
        "flag_precision": tp / (tp + fp) if tp + fp else 1.0,
        "flag_recall": tp / expected if expected else 1.0,
        "claim3_false_alarms": sum(r["flags"]["false_pos"] for r in results if r["claim_id"].endswith("0003")),
        "seconds_per_page": round(sum(secs) / len(secs), 1) if secs else None,
        "pages": len(secs),
    }


def to_markdown(model: str, by_variant: dict[str, dict], results: list[dict], peak_vram: int | None) -> str:
    lines = [f"### {model}", "", "| Metric | " + " | ".join(by_variant) + " |",
             "|---|" + "---|" * len(by_variant)]
    def row(label, fmt):
        lines.append(f"| {label} | " + " | ".join(fmt(s) for s in by_variant.values()) + " |")
    row("Claims ready", lambda s: f"{s['claims_ready']}/{s['claims']}")
    row("Field accuracy (usable value correct)", lambda s: f"{s['field_accuracy']:.0%}")
    row("Field returned correctly anywhere", lambda s: f"{s['field_any_correct']:.0%}")
    row("Quote verified but value wrong", lambda s: str(s["fields_verified_but_wrong"]))
    row("Line items correct / usable / key", lambda s: f"{s['line_items_correct']} / {s['line_items_usable']} / {s['line_items_key']}")
    row("Flag recall", lambda s: f"{s['flag_recall']:.0%}")
    row("Flag precision", lambda s: f"{s['flag_precision']:.0%}")
    row("Claim 3 false alarms", lambda s: str(s["claim3_false_alarms"]))
    row("Seconds per page", lambda s: str(s["seconds_per_page"]))
    lines += ["", f"Peak GPU memory: {peak_vram} MiB" if peak_vram else "Peak GPU memory: not measured", ""]
    lines += ["| Claim | Variant | Expected | Shown | Could not verify | Missed |", "|---|---|---|---|---|---|"]
    for r in results:
        f = r["flags"]
        lines.append(f"| {r['claim_id']} | {r['variant']} | {', '.join(f['expected']) or '-'} | "
                     f"{', '.join(f['shown']) or '-'} | {', '.join(f['could_not_verify']) or '-'} | "
                     f"{', '.join(f['missed']) or '-'} |")
    if "clean" in by_variant:  # AT-12 proposed bars apply to the clean set only
        s = by_variant["clean"]
        checks = [("field accuracy >= 90%", s["field_accuracy"] >= BARS["field_accuracy"]),
                  ("claim 3 false alarms = 0", s["claim3_false_alarms"] == BARS["claim3_false_alarms"]),
                  ("flag recall 4/4", s["flag_recall"] >= BARS["flag_recall"])]
        lines += ["", "AT-12 (clean, proposed bars): " + "; ".join(f"{n}: {'pass' if ok else 'FAIL'}" for n, ok in checks)]
    return "\n".join(lines) + "\n"


class VramSampler:
    """Peak GPU memory via nvidia-smi every 2 s. None if nvidia-smi is missing."""
    def __init__(self):
        self.peak, self._stop = None, threading.Event()

    def __enter__(self):
        threading.Thread(target=self._run, daemon=True).start()
        return self

    def __exit__(self, *exc):
        self._stop.set()

    def _run(self):
        while not self._stop.is_set():
            try:
                out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                                     capture_output=True, text=True, timeout=10).stdout
                self.peak = max(self.peak or 0, int(out.split()[0]))
            except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
                return
            self._stop.wait(2)


def main() -> None:
    from src.docreview.config import Settings
    from src.docreview.reader.page_reader import PageReader

    s = Settings()
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--key", default="synthetic_claims/answer_key.json")
    ap.add_argument("--root", default="synthetic_claims")
    ap.add_argument("--model", default=s.model)
    ap.add_argument("--variant", choices=["clean", "messy", "both"], default="both")
    ap.add_argument("--out", default="scoring/results")
    args = ap.parse_args()

    key = json.loads(Path(args.key).read_text(encoding="utf-8"))
    clauses = clause_index.from_key(key)
    reader = PageReader(model=args.model, fallback_model=None, url=s.ollama_url, num_ctx=s.num_ctx,
                        timeout_s=s.timeout_s, max_side=s.max_image_side)  # no fallback: score one model
    variants = ["clean", "messy"] if args.variant == "both" else [args.variant]
    results, start = [], time.time()
    with VramSampler() as vram:
        for v in variants:
            for claim in key["claims"]:
                r = score_claim(reader, claim, Path(args.root), v, clauses, s.fuzzy_threshold)
                print(f"{claim['claim_id']} {v}: {r['status']} shown={r['flags']['shown']} "
                      f"({time.time() - start:.0f} s elapsed)", flush=True)
                results.append(r)
    by_variant = {v: summarise([r for r in results if r["variant"] == v]) for v in variants}
    md = to_markdown(args.model, by_variant, results, vram.peak)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    stem = f"{re.sub(r'[^A-Za-z0-9.-]', '_', args.model)}_{args.variant}_{dt.datetime.now():%Y%m%d_%H%M%S}"
    (out / f"{stem}.json").write_text(json.dumps({"model": args.model, "peak_vram_mib": vram.peak,
                                                  "summary": by_variant, "claims": results}, indent=1),
                                      encoding="utf-8")
    (out / f"{stem}.md").write_text(md, encoding="utf-8")
    print()
    print(md)
    print(f"wrote {out / stem}.json and .md")


if __name__ == "__main__":
    main()
