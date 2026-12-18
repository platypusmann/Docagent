"""Provider refactor, collection safety, replay equivalence and policies. All mocked, no network."""

from __future__ import annotations

import json
from datetime import date, timedelta
from decimal import Decimal as D
from pathlib import Path

import openai
import pytest
from types import SimpleNamespace

from docagent import collect as collect_mod
from docagent.collect import run_collection
from docagent.extraction.docintel import DocIntel
from docagent.extraction.llm import LLMClient
from docagent.extraction.pipeline import Extractor
from docagent.extraction.providers import RecordingProvider, ReplayProvider
from docagent.ledger import write_ledger
from docagent.matcher import Matcher
from docagent.replay import POLICIES, REPLAY_IMAGE, Collection, make_policy, run_replay
from docagent.runner import process_document
from docagent.schema import LedgerRow
from test_extraction import ABN, IMAGE, LINES_PAGE, PDF, SETTINGS, FakeClock, FakeDIClient, FakeOpenAI, completion, \
    d, di_raw, header, item, make, s

LINES = [{"description": "Toner", "quantity": "2", "unit_price": "100.00", "amount": "200.00"},
         {"description": "Delivery", "quantity": None, "unit_price": None, "amount": "100.00"}]
CHECK4_LINES = [item(200.0, "Toner", 2, 100.0), item(50.0, "Delivery")]  # sum 250, subtotal 300
GIT_CLEAN = {"commit": "abc123", "dirty": False}
ROW = LedgerRow(vendor="Wattlebird Office Supplies Pty Ltd", abn=ABN, invoice_number="WOS-1001",
                invoice_date=date(2026, 3, 9), due_date=date(2026, 3, 23), currency="AUD", amount=D("330.00"),
                gst=D("30.00"), po_number="PO-50001", status="open")


# ------------------------------------------------------------ dataset builder

def spec(n: int, *, conf: float = 0.97, t1: dict | None = None, t2: dict | None = None, di_extra: dict | None = None,
         lines=None, t1_raw=None, expected: str = "match", codes=()) -> dict:
    inv = f"WOS-10{n:02d}"
    day = date(2026, 1, 5) + timedelta(days=20 * n)
    due = day + timedelta(days=14)
    base = dict(invoice_number=inv, invoice_date=day.isoformat(), due_date=due.isoformat())
    extra = {"InvoiceId": s(inv, conf), "InvoiceDate": d(day.isoformat(), conf), "DueDate": d(due.isoformat(), conf)}
    extra.update(di_extra or {})
    return {
        "doc_id": f"doc_{n:04d}", "inv": inv, "day": day, "due": due,
        "di": di_raw(conf=conf, lines=lines, extra=extra),
        "t1": t1_raw if t1_raw is not None else completion(header(**{**base, **(t1 or {})})),
        "t2": completion({**header(**{**base, **(t2 or {})}), **({"line_items": LINES} if lines else {})}),
        "expected_fields": {**header(**base), "line_items": LINES},
        "expected": expected, "codes": list(codes),
    }


def write_dataset(root: Path, specs: list[dict], ground_truth: bool = True, splits: dict | None = None) -> Path:
    data = root / "data"
    (data / "invoices").mkdir(parents=True)
    rows = []
    for sp in specs:
        (data / "invoices" / f"{sp['doc_id']}.pdf").write_bytes(PDF + sp["doc_id"].encode())
        rows.append(ROW.model_copy(update={"invoice_number": sp["inv"], "invoice_date": sp["day"],
                                           "due_date": sp["due"]}))
    write_ledger(rows, data / "ledger.csv")
    if ground_truth:
        with (data / "ground_truth.jsonl").open("w", encoding="utf-8") as fh:
            for sp in specs:
                fh.write(json.dumps({
                    "doc_id": sp["doc_id"], "file": f"invoices/{sp['doc_id']}.pdf",
                    "split": (splits or {}).get(sp["doc_id"], "dev"), "expected_fields": sp["expected_fields"],
                    "expected_decision": sp["expected"], "expected_reason_codes": sp["codes"], "planted": "clean_1",
                    "template": "A", "degraded": False}) + "\n")
    return data


