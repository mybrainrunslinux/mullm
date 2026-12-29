"""Offline policy statistics are distinct from measured model-quality claims."""
import builtins
import copy
import json
import os
from pathlib import Path

import pytest
from pydantic import ValidationError

from router.evaluate_classifier import EvaluationData, evaluate, load_data, main, query_fingerprint

FIXTURE = Path(__file__).parent / "data" / "classifier_comparison_synthetic.json"


@pytest.fixture
def raw():
    return json.loads(FIXTURE.read_text())


def test_comparison_handles_abstention_critical_misroutes_and_paired_evidence():
    data, digest = load_data(FIXTURE)
    report = evaluate(data, source_sha256=digest)
    baseline, candidate = report["metrics"]["baseline"], report["metrics"]["candidate"]
    assert report["source_sha256"] == digest
    assert report["split_check"]["train"] == 2
    assert report["split_check"]["heldout"] == 4
    assert baseline["coverage"] == 1
    assert candidate["coverage"] == 0.75
    assert candidate["abstained"] == 1
    assert candidate["category_accuracy_on_covered"] == pytest.approx(2 / 3)
    assert candidate["correct_decisions_per_input"] == 0.5
    assert baseline["critical"]["misroutes"] == candidate["critical"]["misroutes"] == 1
    assert candidate["critical"]["covered"] == 2
    assert report["review_signals"]["critical_coverage_decreased"] is True
    assert candidate["per_class"]["research"]["coverage"] == 0.5
    assert candidate["classifier_latency_ms"]["p95"] == 8
    assert report["decisions"]["changed"] == 3
    assert report["decisions"]["gained_correct"] == report["decisions"]["lost_correct"] == 1
    paired = report["paired_measurements"]["observed"]
    assert paired["cost_usd_candidate_minus_baseline"]["samples"] == 2
    assert paired["cost_usd_candidate_minus_baseline"]["total"] == pytest.approx(-0.02)
    assert paired["outcomes"]["baseline_passed"] == 1
    assert paired["outcomes"]["candidate_passed"] == 2
    assert report["promotion"] == {"promoted": False, "automatic_promotion": False, "status": "manual_review_required"}
    assert report["review_signals"]["synthetic_only"] is True


def test_unknown_outcome_and_estimated_cost_are_never_filled_in():
    data, _ = load_data(FIXTURE)
    report = evaluate(data)
    candidate = report["metrics"]["candidate"]
    assert candidate["observed"]["outcome"]["samples"] == 2
    assert candidate["observed"]["cost_usd"]["samples"] == 2
    assert candidate["observed"]["cost_usd"]["total"] == 0.01
    assert candidate["estimated"]["cost_usd"]["samples"] == 1
    assert candidate["estimated"]["cost_usd"]["total"] == 0.004
    assert "outcome" not in candidate["estimated"]
    assert candidate["observed"]["cost_of_pass"]["usd_per_pass"] == 0.005
    assert report["metrics"]["baseline"]["observed"]["cost_of_pass"]["usd_per_pass"] == 0.025
    assert report["paired_measurements"]["estimated"]["cost_usd_candidate_minus_baseline"]["samples"] == 0


def test_entirely_abstaining_candidate_cannot_look_like_full_safe_coverage(raw):
    for case in raw["records"]:
        if case["split"] == "heldout":
            case["candidate"] = {"abstained": True}
    report = evaluate(EvaluationData.model_validate(raw))
    candidate = report["metrics"]["candidate"]
    assert candidate["coverage"] == 0
    assert candidate["decision_accuracy_on_covered"] is None
    assert candidate["critical"]["misroute_rate_on_covered"] is None
    assert candidate["observed"]["outcome"]["pass_rate"] is None
    assert candidate["observed"]["cost_of_pass"]["usd_per_pass"] is None
    assert report["review_signals"]["critical_coverage_decreased"] is True
    assert report["promotion"]["promoted"] is False


def test_failed_attempt_costs_remain_in_cost_of_pass(raw):
    report = evaluate(EvaluationData.model_validate(raw))
    cost = report["metrics"]["baseline"]["observed"]["cost_of_pass"]
    assert cost == {"samples_with_cost_and_outcome": 4, "passed": 2, "usd_per_pass": 0.025}
    for case in raw["records"]:
        if case.get("baseline", {}).get("observed"):
            case["baseline"]["observed"]["success"] = False
    report = evaluate(EvaluationData.model_validate(raw))
    assert report["metrics"]["baseline"]["observed"]["cost_of_pass"]["usd_per_pass"] is None


