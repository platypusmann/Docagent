"""End-to-end evaluation over a collection, by offline replay (spec section 9, mode 2).

    python -m docagent.evaluate --collection data/cache/collections/main --data-dir data/synthetic --split dev

Every policy and cap is a replay of the same recorded outputs, so it is free
and deterministic. Writes summary.md, summary.json and per_doc.jsonl to
data/cache/eval/<name>/.

Test split discipline: --split test needs --final, a new empty output folder
and no earlier final run for that collection
(results/test_final/<collection_id>/.test_evaluated.json). Each collection gets
its own single final run. Policies and caps for the final run come from
configs/final_eval.json, not the command line. --split all is refused.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import statistics
import subprocess
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Iterable

from docagent.extraction import config
from docagent.extraction.pipeline import di_header, parse_date, parse_money
from docagent.extraction.providers import di_from_record
from docagent.hashing import hash_obj, sha256_hex
from docagent.matcher import PENDING_DETAIL
from docagent.reference_rules import HUMAN_REVIEW, MATCH, MISMATCH, REASON_CODES, RUNTIME_ONLY_CODES, \
    normalise_invoice_number
from docagent.replay import POLICIES, Collection, ReplayRun, make_policy, run_replay
from docagent.runner import ROOT

HEADER_FIELDS = ("vendor_name", "abn", "invoice_number", "invoice_date", "due_date", "currency",
                 "subtotal", "gst", "total", "po_number")
MONEY = {"subtotal", "gst", "total"}
DATES = {"invoice_date", "due_date"}
DECISIONS = (MATCH, MISMATCH, HUMAN_REVIEW)
CONF_BINS = ((0.0, 0.70, "under 0.70"), (0.70, 0.80, "0.70 to 0.80"), (0.80, 0.90, "0.80 to 0.90"),
             (0.90, 0.95, "0.90 to 0.95"), (0.95, 1.01, "0.95 and above"))
SMALL = 10
EVAL_ROOT = Path("data/cache/eval")
FINAL_ROOT = Path("results/test_final")
MARKER_NAME = ".test_evaluated.json"
FINAL_CONFIG = Path("configs/final_eval.json")
# Which line items each field table scores. Tier 1 never extracts lines, so its line metrics are DI's lines.
LINES_SOURCE = {"tier1": "DI lines (Tier 1 does not extract lines)", "di": "DI lines",
                "tier2": "Tier 2 lines when it returned them, else DI lines",
                "policy": "accepted lines: DI lines unless a tier2_lines repair was accepted"}
_PENDING_HIT = re.compile(rf"^{PENDING_DETAIL} (\S+?)[:\s]")


class Invalid:
    """A value that was present but could not be parsed. Never equal to anything."""

    def __eq__(self, other: object) -> bool:
        return False

    def __hash__(self) -> int:
        return 0

    def __repr__(self) -> str:
        return "INVALID"


INVALID = Invalid()


# ------------------------------------------------------------------ scoring rules

def norm_value(name: str, value: Any) -> Any:
    """INTERPRETATION, comparison rules: vendor case-insensitive with punctuation and whitespace removed,
    invoice number and PO with the matcher's normalisation, ABN as digits, money as Decimal, dates as dates."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    try:
        if name == "vendor_name":
            return re.sub(r"[\W_]+", "", str(value).lower()) or None
        if name in ("invoice_number", "po_number"):
            return normalise_invoice_number(str(value))
        if name == "abn":
            return re.sub(r"\D", "", str(value)) or None
        if name == "currency":
            return str(value).strip().upper()
        if name in MONEY:
            return value if isinstance(value, Decimal) else parse_money(str(value))
        if name in DATES:
            return value if isinstance(value, date) else parse_date(str(value))
    except (ValueError, ArithmeticError):
        return INVALID
    return value


def norm_fields(d: dict | None) -> dict[str, Any]:
    """Header fields normalised for scoring. A missing GST on a non-AUD invoice is 0, as validate() does."""
    d = d or {}
    out = {f: norm_value(f, d.get(f)) for f in HEADER_FIELDS}
    cur = out["currency"]
    if out["gst"] is None and isinstance(cur, str) and cur != "AUD":
        out["gst"] = Decimal("0")
    return out


def line_amounts(lines: Iterable[dict] | None) -> list[Decimal | Invalid]:
    out: list[Decimal | Invalid] = []
    for li in lines or []:
        v = li.get("amount") if isinstance(li, dict) else getattr(li, "amount", None)
        out.append(norm_value("total", v) if v is not None else INVALID)
    return out


def score_value(expected: Any, got: Any) -> tuple[int, int, int, int]:
    """(tp, fp, fn, tn). A wrong non-null value is both a false positive and a false negative."""
    if expected is None and got is None:
        return 0, 0, 0, 1
    if expected is None:
        return 0, 1, 0, 0
    if got is None:
        return 0, 0, 1, 0
    if got == expected:
        return 1, 0, 0, 0
    return 0, 1, 1, 0


def field_correct(expected: Any, got: Any) -> bool:
    tp, _, _, tn = score_value(expected, got)
    return bool(tp or tn)


def wilson(k: int, n: int, z: float = 1.959964) -> tuple[float, float] | None:
    """95 percent Wilson score interval for k successes in n trials."""
    if n <= 0:
        return None
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (0.0 if k == 0 else max(0.0, centre - half)), (1.0 if k == n else min(1.0, centre + half))


def rate(k: int, n: int) -> dict:
    return {"k": k, "n": n, "rate": (k / n) if n else None, "ci95": wilson(k, n), "small": n < SMALL}


def fmt_rate(r: dict) -> str:
    if not r["n"]:
        return "n/a (0)"
    lo, hi = r["ci95"]
    return f"{r['rate']:.3f} [{lo:.2f}, {hi:.2f}] {r['k']}/{r['n']}" + (" small n" if r["small"] else "")


def field_metrics(pairs: list[tuple[dict, dict]]) -> dict:
    """pairs of (expected normalised, got normalised). Per field and overall correct rate, precision, recall."""
    counts: dict[str, Counter] = {f: Counter() for f in HEADER_FIELDS}
    for exp, got in pairs:
        for f in HEADER_FIELDS:
            tp, fp, fn, tn = score_value(exp[f], got[f])
            counts[f].update(tp=tp, fp=fp, fn=fn, tn=tn, n=1, correct=tp + tn)
    out = {}
    total = Counter()
    for f, c in counts.items():
        total.update(c)
        out[f] = _prf(c)
    out["overall"] = _prf(total)
    return out