class Clients:
    """make_clients for run_collection, with fakes that count calls."""

    def __init__(self, root: Path, specs: list[dict]) -> None:
        self.clock = FakeClock()
        self.di = FakeDIClient(*[sp["di"] for sp in specs])
        self.oa = FakeOpenAI(*[r for sp in specs for r in (sp["t1"], sp["t2"])])
        self.cache = root / "di"
        self.made = 0

    def __call__(self):
        self.made += 1
        return DocIntel(self.di, self.cache, clock=self.clock, sleep=self.clock.sleep), LLMClient(self.oa, self.clock)


def collect(tmp_path, data, clients, out=None, **kw):
    kw.setdefault("git_state", lambda: GIT_CLEAN)
    kw.setdefault("render_image", lambda _: IMAGE)
    lines: list[str] = []
    rc = run_collection(data, out or tmp_path / "col", settings=SETTINGS, make_clients=clients,
                        di_cache_dir=clients.cache if clients else tmp_path / "di", say=lines.append, **kw)
    return rc, "\n".join(lines)


def records(out: Path) -> list[dict]:
    p = out / "records.jsonl"
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []


# ------------------------------------------------------------- part A refactor

def test_extractor_needs_clients_or_a_provider():
    with pytest.raises(ValueError):
        Extractor(None, None, SETTINGS)


def live_then_replay(tmp_path, di_kwargs, llm, cap):
    pdf = tmp_path / "invoice.pdf"
    pdf.write_bytes(PDF)
    ex, _, oa = make(tmp_path, [di_raw(**di_kwargs)], list(llm))
    recording = RecordingProvider(ex.provider)
    ex.provider = recording
    live = process_document(pdf, "doc_t", Matcher([ROW]), ex, cap)
    recs = {"doc_t": {**recording.records["doc_t"], "file": "invoice.pdf"}}
    replay = ReplayProvider(recs)
    ex2 = Extractor(None, None, SETTINGS, provider=replay, render_image=lambda _: REPLAY_IMAGE)
    again = process_document(pdf, "doc_t", Matcher([ROW]), ex2, cap)
    return live, again, replay


@pytest.mark.parametrize("name, di_kwargs, llm, cap, expect", [
    ("clean tier1", {}, [completion(header())], "0.05", ("match", 1)),
    ("low confidence to tier2", {"conf": 0.5}, [completion(header()), completion(header())], "0.05", ("match", 2)),
    # Default since step 12e: a Tier 2 masked for confidence reasons only falls back to Tier 1.
    ("masked tier2, confidence only, fallback", {"conf": 0.5}, [completion(header())], "0.02", ("match", 1)),
    ("masked tier2 after a failed check", {"conf": 0.5}, [completion(header(gst="35.00"))], "0.02",
     ("human_review", 0)),
    ("failed tier1", {}, [completion(None, finish="length", prompt=1100, out=800, reasoning=800),
                          completion(header())], "0.05", ("match", 2)),
    ("tier1 refusal then tier2 parse failure", {}, [completion(None, refusal="no", prompt=900, out=12),
                                                   completion("not json")], "0.05", ("human_review", 0)),
    ("check 4 to tier2_lines", {"lines": CHECK4_LINES, "content": LINES_PAGE},
     [completion(header()), completion({**header(), "line_items": LINES})], "0.05", ("match", 2)),
    ("api error on tier1", {}, [openai.APIConnectionError(request=SimpleNamespace(method="POST", url="https://x",
                                                                                  headers={})),
                                completion(header())], "0.05", ("match", 2)),
])
def test_replay_reproduces_the_live_pipeline_exactly(tmp_path, name, di_kwargs, llm, cap, expect):
    live, again, replay = live_then_replay(tmp_path, di_kwargs, llm, cap)
    assert (live.decision, live.tier_used) == expect
    assert again.to_dict() == live.to_dict()  # decision, codes, tier, spend, masked actions, budget ledger, trace
    assert replay.fidelity and all(f["exact"] for f in replay.fidelity)