def test_group_leakage_is_rejected_before_any_metrics(raw):
    raw["records"][2]["group_id"] = raw["records"][0]["group_id"]
    with pytest.raises(ValidationError, match="group leakage"):
        EvaluationData.model_validate(raw)


def test_normalized_query_leakage_and_duplicate_weighting_are_rejected(raw):
    raw["records"][2]["query"] = "  ADD A UNIT TEST\nfor the csv reader  "
    with pytest.raises(ValidationError, match="input leakage"):
        EvaluationData.model_validate(raw)
    raw["records"][2]["split"] = "train"
    with pytest.raises(ValidationError, match="overweight"):
        EvaluationData.model_validate(raw)
    assert query_fingerprint("Ｆｉｘ　ｔｅｓｔ") == query_fingerprint("fix test")


def test_query_hash_matches_text_and_opaque_inputs_are_disclosed(raw):
    raw["records"][0]["query_sha256"] = "0" * 64
    with pytest.raises(ValidationError, match="does not match"):
        EvaluationData.model_validate(raw)
    raw["records"][0].pop("query")
    report = evaluate(EvaluationData.model_validate(raw))
    assert report["split_check"]["input_hashes_unverifiable_without_text"] == 1
    assert "Look up the private project code" not in json.dumps(report)


@pytest.mark.parametrize("change", [
    {"confidence": float("nan")}, {"confidence": float("inf")}, {"confidence": 1.01},
    {"complexity": True}, {"complexity": 6}, {"category": "unknown"},
    {"classifier_latency_ms": -1}, {"classifier_latency_ms": True},
    {"observed": {"evidence_id": "test", "cost_usd": -0.1}},
    {"observed": {"evidence_id": "test", "success": "true"}},
    {"estimated": {"basis": "test", "success": True}},
])
def test_invalid_predictions_are_rejected(raw, change):
    raw["records"][2]["candidate"].update(change)
    with pytest.raises(ValidationError):
        EvaluationData.model_validate(raw)


def test_abstention_cannot_invent_a_fallback_result(raw):
    raw["records"][3]["candidate"]["observed"] = {"evidence_id": "fake", "success": True}
    with pytest.raises(ValidationError, match="no inferred downstream outcome"):
        EvaluationData.model_validate(raw)


def test_missing_tier_is_reported_as_unverified_policy(raw):
    raw["records"][4]["candidate"].pop("tier")
    report = evaluate(EvaluationData.model_validate(raw))
    assert report["metrics"]["candidate"]["critical"]["unverified_tiers"] == 1
    assert report["metrics"]["candidate"]["critical"]["misroutes"] == 0
    assert report["metrics"]["candidate"]["critical"]["misroute_rate_on_covered"] is None
    assert report["review_signals"]["critical_policy_checks_unverified"] is True


@pytest.mark.parametrize("use_forbidden_tiers", [True, False])
def test_missing_required_tier_cannot_look_like_zero_critical_error(raw, use_forbidden_tiers):
    case = raw["records"][4]
    raw["evidence_kind"] = "recorded"
    raw["records"] = [case]
    case["candidate"] = {"category": "lookup", "complexity": 1}
    if not use_forbidden_tiers:
        case["critical"] = True
        case["expected"].pop("forbidden_tiers")
    report = evaluate(EvaluationData.model_validate(raw))
    critical = report["metrics"]["candidate"]["critical"]
    assert critical["samples"] == critical["covered"] == critical["unverified_tiers"] == 1
    assert critical["abstained"] == 0
    assert critical["misroute_rate_on_covered"] is None
    assert report["metrics"]["baseline"]["critical"]["misroute_rate_on_covered"] == 0
    assert report["review_signals"]["critical_policy_checks_unverified"] is True
    assert report["promotion"]["promoted"] is False


def test_absent_training_manifest_is_not_claimed_as_verified_split(raw):
    raw["records"] = [case for case in raw["records"] if case["split"] == "heldout"]
    report = evaluate(EvaluationData.model_validate(raw))
    assert report["split_check"]["status"] == "training_manifest_not_supplied"


def test_cli_never_imports_inference_or_ml_and_preserves_existing_reports(tmp_path, monkeypatch, capsys):
    original_import = builtins.__import__

    def restricted_import(name, *args, **kwargs):
        if name.split(".")[0] in {"httpx", "torch", "transformers", "onnxruntime"} or name in {"router.intent", "router.config"}:
            pytest.fail("Evaluation must not import inference, ML or runtime configuration")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", restricted_import)
    target = tmp_path / "report.json"
    assert main(["--data", str(FIXTURE), "--output", str(target)]) == 0
    before = target.read_bytes()
    assert json.loads(before)["promotion"]["promoted"] is False
    with pytest.raises(SystemExit) as exc:
        main(["--data", str(FIXTURE), "--output", str(target)])
    assert exc.value.code == 2
    assert target.read_bytes() == before
    assert "File exists" in capsys.readouterr().err