def _prf(c: Counter) -> dict:
    return {"tp": c["tp"], "fp": c["fp"], "fn": c["fn"], "tn": c["tn"], "correct": rate(c["correct"], c["n"]),
            "precision": rate(c["tp"], c["tp"] + c["fp"]), "recall": rate(c["tp"], c["tp"] + c["fn"])}


def line_metrics(pairs: list[tuple[list, list]]) -> dict:
    """Line count accuracy, and precision and recall over line amounts as a multiset."""
    count_ok = tp = n_got = n_exp = 0
    for exp, got in pairs:
        count_ok += len(exp) == len(got)
        e = Counter(x for x in exp if not isinstance(x, Invalid))
        g = Counter(x for x in got if not isinstance(x, Invalid))
        tp += sum((e & g).values())
        n_got += len(got)
        n_exp += len(exp)
    return {"count_accuracy": rate(count_ok, len(pairs)), "amount_precision": rate(tp, n_got),
            "amount_recall": rate(tp, n_exp)}


def rescue_counts(pairs: list[tuple[bool, bool]]) -> dict:
    """pairs of (tier1 right, tier2 right) per document."""
    c = Counter()
    for t1, t2 in pairs:
        c["rescue" if (not t1 and t2) else "harm" if (t1 and not t2) else "both_right" if t1 else "both_wrong"] += 1
    return {k: c[k] for k in ("rescue", "harm", "both_right", "both_wrong")} | {"n": len(pairs)}


@dataclass
class DecisionRow:
    expected: str
    expected_codes: list[str]
    got: str | None
    codes: list[str]
    abstain: str | None  # None, extraction or budget


def abstain_cause(source: str, decision: str | None, codes: list[str]) -> str | None:
    """An abstention is a human_review decided during extraction (the matcher never ran)."""
    if decision is None:
        return "extraction"
    if decision == HUMAN_REVIEW and source == "extraction":
        return "budget" if "budget_exhausted" in codes else "extraction"
    return None


def f1(pairs: list[tuple[bool, bool]]) -> dict:
    """Same definition as scripts/eval_matcher.py."""
    tp = sum(e and p for e, p in pairs)
    fp = sum(p and not e for e, p in pairs)
    fn = sum(e and not p for e, p in pairs)
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    score = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"precision": precision, "recall": recall, "f1": score, "tp": tp, "fp": fp, "fn": fn}


def decision_metrics(rows: list[DecisionRow]) -> dict:
    n = len(rows)
    cm = {e: {g: 0 for g in (*DECISIONS, "none")} for e in DECISIONS}
    for r in rows:
        cm[r.expected][r.got or "none"] += 1
    non_abstained = [r for r in rows if r.abstain is None]
    false_reviews = [r for r in rows if r.expected == MATCH and r.got == HUMAN_REVIEW]
    return {
        "n": n,
        "confusion": cm,
        "unsafe_passes": sum(r.expected in (MISMATCH, HUMAN_REVIEW) and r.got == MATCH for r in rows),
        "false_flags": sum(r.expected == MATCH and r.got == MISMATCH for r in rows),
        "false_reviews": len(false_reviews),
        "false_reviews_abstained": sum(r.abstain is not None for r in false_reviews),
        "abstentions": {"extraction": sum(r.abstain == "extraction" for r in rows),
                        "budget_exhausted": sum(r.abstain == "budget" for r in rows)},
        "agreement": rate(sum(r.got == r.expected for r in rows), n),
        "accuracy_non_abstained": rate(sum(r.got == r.expected for r in non_abstained), len(non_abstained)),
        "human_review_rate": rate(sum(r.got == HUMAN_REVIEW for r in rows), n),
        "f1_mismatch_positive": f1([(r.expected == MISMATCH, r.got == MISMATCH) for r in rows]),
        "f1_not_match_positive": f1([(r.expected != MATCH, r.got != MATCH) for r in rows]),
    }


def reason_code_metrics(rows: list[DecisionRow]) -> dict:
    """Per code: expected, detected, missed, abstained (own column, not a miss), false positives."""
    out = {}
    for code in REASON_CODES:
        c = Counter()
        for r in rows:
            exp, got = code in r.expected_codes, code in r.codes
            if exp:
                c["expected"] += 1
                if got:
                    c["detected"] += 1
                elif r.abstain:
                    c["abstained"] += 1
                else:
                    c["missed"] += 1
            elif got:
                c["false_positive"] += 1
        judged = c["detected"] + c["missed"]
        out[code] = {k: c[k] for k in ("expected", "detected", "missed", "abstained", "false_positive")}
        out[code]["detection"] = rate(c["detected"], judged)
        out[code]["runtime_only"] = code in RUNTIME_ONLY_CODES
    return out


def percentile(xs: list[float], q: float) -> float | None:
    """Nearest-rank percentile."""
    if not xs:
        return None
    s = sorted(xs)
    return s[max(0, math.ceil(q / 100 * len(s)) - 1)]


# ------------------------------------------------------------- per document

def _call(rec: dict, kinds: tuple[str, ...]) -> dict | None:
    found = [c for c in rec["calls"] if c["kind"] in kinds]
    return found[-1] if found else None


def planted_type(planted: str) -> str:
    return re.sub(r"_\d+$", "", planted)


def slices_of(gt: dict) -> dict:
    out = {"degraded": "degraded scan" if gt["degraded"] else "clean",
           "currency": "AUD" if gt["expected_fields"]["currency"] == "AUD" else "foreign",
           "template": f"template {gt['template']}", "planted": planted_type(gt["planted"])}
    # Hard profile tags (spec section 8), only when the ground truth carries them.
    if "severity" in gt:
        out["severity"] = f"severity {gt['severity']}"
    if "distractors" in gt:
        out["distractor"] = "distractor" if gt["distractors"] else "no distractor"
    return out


TIER_SLICE_DIMS = ("severity", "distractor", "template")