def test_masked_tier2_replay_keeps_spend_and_mask(tmp_path):
    # GST 35.00 fails checks 1 and 2, so the escalation is not confidence only and the mask goes to review.
    live, again, _ = live_then_replay(tmp_path, {"conf": 0.5}, [completion(header(gst="35.00"))], "0.02")
    assert again.budget["masked_actions"] == ["tier2"] and again.reason_codes == ["budget_exhausted"]
    assert again.budget["spent"] == live.budget["spent"]


def test_check4_replay_uses_tier2_lines(tmp_path):
    _, again, replay = live_then_replay(tmp_path, {"lines": CHECK4_LINES},
                                        [completion(header()), completion({**header(), "line_items": LINES})], "0.05")
    assert [t["step"] for t in again.extraction_trace] == ["docintel", "tier1", "tier2_lines"]
    assert replay.fidelity[-1]["recorded_kind"] == "tier2_lines"


# ------------------------------------------------------------------ collection

def two_docs():
    return [spec(1), spec(2, conf=0.5)]


def test_collection_records_both_tiers_on_every_document(tmp_path):
    specs = two_docs()
    data = write_dataset(tmp_path, specs)
    clients = Clients(tmp_path, specs)
    rc, out = collect(tmp_path, data, clients)
    assert rc == 0, out
    recs = records(tmp_path / "col")
    assert [r["doc_id"] for r in recs] == ["doc_0001", "doc_0002"]
    assert [[c["kind"] for c in r["calls"]] for r in recs] == [["tier1", "tier2"], ["tier1", "tier2"]]
    first, second = recs
    assert first["calls"][1]["reasons"] == ["evaluation_second_read"] and first["default_escalates"] is False
    assert second["default_escalates"] is True
    assert second["default_escalation_reasons"][0].startswith("low_di_confidence:")
    assert first["di"]["content"] and first["di"]["fields"]["total"]["value"] == {"t": "decimal", "v": "330.0"}
    assert len(clients.oa.requests) == 4 and clients.di.calls == 2
    m = json.loads((tmp_path / "col" / "manifest.json").read_text(encoding="utf-8"))
    for key in ("collection_id", "prompt_fingerprint", "deployments", "pricing", "routing", "python", "packages",
                "ledger_sha256", "ground_truth_sha256", "git", "created_at"):
        assert key in m
    assert m["git"] == GIT_CLEAN
    spend = [json.loads(x) for x in (tmp_path / "col" / "spend.jsonl").read_text().splitlines()]
    assert [x["kind"] for x in spend] == ["docintel", "tier1", "tier2"] * 2
    for word in ("accuracy", "correct", "agrees", "DIFFERS", "ground truth", "expected_decision", "mismatch"):
        assert word not in out  # run-level stats only


def test_tier2_lines_is_recorded_when_tier1_fails_check_4(tmp_path):
    specs = [spec(1, lines=CHECK4_LINES)]
    data = write_dataset(tmp_path, specs)
    rc, _ = collect(tmp_path, data, Clients(tmp_path, specs))
    rec = records(tmp_path / "col")[0]
    assert rc == 0 and [c["kind"] for c in rec["calls"]] == ["tier1", "tier2_lines"]
    assert any(r.startswith("internal_check_4_failed") for r in rec["calls"][1]["reasons"])


def test_resume_skips_completed_documents(tmp_path):
    specs = two_docs()
    data = write_dataset(tmp_path, specs)
    clients = Clients(tmp_path, specs)
    rc, _ = collect(tmp_path, data, clients, limit=1)
    assert rc == 0 and len(records(tmp_path / "col")) == 1
    rc, out = collect(tmp_path, data, clients)
    assert rc == 0 and [r["doc_id"] for r in records(tmp_path / "col")] == ["doc_0001", "doc_0002"]
    assert len(clients.oa.requests) == 4  # doc_0001 was not called again
    rc, out = collect(tmp_path, data, clients)
    assert rc == 0 and "Nothing to collect" in out and len(clients.oa.requests) == 4


@pytest.mark.parametrize("key, value", [("prompt_fingerprint", "0" * 64),
                                        ("deployments", {"tier1": "other", "tier2": "gpt-5", "docintel": "x"})])
