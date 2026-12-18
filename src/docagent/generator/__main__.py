"""CLI: python -m docagent.generator --seed 42 --n 100 --out data/synthetic"""

from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path

from docagent.generator.build import stratum
from docagent.generator.write import generate


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="Generate synthetic invoices, ledger and ground truth.")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--n", type=int, default=100, help="number of invoice PDFs (each costs 1 F0 page per eval run)")
    p.add_argument("--out", type=Path, default=Path("data/synthetic"))
    p.add_argument("--fields-only", action="store_true",
                   help="skip PDFs, write ledger and ground truth only (free matcher eval, spec section 9)")
    p.add_argument("--profile", choices=["default", "hard"], default="default",
                   help="hard: severity 0 to 3 scans, templates E and F, label variants, distractors (spec section 8)")
    args = p.parse_args(argv)

    ds = generate(args.seed, args.n, args.out, render=not args.fields_only, profile=args.profile)

    counts = Counter((stratum(d.outcome.decision, d.outcome.reason_codes), d.split) for d in ds.docs)
    names = sorted({k for k, _ in counts})
    what = "ground truth records (fields only, no PDFs)" if args.fields_only else "invoices"
    print(f"Wrote {len(ds.docs)} {what} and {len(ds.ledger)} ledger rows to {args.out}")
    print(f"{'decision:reason':45} {'dev':>4} {'test':>4} {'all':>4}")
    for name in names:
        dev, test = counts[(name, 'dev')], counts[(name, 'test')]
        print(f"{name:45} {dev:4} {test:4} {dev + test:4}")
    dev = sum(v for (_, s), v in counts.items() if s == "dev")
    print(f"{'total':45} {dev:4} {len(ds.docs) - dev:4} {len(ds.docs):4}")
    print(f"foreign {sum(d.fields.currency != 'AUD' for d in ds.docs)}, degraded {sum(d.degraded for d in ds.docs)}")
    if args.profile == "hard":
        sev = Counter(d.severity for d in ds.docs)
        tpl = Counter(d.template for d in ds.docs)
        print("severity " + ", ".join(f"{k}: {sev[k]}" for k in sorted(sev)) + "   templates "
              + ", ".join(f"{k}: {tpl[k]}" for k in sorted(tpl)))


if __name__ == "__main__":
    main()