def base_doc(gt: dict, rec: dict) -> dict:
    """Policy-independent scoring of DI, Tier 1 and Tier 2 on one document."""
    exp = norm_fields(gt["expected_fields"])
    exp_lines = line_amounts(gt["expected_fields"]["line_items"])
    di, _ = di_from_record(rec["di"])
    di_lines = line_amounts([li.model_dump() for li in di.line_items])
    t1 = _call(rec, ("tier1",))
    t2 = _call(rec, ("tier2", "tier2_lines"))
    t1_parsed = t1["parsed"] if t1 and t1["ok"] else None
    t2_parsed = t2["parsed"] if t2 and t2["ok"] else None
    got = {"di": norm_fields(di_header(di).model_dump()), "tier1": norm_fields(t1_parsed),
           "tier2": norm_fields(t2_parsed)}
    lines = {"di": di_lines, "tier1": di_lines,
             "tier2": line_amounts(t2_parsed["line_items"]) if t2_parsed and "line_items" in t2_parsed else di_lines}
    correct = {src: {f: field_correct(exp[f], v[f]) for f in HEADER_FIELDS} for src, v in got.items()}
    conf = {f: (di.fields[f].confidence if di.fields[f].value is not None else 0.0) for f in config.CRITICAL_FIELDS}
    return {"exp": exp, "exp_lines": exp_lines, "got": got, "lines": lines, "correct": correct,
            "right": {src: all(c.values()) for src, c in correct.items()}, "di_conf": conf,
            "lowest": rec.get("lowest_critical", {}).get("confidence"),
            "default_escalates": rec.get("default_escalates"), "has_both": t1 is not None and t2 is not None}


def pending_hits(findings: list[dict]) -> list[tuple[str, str]]:
    """(rule, pending doc_id) for every duplicate rule that hit a pending entry."""
    out = []
    for f in findings:
        m = _PENDING_HIT.match(f.get("detail") or "")
        if m and f["band"] != MATCH:
            out.append((f["rule"], m.group(1)))
    return out


def policy_doc(rd) -> dict:
    """What one replayed document produced under a policy."""
    d, ex = rd.decision, rd.extraction
    b = d.budget
    di_cost = sum((Decimal(e["actual"]) for e in b["ledger"] if e["kind"] == "docintel" and e["actual"] is not None),
                  Decimal(0))
    model_steps = [t for t in d.extraction_trace if t["step"] != "docintel" and t["outcome"] != "blocked"]
    accepted = ex.fields if ex is not None and ex.status == "extracted" else None
    # Model calls that went out, in order, line up one to one with the replay fidelity entries,
    # so each ratio and each budget entry can be tagged exact or approx.
    called = [e for e in b["ledger"] if e["allowed"] and e["kind"] != "docintel"]
    if len(called) != len(rd.fidelity) or len(model_steps) != len(rd.fidelity):
        raise ValueError(f"{rd.doc_id}: {len(called)} charged model calls, {len(model_steps)} trace steps, "
                         f"{len(rd.fidelity)} replay answers")
    fid = rd.fidelity
    return {
        "decision": d.decision, "codes": d.reason_codes, "source": d.source, "tier_used": d.tier_used,
        "abstain": abstain_cause(d.source, d.decision, d.reason_codes),
        "spent": Decimal(b["spent"]), "spent_no_di": Decimal(b["spent"]) - di_cost,
        "tokens": sum(t["actual_input_tokens"] + t["output_tokens"] for t in model_steps),
        "latency": sum(t["latency_s"] for t in d.extraction_trace if t["outcome"] != "blocked"),
        "masked": b["masked_actions"], "over_cap": b["over_cap"],
        "invariant_violations": sum(e["invariant_violated"] for e in b["ledger"]),
        "invariant_violations_exact": sum(e["invariant_violated"] for e, f in zip(called, fid) if f["exact"]),
        "invariant_violations_approx": sum(e["invariant_violated"] for e, f in zip(called, fid) if not f["exact"]),
        "length_at_cap": sum(bool(f.get("length_at_cap")) for f in fid),
        "tier2_attempted": any(e["kind"] in ("tier2", "tier2_lines") for e in b["ledger"]),
        "accepted": norm_fields(accepted) if accepted else norm_fields(None),
        "accepted_lines": line_amounts(accepted["line_items"]) if accepted else [],
        "approx_calls": sum(not f["exact"] for f in rd.fidelity), "calls": len(rd.fidelity),
        "ratios": [(t["step"], t["actual_input_tokens"] / t["est_input_tokens"], f["exact"])
                   for t, f in zip(model_steps, fid) if t["est_input_tokens"] and t["actual_input_tokens"]],
        "line_repair": d.line_repair["status"] if d.line_repair else None,
        "line_repair_unverified": d.line_repair["unverified"] if d.line_repair else [],
        "pending_registered": d.pending["registered"] if d.pending else None,
        "pending_hits": pending_hits(d.findings),
    }


def _rows(gts: dict, pdocs: dict) -> list[DecisionRow]:
    return [DecisionRow(gts[i]["expected_decision"], gts[i]["expected_reason_codes"], p["decision"], p["codes"],
                        p["abstain"]) for i, p in pdocs.items()]


def _mean(xs: list) -> float | None:
    return float(statistics.fmean(xs)) if xs else None


# --------------------------------------------------------------------- run