def test_resume_refuses_a_changed_fingerprint_or_deployment(tmp_path, key, value):
    specs = two_docs()
    data = write_dataset(tmp_path, specs)
    clients = Clients(tmp_path, specs)
    collect(tmp_path, data, clients, limit=1)
    mf = tmp_path / "col" / "manifest.json"
    m = json.loads(mf.read_text(encoding="utf-8"))
    m[key] = value
    mf.write_text(json.dumps(m), encoding="utf-8")
    rc, out = collect(tmp_path, data, clients)
    assert rc == 2 and "refusing to resume" in out and key in out
    assert len(clients.oa.requests) == 2


def test_dirty_tree_is_refused_unless_allowed(tmp_path):
    specs = two_docs()
    data = write_dataset(tmp_path, specs)
    clients = Clients(tmp_path, specs)
    rc, out = collect(tmp_path, data, clients, git_state=lambda: {"commit": "abc", "dirty": True})
    assert rc == 2 and "dirty" in out and clients.made == 0 and not (tmp_path / "col" / "manifest.json").exists()
    rc, _ = collect(tmp_path, data, clients, git_state=lambda: {"commit": "abc", "dirty": True}, allow_dirty=True)
    assert rc == 0


def test_dirty_flag_comes_from_a_read_only_git_call():
    import inspect

    from docagent.runner import _git_state
    assert "--no-optional-locks" in inspect.getsource(_git_state)


def test_second_concurrent_run_is_refused(tmp_path):
    specs = two_docs()
    data = write_dataset(tmp_path, specs)
    clients = Clients(tmp_path, specs)
    (tmp_path / "col").mkdir()
    (tmp_path / "col" / ".lock").write_text("pid 99999")
    rc, out = collect(tmp_path, data, clients)
    assert rc == 2 and "locked by another collector" in out and clients.made == 0
    assert (tmp_path / "col" / ".lock").exists()  # someone else's lock is never removed


def test_lock_is_released_after_a_run(tmp_path):
    specs = [spec(1)]
    data = write_dataset(tmp_path, specs)
    collect(tmp_path, data, Clients(tmp_path, specs))
    assert not (tmp_path / "col" / ".lock").exists()


def test_spend_ceiling_aborts_cleanly_and_resumes(tmp_path):
    specs = two_docs()
    data = write_dataset(tmp_path, specs)
    clients = Clients(tmp_path, specs)
    # Worst cases: tier1 0.001875, tier2 about 0.02293. Actuals: tier1 0.000365, tier2 0.001825.
    # doc_0001 Tier 2 needs 0.000365 + 0.02293 = 0.0233, doc_0002 Tier 2 needs 0.002555 + 0.02294 = 0.0255.
    rc, out = collect(tmp_path, data, clients, max_usd="0.0245")
    assert rc == 3 and "Stopped before doc_0002" in out and "resumable" in out
    assert [r["doc_id"] for r in records(tmp_path / "col")] == ["doc_0001"]
    billed = collect_mod.billed_model_spend(tmp_path / "col")
    assert billed == D("0.002555") and billed <= D("0.0245")
    spend = [json.loads(x) for x in (tmp_path / "col" / "spend.jsonl").read_text().splitlines()]
    assert [(x["doc_id"], x["kind"]) for x in spend][-1] == ("doc_0002", "tier1")  # the partial document counts
    assert not (tmp_path / "col" / ".lock").exists()
    clients.oa.responses.insert(0, specs[1]["t1"])  # doc_0002's Tier 1 is called again on resume
    rc, out = collect(tmp_path, data, clients, max_usd="1.00")
    assert rc == 0 and [r["doc_id"] for r in records(tmp_path / "col")] == ["doc_0001", "doc_0002"]


def test_too_many_new_di_pages_is_refused(tmp_path):
    specs = two_docs()
    data = write_dataset(tmp_path, specs)
    clients = Clients(tmp_path, specs)
    rc, out = collect(tmp_path, data, clients, max_new_di_pages=1)
    assert rc == 2 and "2 new Document Intelligence pages" in out and clients.made == 0


