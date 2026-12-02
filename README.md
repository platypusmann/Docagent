# docagent

An agentic workflow on Azure that checks supplier invoices against an accounts payable ledger. It reads each invoice, checks the fields against the matching ledger record, flags mismatches with a reason, and sends anything it is not sure about to a human reviewer instead of guessing. Every task runs under a hard per-task cost cap, and every decision is meant to land in an audit trail that can be checked later. All data in this repo is synthetic.

## Pipeline

This is the target design from the spec (docs/spec.md, section 6). The status list below shows which parts exist today.

```mermaid
flowchart TD
    A[Invoice PDF] --> B[Document Intelligence<br/>prebuilt-invoice]
    B --> C[Tier 1 model<br/>normalises header fields]
    C --> D{Validate in code<br/>strict parse, required fields,<br/>6 internal checks,<br/>DI confidence 0.90 or above}
    D -- pass --> M[Ledger matching<br/>deterministic rules]
    D -- fail --> E[Tier 2 model<br/>with page image and failure reasons]
    E --> F{Validate again}
    F -- pass --> M
    F -- fail --> H[Human review<br/>with reason codes]
    M --> R{Decision}
    R --> R1[match]
    R --> R2[mismatch]
    R --> R3[human_review]
    G[[Cost cap check<br/>before every costed call]] -.-> B
    G -.-> C
    G -.-> E
    G -. next call unaffordable .-> H
```

## Design principles

- Models only extract. They turn what Document Intelligence read into a fixed schema and never decide whether an invoice is right.
- Every decision comes from deterministic rules in code and carries one or more reason codes, so any outcome can be traced to a specific rule.
- Each task has a hard cost cap. Before any costed call, the worst case cost (including the full output token cap, since reasoning tokens are billed inside it) is checked against what is left.
- When the system is not confident, it abstains and sends the case to a human. It does not guess.
- The audit log is append-only and hash chained, so any edit to a past entry is detectable.

## Status

- [x] Azure setup and smoke test
- [x] Locked spec (docs/spec.md)
- [x] Synthetic data generator: invoices, ledger with planted problems, ground truth labels, reference rules
- [ ] Extraction (in progress: built and unit tested with mocks, first sample run done, not yet evaluated)
- [x] Ledger matcher (built, tested for exact agreement with the reference rules)
- [x] Cost cap (per-document guard built and tested)
- [x] Audit log (hash-chained, with anchors and a verifier, see docs/audit-log.md)
- [x] Human review queue (append-only queue cross-checked against the audit log, see docs/review-queue.md)
- [x] Eval harness (collect once, replay offline, see docs/evaluation.md. Smoke tested on 3 dev documents, full collection pending)
- [ ] Client brief

## How to run

Commands are for Git Bash on Windows. Python 3.11 or later.

```bash
python -m venv .venv
source .venv/Scripts/activate
pip install -r requirements.txt
pip install -e .
```

Generate synthetic data. The same seed always gives byte-identical output.

```bash
# 100 invoice PDFs, ledger and ground truth
python -m docagent.generator --seed 42 --n 100 --out data/synthetic

# ledger and ground truth only, no PDFs, for the free matcher eval
python -m docagent.generator --seed 42 --n 1000 --out data/synthetic_n1000 --fields-only
```

Run the tests. They are fully offline and make no Azure calls.

```bash
python -m pytest -q
```

### Azure access

Code authenticates with DefaultAzureCredential through the Azure CLI. There are no keys in code or config.

```bash
cp .env.example .env    # then fill in your own endpoints and deployment names
az login --tenant <your-tenant-id>
```

Your account needs data plane roles on your own resources: Cognitive Services OpenAI User for the models and Cognitive Services User for Document Intelligence.

The extraction sample makes real Document Intelligence and model calls. Each document uses one Document Intelligence page. Results are cached under data/cache/, so reruns of the same PDF do not call Document Intelligence again.

```bash
python scripts/extract_sample.py --limit 3
```

## Results

To be filled in after the eval.