def evaluate(collection: Collection, data_dir: Path, split: str, policies: list, cap: str,
             caps: list[str]) -> tuple[dict, list[dict]]:
    data_dir = Path(data_dir)
    gt_all = [json.loads(x) for x in (data_dir / "ground_truth.jsonl").read_text(encoding="utf-8").splitlines()]
    in_split = {r["doc_id"]: r for r in sorted(gt_all, key=lambda r: r["doc_id"]) if r["split"] == split}
    gts = {i: r for i, r in in_split.items() if i in collection.records}
    base = {i: base_doc(gts[i], collection.records[i]) for i in gts}

    runs: dict[tuple[str, str, bool], ReplayRun] = {}

    def replay(policy, c: str, enforce: bool = True) -> ReplayRun:
        key = (policy.name, c, enforce)
        if key not in runs:
            runs[key] = run_replay(collection, data_dir, split, policy, c, enforce=enforce, doc_ids=list(gts))
        return runs[key]

    main = {p.name: replay(p, cap) for p in policies}
    for c in caps:
        for p in policies:
            replay(p, c)
    routed = next((p for p in policies if p.name == "routed"), POLICIES["routed"])
    for c in caps:
        replay(routed, c, enforce=False)
    pdocs = {k: {rd.doc_id: policy_doc(rd) for rd in run.docs} for k, run in runs.items()}

    s: dict[str, Any] = {
        "collection": collection.collection_id, "collection_git": collection.manifest.get("git", {}).get("commit"),
        "split": split, "documents_in_split": len(in_split), "documents_collected": len(gts),
        "missing": [i for i in in_split if i not in gts], "cap": cap, "caps": caps,
        "policies": [p.to_dict() for p in policies],
        "created_at": datetime.now(timezone.utc).isoformat(),
    }

    # 1. Field level.
    fields = {}
    for src in ("tier1", "tier2", "di"):
        fields[f"{src} (all documents)"] = {
            **field_metrics([(b["exp"], b["got"][src]) for b in base.values()]),
            "lines": line_metrics([(b["exp_lines"], b["lines"][src]) for b in base.values()]),
            "lines_source": LINES_SOURCE[src]}
    for p in policies:
        pd = pdocs[(p.name, cap, True)]
        fields[f"policy {p.name} (accepted output)"] = {
            **field_metrics([(base[i]["exp"], pd[i]["accepted"]) for i in base]),
            "lines": line_metrics([(base[i]["exp_lines"], pd[i]["accepted_lines"]) for i in base]),
            "lines_source": LINES_SOURCE["policy"]}
    s["fields"] = fields

    # 2. Tier 2 rescue.
    both = [b for b in base.values() if b["has_both"]]
    esc = [b for b in both if b["default_escalates"]]
    thr = config.CONFIDENCE_THRESHOLD
    high = [b for b in both if not b["right"]["tier1"] and b["lowest"] is not None and b["lowest"] >= thr]
    s["rescue"] = {
        "all": rescue_counts([(b["right"]["tier1"], b["right"]["tier2"]) for b in both]),
        "routed_escalated": rescue_counts([(b["right"]["tier1"], b["right"]["tier2"]) for b in esc]),
        "tier1_wrong_with_high_di_confidence": len(high),
        "tier1_wrong_not_escalated": sum(not b["default_escalates"] for b in both if not b["right"]["tier1"]),
        "tier1_field_errors_high_confidence": sum(
            not ok for b in both if b["lowest"] is not None and b["lowest"] >= thr
            for ok in b["correct"]["tier1"].values()),
        "definition": "a tier is right on a document when all 10 header fields are correct",
    }

    # 3 to 5. Decisions, reason codes, cost and speed, fidelity, per policy at the main cap.
    s["decisions"], s["reason_codes"], s["cost"], s["fidelity"] = {}, {}, {}, {}
    for p in policies:
        pd = pdocs[(p.name, cap, True)]
        rows = _rows(gts, pd)
        s["decisions"][p.name] = decision_metrics(rows)
        s["reason_codes"][p.name] = reason_code_metrics(rows)
        lat = [x["latency"] for x in pd.values()]
        s["cost"][p.name] = {
            "mean_cost_usd": _mean([float(x["spent"]) for x in pd.values()]),
            "mean_cost_no_di_usd": _mean([float(x["spent_no_di"]) for x in pd.values()]),
            "mean_tokens": _mean([x["tokens"] for x in pd.values()]),
            "latency_p50_s": percentile(lat, 50), "latency_p95_s": percentile(lat, 95)}
        run = main[p.name]
        s["fidelity"][p.name] = {"calls": run.calls, "approx_calls": run.approx_calls}

    # 6. DI confidence calibration.
    calib = {}
    for f in config.CRITICAL_FIELDS:
        bins = {}
        for lo, hi, label in CONF_BINS:
            inb = [b for b in base.values() if lo <= b["di_conf"][f] < hi]
            bins[label] = {"n": len(inb), "di_correct": rate(sum(b["correct"]["di"][f] for b in inb), len(inb)),
                           "tier1_correct": rate(sum(b["correct"]["tier1"][f] for b in inb), len(inb))}
        calib[f] = bins
    s["calibration"] = calib

    # 7. Slices, routed policy at the main cap.
    rp = pdocs.get(("routed", cap, True))
    slices: dict[str, dict] = {}
    if rp is not None:
        groups: dict[tuple[str, str], list[str]] = defaultdict(list)
        for i in base:
            for dim, val in slices_of(gts[i]).items():
                groups[(dim, val)].append(i)
        for (dim, val), ids in sorted(groups.items()):
            slices.setdefault(dim, {})[val] = {
                "n": len(ids), "small": len(ids) < SMALL,
                "tier1_all_fields_right": rate(sum(base[i]["right"]["tier1"] for i in ids), len(ids)),
                "routed_decision_agreement": rate(sum(rp[i]["decision"] == gts[i]["expected_decision"] for i in ids),
                                                  len(ids)),
                "human_review_rate": rate(sum(rp[i]["decision"] == HUMAN_REVIEW for i in ids), len(ids)),
                "unsafe_passes": sum(gts[i]["expected_decision"] != MATCH and rp[i]["decision"] == MATCH
                                     for i in ids)}
    s["slices"] = slices

    # 8. Cap sweep.
    sweep = []
    for c in caps:
        for p in policies:
            pd = pdocs[(p.name, c, True)]
            m = decision_metrics(_rows(gts, pd))
            sweep.append({"cap": c, "policy": p.name, "human_review_rate": m["human_review_rate"],
                          "budget_exhausted": m["abstentions"]["budget_exhausted"],
                          "unsafe_passes": m["unsafe_passes"], "accuracy_non_abstained": m["accuracy_non_abstained"],
                          "mean_cost_usd": _mean([float(x["spent"]) for x in pd.values()])})
    s["cap_sweep"] = sweep

    # 9. Guard checks over every enforced replay, and the blind (guard off) overspend.
    # Exact calls answer the very request that was recorded. Approx calls answer a different
    # request (other reason text or kind), so their guard numbers say less about live behaviour.
    ratios: dict[tuple[str, str], list[float]] = defaultdict(list)
    violations = {"exact": 0, "approx": 0}
    over = length_at_cap = 0
    for (name, c, enforce), pd in pdocs.items():
        if not enforce:
            continue
        for x in pd.values():
            for kind, r, exact in x["ratios"]:
                ratios[(kind, "exact" if exact else "approx")].append(r)
            violations["exact"] += x["invariant_violations_exact"]
            violations["approx"] += x["invariant_violations_approx"]
            over += x["over_cap"]
            length_at_cap += x["length_at_cap"]
    s["guard"] = {
        "actual_over_estimated_input": {f"{k} {m}": {"calls": len(v), "min": min(v), "mean": statistics.fmean(v),
                                                     "max": max(v)} for (k, m), v in sorted(ratios.items())},
        "invariant_violations": violations, "documents_over_cap": over,
        "replay_length_failures": length_at_cap,
        "blind_over_cap": {c: sum(x["over_cap"] for x in pdocs[(routed.name, c, False)].values()) for c in caps},
    }

    # 10. tier2_lines repairs and pending duplicate hits, per policy and cap (guard on).
    repairs = []
    for (name, c, enforce), pd in pdocs.items():
        if not enforce:
            continue
        hits = [(i, rule, src) for i, x in pd.items() for rule, src in x["pending_hits"]]
        repairs.append({
            "cap": c, "policy": name,
            "tier2_lines_called": sum(x["line_repair"] is not None for x in pd.values()),
            "repairs": {st: sorted(i for i, x in pd.items() if x["line_repair"] == st)
                        for st in ("accepted", "rejected", "failed_validation", "no_output")},
            "pending_registered": sorted(i for i, x in pd.items() if x["pending_registered"] is True),
            "pending_not_registered": sorted(i for i, x in pd.items() if x["pending_registered"] is False),
            "pending_duplicate_hits": [f"{i} on {src}" for i, rule, src in hits if rule == "duplicate_in_run"],
            "pending_near_duplicate_hits": [f"{i} on {src}" for i, rule, src in hits if rule == "near_duplicate"],
        })
    s["repairs_and_pending"] = sorted(repairs, key=lambda r: (Decimal(r["cap"]), r["policy"]))

    # 11. Tier and routed slices by severity, distractor and template (hard profile tags when present).
    tier_slices: dict[str, dict] = {}
    present = [dim for dim in TIER_SLICE_DIMS if all(dim in slices_of(gts[i]) for i in base)]
    for dim in present:
        groups = defaultdict(list)
        for i in base:
            groups[slices_of(gts[i])[dim]].append(i)
        tier_slices[dim] = {val: {
            "n": len(ids), "small": len(ids) < SMALL,
            **{f"{src}_all_fields_right": rate(sum(base[i]["right"][src] for i in ids), len(ids))
               for src in ("tier1", "tier2", "di")},
            "routed_agreement": rate(sum(rp[i]["decision"] == gts[i]["expected_decision"] for i in ids), len(ids))
            if rp is not None else None,
        } for val, ids in sorted(groups.items())}
    s["tier_slices"] = {"dims": tier_slices, "skipped": [d for d in TIER_SLICE_DIMS if d not in present]}

    keep = ("decision", "codes", "source", "tier_used", "abstain", "spent", "spent_no_di", "tokens", "latency",
            "masked", "over_cap", "approx_calls", "calls", "line_repair", "line_repair_unverified",
            "pending_registered", "pending_hits", "tier2_attempted", "length_at_cap")
    per_doc = []
    for i, b in base.items():
        per_doc.append({
            "doc_id": i, "split": split, **slices_of(gts[i]),
            "expected_decision": gts[i]["expected_decision"], "expected_reason_codes": gts[i]["expected_reason_codes"],
            "default_escalates": b["default_escalates"], "lowest_critical_confidence": b["lowest"],
            "correct": b["correct"], "right": b["right"],
            "policies": {f"{n}@{c}" + ("" if e else "@blind"): {k: pd[i][k] for k in keep}
                         for (n, c, e), pd in pdocs.items()},
        })
    return s, per_doc


