"""Score an extractor against the synthetic answer files.

    python -m evals.run_eval --extractor mock
    python -m evals.run_eval --extractor claude --limit 10 --yes   # costs money

The most important number is "unflagged errors": fields that were wrong but
marked high confidence. Those are the ones a tired reviewer might miss, so a
prompt change that raises accuracy but also raises unflagged errors is not an
improvement.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from pharmafax import config
from pharmafax.extract import ExtractionError, get_extractor
from pharmafax.schema import FIELD_NAMES

SCORED_TYPES = {"new_prescription", "refill_authorization_response"}


def norm(value: str | None) -> str:
    """Lenient comparison: case, spaces and punctuation are ignored."""
    if value is None:
        return ""
    return re.sub(r"[^a-z0-9]", "", value.lower())


def run(extractor_name: str, limit: int | None, folder: Path) -> dict:
    extractor = get_extractor(extractor_name)
    answers = sorted((folder / "answers").glob("*.json"))[:limit]
    per_field = defaultdict(lambda: {"right": 0, "wrong": 0, "wrong_but_high_confidence": 0})
    type_right = errors = 0
    examples = []
    started = time.time()
    for answer_path in answers:
        answer = json.loads(answer_path.read_text())
        image = folder / f"{answer_path.stem}.png"
        try:
            result = extractor.extract(image)
        except ExtractionError as exc:
            errors += 1
            examples.append({"file": image.name, "error": str(exc)})
            continue
        type_right += result.document_type == answer["document_type"]
        if answer["document_type"] not in SCORED_TYPES:
            continue
        for name in FIELD_NAMES:
            want, got = answer["fields"][name], result.fields[name]
            if norm(want) == norm(got.value):
                per_field[name]["right"] += 1
            else:
                per_field[name]["wrong"] += 1
                if got.confidence == "high":
                    per_field[name]["wrong_but_high_confidence"] += 1
                if len(examples) < 25:
                    examples.append({"file": image.name, "field": name, "expected": want,
                                     "got": got.value, "confidence": got.confidence})
    total_right = sum(v["right"] for v in per_field.values())
    total = total_right + sum(v["wrong"] for v in per_field.values())
    return {
        "extractor": getattr(extractor, "model", extractor.name),
        "documents": len(answers),
        "extraction_errors": errors,
        "document_type_accuracy": type_right / max(1, len(answers) - errors),
        "field_accuracy": total_right / max(1, total),
        "unflagged_errors": sum(v["wrong_but_high_confidence"] for v in per_field.values()),
        "per_field": dict(per_field),
        "examples": examples,
        "seconds": round(time.time() - started, 1),
    }


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--extractor", default="mock", choices=["mock", "claude"])
    p.add_argument("--limit", type=int, default=None, help="only score the first N documents")
    p.add_argument("--yes", action="store_true", help="confirm you accept API costs (claude only)")
    args = p.parse_args()
    if args.extractor == "claude" and not args.yes:
        sys.exit("This calls the Claude API once per document and costs money. Re-run with --yes "
                 "(start with --limit 5).")
    folder = config.synthetic_dir()
    if not (folder / "answers").exists():
        sys.exit("No synthetic data. Run: python -m pharmafax.synthetic")

    r = run(args.extractor, args.limit, folder)
    print(f"Extractor:              {r['extractor']}")
    print(f"Documents:              {r['documents']}  (extraction errors: {r['extraction_errors']})")
    print(f"Document type accuracy: {r['document_type_accuracy']:.1%}")
    print(f"Field accuracy:         {r['field_accuracy']:.1%}")
    print(f"Unflagged errors:       {r['unflagged_errors']}  (wrong but marked high confidence)")
    print("\nPer field (right / wrong / wrong-but-high-confidence):")
    for name in FIELD_NAMES:
        v = r["per_field"].get(name)
        if v:
            print(f"  {name:28} {v['right']:4} {v['wrong']:4} {v['wrong_but_high_confidence']:4}")

    out_dir = Path(__file__).parent / "results"
    out_dir.mkdir(exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = out_dir / f"{stamp}_{args.extractor}.json"
    out.write_text(json.dumps(r, indent=2))
    print(f"\nFull results: {out}")


if __name__ == "__main__":
    main()