def test_dry_run_makes_no_calls_and_prints_the_plan(tmp_path):
    specs = two_docs()
    data = write_dataset(tmp_path, specs)

    def never():
        raise AssertionError("dry run must not build clients")

    lines: list[str] = []
    rc = run_collection(data, tmp_path / "col", settings=SETTINGS, dry_run=True, make_clients=never,
                        di_cache_dir=tmp_path / "di", git_state=lambda: {"commit": "x", "dirty": True},
                        say=lines.append)
    out = "\n".join(lines)
    assert rc == 0 and "Dry run" in out and "2 new live pages" in out and "worst-case model spend" in out
    assert not (tmp_path / "col").exists()


def test_collection_never_reads_ground_truth(tmp_path, monkeypatch):
    specs = two_docs()
    data = write_dataset(tmp_path, specs, ground_truth=False)
    (data / "splits.json").write_text(json.dumps({"ground_truth_sha256": "x", "splits": {
        "doc_0001": "dev", "doc_0002": "test"}}))
    real_open = Path.read_text

    def guarded(self, *a, **k):
        assert self.name != "ground_truth.jsonl", "collection read ground truth"
        return real_open(self, *a, **k)

    monkeypatch.setattr(Path, "read_text", guarded)
    rc, out = collect(tmp_path, data, Clients(tmp_path, specs), split="dev")
    assert rc == 0, out
    assert [r["doc_id"] for r in records(tmp_path / "col")] == ["doc_0001"]
    m = json.loads((tmp_path / "col" / "manifest.json").read_bytes())
    assert m["ground_truth_sha256"] is None


def test_split_filter_needs_the_label_free_index(tmp_path):
    specs = [spec(1)]
    data = write_dataset(tmp_path, specs, ground_truth=False)
    rc, out = collect(tmp_path, data, Clients(tmp_path, specs), split="dev")
    assert rc == 2 and "python -m docagent.splits" in out


def test_split_index_holds_no_labels(tmp_path):
    from docagent.splits import read_split_index, write_split_index
    data = write_dataset(tmp_path, [spec(1)])
    path = write_split_index(data)
    text = path.read_text(encoding="utf-8")
    assert "expected" not in text and "match" not in text
    assert read_split_index(data) == {"doc_0001": "dev"}


def test_collect_module_never_names_ground_truth_fields():
    import inspect
    src = inspect.getsource(collect_mod)
    for word in ("expected_fields", "expected_decision", "expected_reason_codes", "ground_truth.jsonl"):
        assert word not in src


# ------------------------------------------------------------------- policies

@pytest.fixture
def policy_collection(tmp_path):
    """doc 1 clean; doc 2 all DI low confidence; doc 3 Tier 1 GST wrong (check 1 and 2 fail), DI right;
    doc 4 only vendor name low confidence."""
    specs = [
        spec(1),
        spec(2, conf=0.5),
        spec(3, t1={"gst": "35.00"}),
        spec(4, di_extra={"VendorName": s("Wattlebird Office Supplies Pty Ltd", 0.6)}),
    ]
    data = write_dataset(tmp_path, specs)
    rc, out = collect(tmp_path, data, Clients(tmp_path, specs))
    assert rc == 0, out
    return Collection.load(tmp_path / "col"), data


def outcome(run):
    return {d.doc_id: (d.decision.decision, d.decision.reason_codes, d.decision.tier_used) for d in run.docs}


MATCH1, MATCH2 = ("match", [], 1), ("match", [], 2)
BUDGET = ("human_review", ["budget_exhausted"], 0)


