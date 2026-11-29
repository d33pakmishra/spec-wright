from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from evals import run as eval_run
from evals import splits
from evals.compare import compare
from evals.gold import FILES, GoldRequirement, load_gold
from evals.metrics.graph import prf
from evals.stats import bootstrap_ci, mcnemar_exact, overlap, paired_bootstrap_diff, wilson_interval
from evals.suites import puml_parse
from evals.types import EvalResult, MetricValue
from hypothesis import given
from hypothesis import strategies as st

# ---- statistics ----------------------------------------------------------------------


def test_wilson_matches_known_values() -> None:
    lo, hi = wilson_interval(3, 3)  # the "1 miss out of 3 cosmetic deltas" problem in REVIEW #4
    assert lo == pytest.approx(0.4385, abs=1e-3)
    assert hi == 1.0
    lo, hi = wilson_interval(0, 10)
    assert lo == 0.0
    assert hi == pytest.approx(0.2775, abs=1e-3)
    assert wilson_interval(0, 0) == (0.0, 1.0)


@given(st.integers(min_value=0, max_value=500), st.integers(min_value=0, max_value=500))
def test_wilson_contains_point_estimate_and_is_ordered(k: int, extra: int) -> None:
    n = k + extra
    lo, hi = wilson_interval(k, n)
    assert 0.0 <= lo <= hi <= 1.0
    if n:
        assert lo - 1e-9 <= k / n <= hi + 1e-9


def test_wilson_rejects_bad_counts() -> None:
    with pytest.raises(ValueError, match="0 <= k <= n"):
        wilson_interval(5, 3)


def test_mcnemar_exact() -> None:
    assert mcnemar_exact(0, 0) == 1.0
    assert mcnemar_exact(5, 5) == 1.0
    assert mcnemar_exact(10, 0) == pytest.approx(2 / 1024)
    assert mcnemar_exact(3, 1) == mcnemar_exact(1, 3)


def test_bootstrap_is_deterministic_and_brackets_the_mean() -> None:
    xs = [0.0, 1.0, 1.0, 1.0, 0.0, 1.0, 1.0, 0.0]
    assert bootstrap_ci(xs, seed=1) == bootstrap_ci(xs, seed=1)
    lo, hi = bootstrap_ci(xs, seed=1)
    assert lo <= sum(xs) / len(xs) <= hi
    delta, (dlo, dhi) = paired_bootstrap_diff([1, 1, 1, 0], [0, 0, 1, 0], seed=3)
    assert delta == 0.5
    assert dlo <= delta <= dhi
    assert overlap((0.1, 0.5), (0.4, 0.9))
    assert not overlap((0.1, 0.3), (0.4, 0.9))


# ---- metrics -------------------------------------------------------------------------


def test_prf_edge_cases() -> None:
    assert prf(set(), set()).f1 == 0.0 or prf(set(), set()).recall == 1.0
    r = prf({1, 2, 3}, {2, 3, 4})
    assert (r.tp, r.fp, r.fn) == (2, 1, 1)
    assert r.f1 == pytest.approx(2 / 3)
    assert prf({1}, {1}).f1 == 1.0
    assert prf({1}, set()).precision == 0.0


# ---- splits and gold -----------------------------------------------------------------


def test_split_is_frozen_per_plan() -> None:
    s = splits.load_split()
    assert s["dev"] == ["cart", "coupons", "returns"]
    assert s["test"] == ["payments", "order-management", "checkout"]
    assert splits.split_of("coupons") == "dev"
    assert splits.split_of("payments") == "test"
    with pytest.raises(splits.SplitError):
        splits.split_of("not-a-feature")


def test_overlapping_split_is_rejected(tmp_path: Path) -> None:
    p = tmp_path / "s.yaml"
    p.write_text("dev: [a, b]\ntest: [b]\n")
    with pytest.raises(splits.SplitError, match="both splits"):
        splits.load_split(p)


def test_test_split_needs_flag_reason_and_is_logged(tmp_path: Path) -> None:
    log = tmp_path / "log.jsonl"
    with pytest.raises(splits.SplitError):
        splits.require_test_split_permission(
            allowed=False, reason="x", suite="s", run_id="r", log=log
        )
    with pytest.raises(splits.SplitError):
        splits.require_test_split_permission(
            allowed=True, reason=None, suite="s", run_id="r", log=log
        )
    splits.require_test_split_permission(
        allowed=True, reason="final", suite="s", run_id="r1", log=log
    )
    entry = json.loads(log.read_text().splitlines()[0])
    assert entry["run_id"] == "r1"
    assert entry["reason"] == "final"


def test_runner_refuses_test_split_without_permission() -> None:
    with pytest.raises(splits.SplitError):
        eval_run.main(["--suite", "smoke", "--split", "test"])


def test_shipped_gold_templates_validate_and_contain_no_final_labels() -> None:
    for name, model in FILES.items():
        assert load_gold(name, model) == [], f"{name}: agents must not ship final gold"


