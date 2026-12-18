"""Write full-size PNG previews of generated invoices, a few per severity level.

    python scripts/preview_pages.py --data-dir data/synthetic_hard --docs doc_0022,doc_0079,...
    python scripts/preview_pages.py --data-dir data/synthetic_hard --per-severity 2

Image-only PDFs are rendered at their own scan resolution, so the PNG shows
exactly the pixels Document Intelligence will get. Vector PDFs (severity 0)
are rendered at 150 dpi. Output goes to <data-dir>/preview.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pypdfium2 as pdfium

VECTOR_DPI = 150


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Full-size PNG previews of generated invoices.")
    p.add_argument("--data-dir", type=Path, default=Path("data/synthetic_hard"))
    p.add_argument("--docs", default=None, help="comma list of doc ids, otherwise the first per severity")
    p.add_argument("--per-severity", type=int, default=2)
    args = p.parse_args(argv)
    gt = [json.loads(x) for x in (args.data_dir / "ground_truth.jsonl").read_text(encoding="utf-8").splitlines()]
    by_id = {r["doc_id"]: r for r in gt}
    if args.docs:
        chosen = [by_id[i.strip()] for i in args.docs.split(",")]
    else:
        chosen = []
        for s in sorted({r.get("severity", 0) for r in gt}):
            chosen += [r for r in gt if r.get("severity", 0) == s][: args.per_severity]
    out = args.data_dir / "preview"
    out.mkdir(exist_ok=True)
    for r in chosen:
        dpi = (r.get("degrade_params") or {}).get("dpi", VECTOR_DPI)
        pdf = pdfium.PdfDocument((args.data_dir / r["file"]).read_bytes())
        page = pdf[0]
        name = f"severity{r.get('severity', 0)}_{r['doc_id']}_template{r['template']}.png"
        page.render(scale=dpi / 72).to_pil().save(out / name)
        page.close()
        pdf.close()
        print(f"{out / name}  ({dpi} dpi)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