# ------------------------------------------------------------------ report

def _j(obj: Any) -> Any:
    if isinstance(obj, Decimal):
        return str(obj)
    if isinstance(obj, Invalid):
        return "INVALID"
    if isinstance(obj, (date, datetime)):
        return obj.isoformat()
    if isinstance(obj, dict):
        return {str(k): _j(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_j(v) for v in obj]
    return obj


def _num(x: float | None, nd: int = 4) -> str:
    return "n/a" if x is None else f"{x:.{nd}f}"


def render(s: dict) -> str:
    out: list[str] = []
    add = out.append
    add(f"# Evaluation: collection {s['collection']}, split {s['split']}")
    add("")
    add(f"Documents: {s['documents_collected']} collected of {s['documents_in_split']} in the split. "
        f"Main cap {s['cap']} USD. Cap sweep {', '.join(s['caps'])}. Collection commit "
        f"{(s['collection_git'] or 'unknown')[:12]}.")
    if s["missing"]:
        add(f"Partial collection: {len(s['missing'])} split documents are not collected. Duplicate checks only see "
            f"collected documents, so decisions can differ from a full run.")
    if s["documents_collected"] < SMALL:
        add(f"Small sample: fewer than {SMALL} documents. Every rate below is too uncertain to read as a result.")
    add("Rates show value [95 percent Wilson interval] k/n, marked small n when n is under 10.")
    add("")
    add("## 1. Field accuracy")
    for src, m in s["fields"].items():
        add(f"### {src}")
        add("| field | correct | precision | recall |")
        add("|---|---|---|---|")
        for f in (*HEADER_FIELDS, "overall"):
            add(f"| {f} | {fmt_rate(m[f]['correct'])} | {fmt_rate(m[f]['precision'])} | {fmt_rate(m[f]['recall'])} |")
        ln = m["lines"]
        label = f"line count, {m['lines_source']}" if m.get("lines_source") else "line count"
        add(f"| {label} | {fmt_rate(ln['count_accuracy'])} | amounts {fmt_rate(ln['amount_precision'])} | "
            f"amounts {fmt_rate(ln['amount_recall'])} |")
        add("")
    r = s["rescue"]
    add("## 2. Tier 2 rescue")
    add(f"Definition: {r['definition']}.")
    add("")
    add("| documents | rescue | harm | both right | both wrong | n |")
    add("|---|---|---|---|---|---|")
    for k, label in (("all", "all with both tiers"), ("routed_escalated", "default config escalated")):
        c = r[k]
        add(f"| {label} | {c['rescue']} | {c['harm']} | {c['both_right']} | {c['both_wrong']} | {c['n']} |")
    add("")
    add(f"Tier 1 wrong with lowest critical DI confidence at or above {config.CONFIDENCE_THRESHOLD}: "
        f"{r['tier1_wrong_with_high_di_confidence']} documents, {r['tier1_field_errors_high_confidence']} field "
        f"errors. Tier 1 wrong and not escalated by the default config (errors the router misses): "
        f"{r['tier1_wrong_not_escalated']}.")
    add("")
    add(f"## 3. Decisions at cap {s['cap']}")
    add("| policy | agreement | accuracy non-abstained | human review rate | unsafe passes | false flags | "
        "false reviews (abstained) | abstained extraction | abstained budget | F1 mismatch | F1 not match |")
    add("|---|---|---|---|---|---|---|---|---|---|---|")
    for name, m in s["decisions"].items():
        add(f"| {name} | {fmt_rate(m['agreement'])} | {fmt_rate(m['accuracy_non_abstained'])} | "
            f"{fmt_rate(m['human_review_rate'])} | {m['unsafe_passes']} | {m['false_flags']} | "
            f"{m['false_reviews']} ({m['false_reviews_abstained']}) | {m['abstentions']['extraction']} | "
            f"{m['abstentions']['budget_exhausted']} | {m['f1_mismatch_positive']['f1']:.3f} | "
            f"{m['f1_not_match_positive']['f1']:.3f} |")
    add("")
    for name, m in s["decisions"].items():
        add(f"- Confusion {name}, rows expected, columns got: " + "; ".join(
            f"{e}: " + ", ".join(f"{g} {n}" for g, n in row.items()) for e, row in m["confusion"].items()))
    add("")
    name = "routed" if "routed" in s["reason_codes"] else next(iter(s["reason_codes"]))
    add(f"## 4. Reason codes, {name} at cap {s['cap']}")
    add("| code | expected | detected | missed | abstained | false positive | detection |")
    add("|---|---|---|---|---|---|---|")
    for code, c in s["reason_codes"][name].items():
        if c["expected"] or c["false_positive"] or c["runtime_only"]:
            add(f"| {code}{' (runtime only)' if c['runtime_only'] else ''} | {c['expected']} | {c['detected']} | "
                f"{c['missed']} | {c['abstained']} | {c['false_positive']} | {fmt_rate(c['detection'])} |")
    add("")
    add("Abstained means the document went to human review before the matcher ran. It is not counted as a miss. "
        "Every policy is in summary.json.")
    add("")
    add(f"## 5. Cost and speed at cap {s['cap']}")
    add("| policy | mean cost USD | without DI page | mean tokens | latency p50 s | latency p95 s | approx replay calls |")
    add("|---|---|---|---|---|---|---|")
    for name, c in s["cost"].items():
        fid = s["fidelity"][name]
        add(f"| {name} | {_num(c['mean_cost_usd'], 6)} | {_num(c['mean_cost_no_di_usd'], 6)} | "
            f"{_num(c['mean_tokens'], 0)} | {_num(c['latency_p50_s'], 1)} | {_num(c['latency_p95_s'], 1)} | "
            f"{fid['approx_calls']} of {fid['calls']} |")
    add("")
    add("Latency sums the recorded call latencies along each document's path. Cached DI results count near 0 s.")
    add("")
    add("## 6. DI confidence calibration")
    add("| field | bin | n | DI value correct | Tier 1 correct |")
    add("|---|---|---|---|---|")
    for f, bins in s["calibration"].items():
        for label, b in bins.items():
            if b["n"]:
                add(f"| {f} | {label} | {b['n']} | {fmt_rate(b['di_correct'])} | {fmt_rate(b['tier1_correct'])} |")
    add("")
    add(f"## 7. Slices, routed at cap {s['cap']}")
    add("| slice | value | n | Tier 1 all fields right | routed agreement | human review rate | unsafe passes |")
    add("|---|---|---|---|---|---|---|")
    for dim, vals in s["slices"].items():
        for val, m in vals.items():
            add(f"| {dim} | {val} | {m['n']}{' (under 10)' if m['small'] else ''} | "
                f"{fmt_rate(m['tier1_all_fields_right'])} | {fmt_rate(m['routed_decision_agreement'])} | "
                f"{fmt_rate(m['human_review_rate'])} | {m['unsafe_passes']} |")
    add("")
    add("## 8. Cap sweep")
    add("| cap | policy | human review rate | budget_exhausted | unsafe passes | accuracy non-abstained | mean cost USD |")
    add("|---|---|---|---|---|---|---|")
    for row in s["cap_sweep"]:
        add(f"| {row['cap']} | {row['policy']} | {fmt_rate(row['human_review_rate'])} | {row['budget_exhausted']} | "
            f"{row['unsafe_passes']} | {fmt_rate(row['accuracy_non_abstained'])} | {_num(row['mean_cost_usd'], 6)} |")
    add("")
    g = s["guard"]
    add("## 9. Guard checks")
    add("Exact calls answer the very request that was recorded. Approx calls answer a different request, so they "
        "say less about live behaviour.")
    add("")
    add("| call kind | replay | calls | min actual/est | mean | max |")
    add("|---|---|---|---|---|---|")
    for k, v in g["actual_over_estimated_input"].items():
        kind, mode = k.rsplit(" ", 1)
        add(f"| {kind} | {mode} | {v['calls']} | {v['min']:.3f} | {v['mean']:.3f} | {v['max']:.3f} |")
    add("")
    iv = g["invariant_violations"]
    add(f"Invariant violations: exact calls {iv['exact']}, approx calls {iv['approx']}. Replayed answers longer than "
        f"the replayed request's output cap, turned into length failures: {g.get('replay_length_failures', 0)}. "
        f"Documents over cap with the guard on: "
        f"{g['documents_over_cap']}. Routed with the guard off (blind), documents over cap: "
        + ", ".join(f"cap {c}: {n}" for c, n in g["blind_over_cap"].items()) + ".")
    if s.get("repairs_and_pending"):
        add("")
        add("## 10. tier2_lines repairs and pending duplicates")
        add("A repair is accepted only when every line amount and unit price it returned is a money token in the "
            "DI OCR text. Pending entries are documents that went to human review before the matcher, registered "
            "from their best-attempt fields. A hit on one sends the later document to human review.")
        add("")
        add("| cap | policy | tier2_lines calls | accepted | rejected | failed validation | pending registered | "
            "not registered | pending duplicate hits | pending near duplicate hits |")
        add("|---|---|---|---|---|---|---|---|---|---|")

        def ids(xs: list[str]) -> str:
            return f"{len(xs)} ({', '.join(xs)})" if xs else "0"

        for r in s["repairs_and_pending"]:
            rp = r["repairs"]
            add(f"| {r['cap']} | {r['policy']} | {r['tier2_lines_called']} | {ids(rp['accepted'])} | "
                f"{ids(rp['rejected'])} | {ids(rp['failed_validation'])} | {len(r['pending_registered'])} | "
                f"{ids(r['pending_not_registered'])} | {ids(r['pending_duplicate_hits'])} | "
                f"{ids(r['pending_near_duplicate_hits'])} |")
    ts = s.get("tier_slices")
    if ts is not None:
        add("")
        add("## 11. Tier and routed slices")
        if ts["dims"]:
            add(f"All-fields-right rates for Tier 1, Tier 2 and DI on every document, and routed agreement at cap "
                f"{s['cap']}.")
            add("")
            add("| slice | value | n | Tier 1 all fields right | Tier 2 all fields right | DI all fields right | "
                "routed agreement |")
            add("|---|---|---|---|---|---|---|")
            for dim, vals in ts["dims"].items():
                for val, m in vals.items():
                    agree = fmt_rate(m["routed_agreement"]) if m["routed_agreement"] else "n/a"
                    add(f"| {dim} | {val} | {m['n']}{' (under 10)' if m['small'] else ''} | "
                        f"{fmt_rate(m['tier1_all_fields_right'])} | {fmt_rate(m['tier2_all_fields_right'])} | "
                        f"{fmt_rate(m['di_all_fields_right'])} | {agree} |")
        if ts["skipped"]:
            add("")
            add(f"Skipped: {', '.join(ts['skipped'])}. This ground truth has no such tags (the hard profile adds "
                f"severity and distractor tags).")
    return "\n".join(out)


# --------------------------------------------------------------------- CLI

def collection_id_of(collection: Path) -> str | None:
    """The collection id from its manifest, without loading the records. None if there is no manifest."""
    mf = Path(collection) / "manifest.json"
    if not mf.exists():
        return None
    return json.loads(mf.read_text(encoding="utf-8")).get("collection_id")


def final_dir(collection_id: str) -> Path:
    """One final run folder per collection: results/test_final/<collection_id>."""
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", collection_id)
    if safe in ("", ".", ".."):
        raise ValueError(f"unusable collection id {collection_id!r}")
    return FINAL_ROOT / safe


def final_marker(collection_id: str) -> Path:
    return final_dir(collection_id) / MARKER_NAME


FINAL_KEYS = ("policy", "policies", "cap", "caps", "collections")
COLLECTION_KEYS = ("collection_id", "collection", "data_dir", "collection_git_commit", "ground_truth_sha256")
RESULTS_PREFIX = "results/test_final/"  # final outputs, the only untracked paths a final run may find


def dirty_paths(porcelain: str) -> list[str]:
    """Changed or untracked paths from git status --porcelain, except the final run outputs themselves."""
    out = []
    for line in porcelain.splitlines():
        path = line[3:].strip().strip('"')
        if " -> " in path:
            path = path.split(" -> ", 1)[1]
        if path and not path.replace("\\", "/").startswith(RESULTS_PREFIX):
            out.append(path)
    return out


def _git(*args: str) -> subprocess.CompletedProcess:
    # --no-optional-locks: read-only, never refreshes or locks the index.
    return subprocess.run(["git", "--no-optional-locks", *args], cwd=ROOT, capture_output=True, timeout=30)


def final_git_state(config_path: Path) -> dict:
    """HEAD commit, dirty paths (final outputs excluded) and whether the config file equals its committed version."""
    head = _git("rev-parse", "HEAD")
    status = _git("status", "--porcelain", "--untracked-files=all")
    if head.returncode != 0 or status.returncode != 0:
        return {"commit": None, "dirty": ["(git status failed)"], "config_committed": False}
    try:
        rel = Path(config_path).resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return {"commit": head.stdout.decode().strip(), "dirty": dirty_paths(status.stdout.decode()),
                "config_committed": False}
    committed = _git("show", f"HEAD:{rel}")
    same = committed.returncode == 0 and committed.stdout == Path(config_path).read_bytes()
    return {"commit": head.stdout.decode().strip(), "dirty": dirty_paths(status.stdout.decode()),
            "config_committed": same}


def load_final_config(path: Path) -> dict:
    cfg = json.loads(Path(path).read_text(encoding="utf-8"))
    missing = [k for k in FINAL_KEYS if k not in cfg]
    if missing:
        raise ValueError(f"{path} is missing {', '.join(missing)}")
    if cfg["policy"] not in cfg["policies"]:
        raise ValueError(f"{path}: policy {cfg['policy']!r} is not in policies")
    for c in cfg["collections"]:
        gaps = [k for k in COLLECTION_KEYS if not c.get(k)]
        if gaps:
            raise ValueError(f"{path}: a collection entry is missing {', '.join(gaps)}")
    return cfg


def check_final_run(args: argparse.Namespace, cid: str) -> str | None:
    """The frozen config, the collection it pins and the git state. Returns the refusal or None."""
    try:
        cfg = load_final_config(FINAL_CONFIG)
    except ValueError as e:  # includes a JSON decode error
        return str(e)
    entry = next((c for c in cfg["collections"] if c["collection_id"] == cid), None)
    if entry is None:
        return f"collection {cid} is not one of the collections frozen in {FINAL_CONFIG}."
    if args.data_dir is not None and Path(args.data_dir) != Path(entry["data_dir"]):
        return f"--data-dir {args.data_dir} differs from {entry['data_dir']} frozen for collection {cid}."
    manifest = json.loads((Path(args.collection) / "manifest.json").read_text(encoding="utf-8"))
    if (manifest.get("git") or {}).get("commit") != entry["collection_git_commit"]:
        return f"collection {cid} was not recorded at the commit frozen in {FINAL_CONFIG}."
    gt = Path(entry["data_dir"]) / "ground_truth.jsonl"
    if manifest.get("ground_truth_sha256") != entry["ground_truth_sha256"] or not gt.exists() \
            or sha256_hex(gt.read_bytes()) != entry["ground_truth_sha256"]:
        return f"ground truth for collection {cid} differs from the hash frozen in {FINAL_CONFIG}."
    equals = cfg.get("policy_equals")
    if equals:
        a, b = POLICIES[cfg["policy"]].to_dict(), POLICIES[equals].to_dict()
        a.pop("name"), b.pop("name")
        if a != b:
            return f"policy {cfg['policy']} no longer equals {equals}, the routing config changed after freezing."
    git = final_git_state(FINAL_CONFIG)
    if git["dirty"]:
        return (f"the working tree is not clean ({', '.join(git['dirty'][:5])}). Commit first, the final run "
                f"is made from a committed tree only.")
    if not git["config_committed"]:
        return f"{FINAL_CONFIG} differs from its committed version, or is not committed. Commit it first."
    return None


def check_split_args(args: argparse.Namespace) -> str | None:
    """Every test split refusal, checked before anything is replayed. Returns the refusal or None."""
    if args.split == "all":
        return "--split all is not allowed. Evaluate dev, and test only once with --final."
    if args.split not in ("dev", "test"):
        return f"unknown split {args.split!r}"
    if args.final and args.split != "test":
        return "--final is only for --split test."
    if args.split != "test":
        return None
    if not args.final:
        return "--split test needs --final. The test split is evaluated once, at the end."
    cid = collection_id_of(args.collection)
    if not cid:
        return (f"{Path(args.collection) / 'manifest.json'} not found or has no collection_id. The final run is "
                f"keyed by collection, so it needs a real collection.")
    try:
        marker, out = final_marker(cid), final_dir(cid)
    except ValueError as e:
        return str(e)
    if marker.exists():
        m = json.loads(marker.read_text(encoding="utf-8"))
        return (f"the test split of collection {cid} was already evaluated at {m.get('time')} (commit "
                f"{(m.get('git_commit') or 'unknown')[:12]}, config {(m.get('config_hash') or '')[:12]}). "
                f"See {marker}. A second final run is not allowed.")
    if out.exists() and any(out.iterdir()):
        return f"{out} is not empty. The final run needs a new, empty output folder."
    given = [o for o in ("policies", "caps", "cap", "threshold", "critical_fields", "out")
             if getattr(args, o) is not None]
    if given:
        return (f"{', '.join('--' + g.replace('_', '-') for g in given)} cannot be set for the final run. "
                f"Policies and caps come from {FINAL_CONFIG}.")
    if not FINAL_CONFIG.exists():
        return (f"{FINAL_CONFIG} not found. The final run reads its policies and caps from that file "
                f"(written at step 12), never from the command line.")
    return check_final_run(args, cid)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Evaluate policies and caps by replaying a collection offline.")
    p.add_argument("--collection", type=Path, required=True)
    p.add_argument("--data-dir", type=Path, default=None,
                   help="default data/synthetic, or the data dir frozen for the collection with --final")
    p.add_argument("--split", default="dev")
    p.add_argument("--policies", default=None, help=f"comma list or all: {', '.join(POLICIES)}")
    p.add_argument("--caps", default=None, help=f"comma list for the sweep, default {','.join(config.CAP_SWEEP_USD)}")
    p.add_argument("--cap", default=None, help=f"main cap in USD, default {config.DEFAULT_CAP_USD}")
    p.add_argument("--threshold", type=float, default=None, help="confidence threshold override for every policy")
    p.add_argument("--critical-fields", default=None, help="comma list override for every policy")
    p.add_argument("--out", default=None, help=f"name of the output folder under {EVAL_ROOT}")
    p.add_argument("--final", action="store_true", help="the one-time test split run")
    args = p.parse_args(argv)
    refusal = check_split_args(args)
    if refusal:
        print(f"Refused: {refusal}")
        return 2

    config_hash = git_final = None
    data_dir = args.data_dir or Path("data/synthetic")
    if args.final:
        raw = FINAL_CONFIG.read_bytes()
        cfg, config_hash = json.loads(raw), sha256_hex(raw)
        names, caps, cap = cfg["policies"], [str(c) for c in cfg["caps"]], str(cfg["cap"])
        threshold, critical = cfg.get("threshold"), cfg.get("critical_fields")
        cid = collection_id_of(args.collection)
        out_dir = final_dir(cid)
        data_dir = Path(next(c for c in cfg["collections"] if c["collection_id"] == cid)["data_dir"])
        git_final = final_git_state(FINAL_CONFIG)  # the commit the config leaves open, filled here
    else:
        names = list(POLICIES) if args.policies in (None, "all") else [n.strip() for n in args.policies.split(",")]
        caps = list(config.CAP_SWEEP_USD) if args.caps in (None, "sweep") else [c.strip() for c in args.caps.split(",")]
        cap = args.cap or config.DEFAULT_CAP_USD
        threshold = args.threshold
        critical = [f.strip() for f in args.critical_fields.split(",")] if args.critical_fields else None
        out_dir = None
    try:
        policies = [make_policy(n, threshold=threshold, critical_fields=tuple(critical) if critical else None)
                    for n in names]
        for c in (cap, *caps):
            if Decimal(c) < 0:
                raise ValueError("caps must not be negative")
        collection = Collection.load(args.collection)
    except (ValueError, ArithmeticError) as e:
        print(f"Refused: {e}")
        return 2
    if out_dir is None:
        out_dir = EVAL_ROOT / (args.out or f"{collection.collection_id}_{args.split}")

    summary, per_doc = evaluate(collection, data_dir, args.split, policies, cap, caps)
    summary["config_hash"] = config_hash or hash_obj({"policies": summary["policies"], "cap": cap, "caps": caps})
    run_time = datetime.now(timezone.utc).isoformat()
    if args.final:
        summary["final_run"] = {"time": run_time, "git_commit": git_final["commit"], "config_hash": config_hash,
                                "config": str(FINAL_CONFIG), "collection": collection.collection_id,
                                "data_dir": str(data_dir)}
    out_dir.mkdir(parents=True, exist_ok=True)
    md = render(summary)
    (out_dir / "summary.md").write_text(md + "\n", encoding="utf-8")
    (out_dir / "summary.json").write_text(json.dumps(_j(summary), indent=1) + "\n", encoding="utf-8")
    with (out_dir / "per_doc.jsonl").open("w", encoding="utf-8") as fh:
        for row in per_doc:
            fh.write(json.dumps(_j(row)) + "\n")
    if args.final:
        marker = final_marker(collection.collection_id)
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(json.dumps({"time": run_time, "git_commit": git_final["commit"], "git_dirty": False,
                                      "config_hash": config_hash, "config": str(FINAL_CONFIG),
                                      "collection": collection.collection_id}, indent=1) + "\n", encoding="utf-8")
    print(md)
    print(f"\nWrote {out_dir / 'summary.md'}, summary.json and per_doc.jsonl")
    return 0


if __name__ == "__main__":
    sys.exit(main())