def _req(**over: object) -> dict[str, object]:
    base: dict[str, object] = {
        "id": "G1",
        "feature": "cart",
        "split": "dev",
        "statement": "s",
        "source_artifact": "a",
        "source_quote": "q",
    }
    return {**base, **over}


def test_gold_split_must_match_frozen_split() -> None:
    GoldRequirement.model_validate(_req())
    with pytest.raises(ValueError, match="belongs to the dev split"):
        GoldRequirement.model_validate(_req(split="test"))


def test_draft_gold_is_excluded_from_metrics_by_default(tmp_path: Path) -> None:
    f = tmp_path / "requirements.yaml"
    f.write_text(
        yaml.safe_dump({"items": [_req(id="A"), _req(id="B", draft=False)]}), encoding="utf-8"
    )
    assert [g.id for g in load_gold("requirements.yaml", GoldRequirement, gold_dir=tmp_path)] == [
        "B"
    ]
    assert (
        len(load_gold("requirements.yaml", GoldRequirement, include_draft=True, gold_dir=tmp_path))
        == 2
    )


# ---- suite + runner ------------------------------------------------------------------


def test_puml_parse_suite_is_perfect_on_supported_subset() -> None:
    res = puml_parse.run()
    assert res.metrics["node_f1"].value == 1.0
    assert res.metrics["edge_f1"].value == 1.0
    assert res.metrics["include_rejection_rate"].value == 1.0
    assert res.meta["stub"] is False


def test_gate_fails_on_regression_and_on_non_deterministic_metric() -> None:
    res = EvalResult(
        suite="s",
        metrics={"a": MetricValue(value=0.5), "b": MetricValue(value=1.0, deterministic=False)},
    )
    assert eval_run.check_thresholds([res], {"s.a": {"min": 0.9}}) == ["s.a: 0.5000 < min 0.9"]
    assert eval_run.check_thresholds([res], {"s.a": {"min": 0.4}}) == []
    assert "non-deterministic" in eval_run.check_thresholds([res], {"s.b": {"min": 0.1}})[0]
    assert "missing" in eval_run.check_thresholds([res], {"s.zzz": {"min": 0.1}})[0]


def test_smoke_run_writes_summary_and_passes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(eval_run, "RESULTS", tmp_path)
    assert eval_run.main(["--suite", "smoke", "--run-id", "t1"]) == 0
    summary = json.loads((tmp_path / "t1" / "summary.json").read_text())
    assert summary["passed"] is True
    assert "puml_parse" in summary["suites"]
    prov = summary["corpus_provenance"]  # ADR 0003: results must carry the corpus caveat
    assert prov["same_family_as_frontier_generator"] is True
    assert "optimistic" in prov["required_caveat"]
    assert (tmp_path / "t1" / "puml_parse.jsonl").exists()


def test_compare_flags_overlapping_cis() -> None:
    a = {"suites": {"s": {"m": {"value": 0.8, "ci_low": 0.5, "ci_high": 0.95}}}}
    b = {"suites": {"s": {"m": {"value": 0.9, "ci_low": 0.6, "ci_high": 0.99}}}}
    out = compare(a, b)
    assert "+0.1000" in out
    assert "no significant difference" in out


def test_gate_fails_when_a_metric_saw_zero_items() -> None:
    """A smoke gate that passes on no data is worse than no gate."""
    empty = EvalResult(suite="s", metrics={"a": MetricValue(value=1.0, k=0, n=0)})
    out = eval_run.check_thresholds([empty], {"s.a": {"min": 0.9}})
    assert out == ["s.a: evaluated 0 items: a gate must not pass on no data"]


def test_puml_suite_with_no_fixtures_fails_the_gate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(puml_parse, "FIXTURES", tmp_path)
    res = puml_parse.run()
    thresholds = {
        "puml_parse.node_f1": {"min": 0.98},
        "puml_parse.include_rejection_rate": {"min": 1.0},
    }
    assert len(eval_run.check_thresholds([res], thresholds)) == 2


def test_loader_blocks_test_split_unless_a_reason_is_given_and_logs_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    log = tmp_path / "log.jsonl"
    monkeypatch.setattr(splits, "TEST_SPLIT_LOG", log)
    monkeypatch.setattr(
        "evals.gold.require_test_split_permission",
        lambda **kw: splits.require_test_split_permission(**kw, log=log),
    )
    rows = [
        _req(id="D", draft=False),
        _req(id="T", feature="payments", split="test", draft=False),
    ]
    (tmp_path / "requirements.yaml").write_text(yaml.safe_dump({"items": rows}), encoding="utf-8")
    dev = load_gold("requirements.yaml", GoldRequirement, gold_dir=tmp_path)
    assert [g.id for g in dev] == ["D"]  # the default can never return test labels
    assert not log.exists()
    with pytest.raises(splits.SplitError):
        load_gold("requirements.yaml", GoldRequirement, split="test", gold_dir=tmp_path)
    got = load_gold(
        "requirements.yaml",
        GoldRequirement,
        split="test",
        test_split_reason="final report",
        gold_dir=tmp_path,
    )
    assert [g.id for g in got] == ["T"]
    assert json.loads(log.read_text().splitlines()[0])["reason"] == "final report"