def test_input_parser_rejects_duplicate_keys(tmp_path):
    path = tmp_path / "duplicate.json"
    path.write_text('{"schema_version": 1, "schema_version": 2}')
    with pytest.raises(ValueError, match="Duplicate JSON key"):
        load_data(path)


def test_input_symlink_to_selected_regular_file_is_allowed(tmp_path):
    source = tmp_path / "source.json"
    source.write_bytes(FIXTURE.read_bytes())
    link = tmp_path / "selected.json"
    link.symlink_to(source)
    assert load_data(link) == load_data(source)


@pytest.mark.skipif(not hasattr(os, "mkfifo") or not hasattr(os, "O_NONBLOCK"),
                    reason="Nonblocking FIFO race protection applies on POSIX")
def test_opened_descriptor_rejects_file_swapped_for_fifo(tmp_path, monkeypatch):
    import router.evaluate_classifier as evaluation

    source = tmp_path / "input.json"
    source.write_bytes(FIXTURE.read_bytes())
    real_open = os.open

    def swapped_open(path, flags, *args, **kwargs):
        assert flags & os.O_NONBLOCK, "A regular-to-FIFO swap must not block the open"
        if Path(path) == source:
            source.unlink()
            os.mkfifo(source)
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(evaluation.os, "open", swapped_open)
    with pytest.raises(ValueError, match="regular JSON file"):
        load_data(source)


def test_input_read_limit_handles_growth_after_descriptor_check(tmp_path, monkeypatch):
    import router.evaluate_classifier as evaluation

    source = tmp_path / "input.json"
    source.write_bytes(b"x" * 65)
    real_fstat = os.fstat

    def before_growth(descriptor):
        info = list(real_fstat(descriptor))
        info[6] = 0  # File grew after its size was read.
        return os.stat_result(info)

    monkeypatch.setattr(evaluation, "MAX_DATA_BYTES", 64)
    monkeypatch.setattr(evaluation.os, "fstat", before_growth)
    with pytest.raises(ValueError, match="exceeds 64 bytes"):
        load_data(source)


@pytest.mark.parametrize("kind", ["unknown_key", "duplicate_key", "duplicate_id", "group_leakage"])
def test_malformed_input_diagnostics_never_echo_keys_or_validator_values(raw, tmp_path, capsys, kind):
    secret = "PRIVATE_DIAGNOSTIC_SENTINEL"
    if kind == "unknown_key":
        raw[secret] = "value"
    elif kind == "duplicate_id":
        raw["records"][0]["id"] = raw["records"][2]["id"] = secret
    elif kind == "group_leakage":
        raw["records"][0]["group_id"] = raw["records"][2]["group_id"] = secret
    content = f'{{"{secret}": 1, "{secret}": 2}}' if kind == "duplicate_key" else json.dumps(raw)
    source = tmp_path / "input.json"
    source.write_text(content)
    with pytest.raises(SystemExit) as exc:
        main(["--data", str(source)])
    assert exc.value.code == 2
    captured = capsys.readouterr()
    assert secret not in captured.err
    assert secret not in captured.out


def test_successful_report_exit_is_never_promotion(raw, tmp_path, capsys):
    for case in raw["records"]:
        if case["split"] == "heldout":
            case["candidate"] = {"category": "note", "complexity": 1, "tier": "cloud_full"}
    source = tmp_path / "input.json"
    source.write_text(json.dumps(raw))
    assert main(["--data", str(source)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["review_signals"]["critical_misroutes_increased"] is True
    assert report["promotion"] == {"promoted": False, "automatic_promotion": False, "status": "manual_review_required"}


def test_invalid_cli_input_does_not_echo_private_query(raw, tmp_path, capsys):
    case = copy.deepcopy(raw["records"][2])
    case["query"] = "PRIVATE TEXT DO NOT LOG"
    case["candidate"]["complexity"] = 99
    raw["records"][2] = case
    path = tmp_path / "invalid.json"
    path.write_text(json.dumps(raw))
    with pytest.raises(SystemExit):
        main(["--data", str(path)])
    error = capsys.readouterr().err
    assert "PRIVATE TEXT DO NOT LOG" not in error
    assert "complexity" in error