@pytest.mark.parametrize("policy, cap, expected", [
    ("routed", "0.05", {"doc_0001": MATCH1, "doc_0002": MATCH2, "doc_0003": MATCH2, "doc_0004": MATCH2}),
    ("tier1_only", "0.05", {"doc_0001": MATCH1, "doc_0002": MATCH1,
                            "doc_0003": ("human_review", ["internal_check_failed"], 0), "doc_0004": MATCH1}),
    ("tier2_only", "0.05", {"doc_0001": MATCH2, "doc_0002": MATCH2, "doc_0003": MATCH2, "doc_0004": MATCH2}),
    ("di_only", "0.05", {"doc_0001": ("match", [], 0), "doc_0002": ("match", [], 0), "doc_0003": ("match", [], 0),
                         "doc_0004": ("match", [], 0)}),
    # routed is the default since step 12e (threshold 0.70, PO rule, fallback): confidence-only masks fall back.
    ("routed", "0.02", {"doc_0001": MATCH1, "doc_0002": MATCH1, "doc_0003": BUDGET, "doc_0004": MATCH1}),
    ("routed_old_default", "0.02", {"doc_0001": MATCH1, "doc_0002": BUDGET, "doc_0003": BUDGET, "doc_0004": BUDGET}),
    ("routed_old_default", "0.05", {"doc_0001": MATCH1, "doc_0002": MATCH2, "doc_0003": MATCH2,
                                    "doc_0004": MATCH2}),
    ("routed_fallback", "0.02", {"doc_0001": MATCH1, "doc_0002": MATCH1, "doc_0003": BUDGET, "doc_0004": MATCH1}),
    ("routed_fallback", "0.05", {"doc_0001": MATCH1, "doc_0002": MATCH2, "doc_0003": MATCH2, "doc_0004": MATCH2}),
    ("routed_vendor_noncritical", "0.05", {"doc_0001": MATCH1, "doc_0002": MATCH2, "doc_0003": MATCH2,
                                           "doc_0004": MATCH1}),
])
def test_each_policy_gives_the_hand_calculated_decision(policy_collection, policy, cap, expected):
    col, data = policy_collection
    run = run_replay(col, data, "dev", policy, cap)
    assert outcome(run) == expected
    assert run.missing == []


def test_fallback_records_why_tier1_was_accepted(policy_collection):
    col, data = policy_collection
    run = run_replay(col, data, "dev", "routed_fallback", "0.02")
    doc2 = next(d for d in run.docs if d.doc_id == "doc_0002")
    assert "tier2_masked:accepted_tier1" in doc2.extraction.escalation_reasons
    assert doc2.decision.budget["masked_actions"] == ["tier2"]


def test_replay_marks_reason_text_changes_as_approximate(policy_collection):
    col, data = policy_collection
    routed = run_replay(col, data, "dev", "routed", "0.05")
    assert routed.approx_calls == 0  # default config: every request is the one recorded
    t2only = run_replay(col, data, "dev", "tier2_only", "0.05")
    assert t2only.approx_calls == 4  # no Tier 1, so the reason text differs from what was recorded


def test_threshold_parameter_works_on_any_policy(policy_collection):
    col, data = policy_collection
    run = run_replay(col, data, "dev", make_policy("routed", threshold=0.4), "0.05")
    assert outcome(run)["doc_0002"] == MATCH1  # 0.5 is no longer low
    run = run_replay(col, data, "dev", make_policy("routed", critical_fields=("total",)), "0.05")
    assert outcome(run)["doc_0004"] == MATCH1
    with pytest.raises(ValueError):
        make_policy("nope")
    with pytest.raises(ValueError):
        make_policy("routed", critical_fields=("colour",))


def test_blind_mode_lets_spend_pass_the_cap(policy_collection):
    col, data = policy_collection
    # 0.0105 leaves 0.0005 after the DI page: no model call fits its worst case, but Tier 1 alone costs
    # 0.000365 and stays under, while Tier 1 plus Tier 2 (0.00219) goes over.
    run = run_replay(col, data, "dev", "routed", "0.0105", enforce=False)
    assert sum(d.decision.budget["over_cap"] for d in run.docs) == 3
    enforced = run_replay(col, data, "dev", "routed", "0.0105")
    assert sum(d.decision.budget["over_cap"] for d in enforced.docs) == 0
    assert all(not d.decision.budget["masked_actions"] for d in run.docs)


def test_replay_refuses_a_changed_pdf(policy_collection):
    col, data = policy_collection
    (data / "invoices" / "doc_0001.pdf").write_bytes(b"changed")
    from docagent.extraction.providers import ReplayError
    with pytest.raises(ReplayError):
        run_replay(col, data, "dev", "routed", "0.05")


def test_all_policies_are_listed():
    assert list(POLICIES) == ["routed", "tier1_only", "tier2_only", "di_only", "routed_fallback",
                              "routed_vendor_noncritical", "routed_old_default",
                              "routed_t90", "routed_t90_po", "routed_t80", "routed_t80_po",
                              "routed_t70", "routed_t70_po", "routed_t60", "routed_t60_po"]
