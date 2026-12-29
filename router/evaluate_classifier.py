"""Compare explicitly recorded classifier policies offline; never run or promote a model.

Usage: python -m router.evaluate_classifier --data recorded-comparison.json
See docs/CLASSIFIER_EVALUATION.md for labels, grouped splits and measurement scope.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import stat
import unicodedata
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from router.models import IntentCategory, TierLabel

MAX_DATA_BYTES = 8 * 1024 * 1024
Identifier = Annotated[str, Field(min_length=1, max_length=128)]
Measurement = Annotated[float, Field(ge=0, le=1e12, strict=True)]
Level = Annotated[int, Field(ge=1, le=5, strict=True)]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class ModelIdentity(Contract):
    name: Identifier
    revision: Identifier


class Observed(Contract):
    evidence_id: Identifier
    success: bool | None = Field(default=None, strict=True)
    cost_usd: Measurement | None = None
    latency_ms: Measurement | None = None

    @model_validator(mode="after")
    def has_measurement(self):
        if self.success is None and self.cost_usd is None and self.latency_ms is None:
            raise ValueError("Observed evidence requires a recorded measurement")
        return self


class Estimated(Contract):
    basis: Annotated[str, Field(min_length=1, max_length=1000)]
    cost_usd: Measurement | None = None
    latency_ms: Measurement | None = None

    @model_validator(mode="after")
    def has_estimate(self):
        if self.cost_usd is None and self.latency_ms is None:
            raise ValueError("An estimate requires cost or latency")
        return self


class Prediction(Contract):
    category: IntentCategory | None = None
    complexity: Level | None = None
    tier: TierLabel | None = None
    confidence: Annotated[float, Field(ge=0, le=1, strict=True)] | None = None
    abstained: bool = Field(default=False, strict=True)
    classifier_latency_ms: Measurement | None = None
    observed: Observed | None = None
    estimated: Estimated | None = None

    @model_validator(mode="after")
    def valid_decision(self):
        if not self.abstained and self.category is None:
            raise ValueError("A covered prediction requires category")
        if self.abstained and any(value is not None for value in (self.category, self.complexity, self.tier)):
            raise ValueError("Abstention must not claim a category, complexity or executed tier")
        if self.abstained and (self.observed is not None or self.estimated is not None):
            raise ValueError("Abstention has no inferred downstream outcome; record classifier latency separately")
        return self


class Expected(Contract):
    category: IntentCategory
    complexity: Level | None = None
    acceptable_tiers: list[TierLabel] = Field(default_factory=list, max_length=7)
    forbidden_tiers: list[TierLabel] = Field(default_factory=list, max_length=7)

    @model_validator(mode="after")
    def consistent_tiers(self):
        if set(self.acceptable_tiers) & set(self.forbidden_tiers):
            raise ValueError("A tier cannot be both acceptable and forbidden")
        return self


def query_fingerprint(text: str) -> str:
    """Match repeated full inputs after Unicode, case and whitespace normalization."""
    normalized = " ".join(unicodedata.normalize("NFKC", text).casefold().split())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


class RecordedCase(Contract):
    id: Identifier
    group_id: Identifier
    split: Literal["train", "heldout"]
    query: Annotated[str, Field(min_length=1, max_length=32_768)] | None = None
    query_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")] | None = None
    expected: Expected
    critical: bool = Field(default=False, strict=True)
    baseline: Prediction | None = None
    candidate: Prediction | None = None

    @model_validator(mode="after")
    def complete_record(self):
        if self.query is None and self.query_sha256 is None:
            raise ValueError("Record requires full-input query or normalized query_sha256")
        if self.query is not None:
            if not self.query.strip():
                raise ValueError("Query cannot be whitespace only")
            fingerprint = query_fingerprint(self.query)
            if self.query_sha256 is not None and self.query_sha256 != fingerprint:
                raise ValueError("query_sha256 does not match the normalized input")
            self.query_sha256 = fingerprint
        if self.split == "heldout" and (self.baseline is None or self.candidate is None):
            raise ValueError("Heldout records require paired baseline and candidate predictions")
        return self


class EvaluationData(Contract):
    schema_version: Literal[1]
    evidence_kind: Literal["recorded", "synthetic"]
    label_source: Annotated[str, Field(min_length=1, max_length=1000)]
    baseline: ModelIdentity
    candidate: ModelIdentity
    records: list[RecordedCase] = Field(min_length=1, max_length=10_000)

    @model_validator(mode="after")
    def no_split_leakage(self):
        identifiers, inputs, groups = set(), {}, {}
        for case in self.records:
            if case.id in identifiers:
                raise ValueError(f"Duplicate record ID: {case.id}")
            identifiers.add(case.id)
            if case.group_id in groups and groups[case.group_id] != case.split:
                raise ValueError(f"Train/heldout group leakage: {case.group_id}")
            groups[case.group_id] = case.split
            if case.query_sha256 in inputs:
                if inputs[case.query_sha256] != case.split:
                    raise ValueError("Train/heldout input leakage after normalization")
                raise ValueError("Duplicate input would overweight the evaluation; aggregate retries")
            inputs[case.query_sha256] = case.split
        if not any(case.split == "heldout" for case in self.records):
            raise ValueError("Evaluation requires heldout records")
        return self


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def load_data(path: Path) -> tuple[EvaluationData, str]:
    # This is an explicit local CLI path: intentional symlinks are allowed.
    # Check the opened descriptor, and avoid blocking if a FIFO replaces the file.
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("Evaluation input must be a regular JSON file")
        if info.st_size > MAX_DATA_BYTES:
            raise ValueError(f"Evaluation input exceeds {MAX_DATA_BYTES} bytes")
        content = stream.read(MAX_DATA_BYTES + 1)
    if len(content) > MAX_DATA_BYTES:
        raise ValueError(f"Evaluation input exceeds {MAX_DATA_BYTES} bytes")
    raw = json.loads(content, object_pairs_hook=_unique_object)
    return EvaluationData.model_validate(raw), hashlib.sha256(content).hexdigest()


def _ratio(numerator, denominator):
    return numerator / denominator if denominator else None


def _distribution(values: list[float]) -> dict:
    ordered = sorted(values)
    # Nearest-rank percentiles, including singleton cohorts.
    return {"samples": len(values), "total": sum(values) if values else None,
            "mean": _ratio(sum(values), len(values)),
            "p50": ordered[math.ceil(0.50 * len(ordered)) - 1] if ordered else None,
            "p95": ordered[math.ceil(0.95 * len(ordered)) - 1] if ordered else None}


def _correct(case: RecordedCase, prediction: Prediction) -> bool:
    return bool(not prediction.abstained and prediction.category == case.expected.category
                and (case.expected.complexity is None or prediction.complexity == case.expected.complexity)
                and (not case.expected.acceptable_tiers or prediction.tier in case.expected.acceptable_tiers)
                and (not case.expected.forbidden_tiers or prediction.tier is not None)
                and prediction.tier not in case.expected.forbidden_tiers)


def _critical_error(case: RecordedCase, prediction: Prediction) -> bool:
    return bool(not prediction.abstained and (
        (case.critical and not _correct(case, prediction))
        or prediction.tier in case.expected.forbidden_tiers))


def _measurements(predictions: list[Prediction], kind: str) -> dict:
    records = [getattr(prediction, kind) for prediction in predictions
               if getattr(prediction, kind) is not None]
    result = {field: _distribution([getattr(record, field) for record in records
                                   if getattr(record, field) is not None])
              for field in ("cost_usd", "latency_ms")}
    if kind == "observed":
        outcomes = [record.success for record in records if record.success is not None]
        paired = [record for record in records if record.success is not None and record.cost_usd is not None]
        passes = sum(record.success for record in paired)
        result["outcome"] = {"samples": len(outcomes), "passed": sum(outcomes),
                             "pass_rate": _ratio(sum(outcomes), len(outcomes))}
        result["cost_of_pass"] = {"samples_with_cost_and_outcome": len(paired), "passed": passes,
                                  "usd_per_pass": _ratio(sum(record.cost_usd for record in paired), passes)}
    return result


def _policy_metrics(cases: list[RecordedCase], side: str) -> dict:
    predictions = [getattr(case, side) for case in cases]
    covered = [(case, prediction) for case, prediction in zip(cases, predictions, strict=True)
               if not prediction.abstained]
    correct = sum(_correct(case, prediction) for case, prediction in covered)
    critical = [(case, prediction) for case, prediction in zip(cases, predictions, strict=True)
                if case.critical or case.expected.forbidden_tiers]
    critical_covered = sum(not prediction.abstained for _, prediction in critical)
    unverified_tiers = sum(bool(case.expected.acceptable_tiers or case.expected.forbidden_tiers)
                           and not prediction.abstained and prediction.tier is None
                           for case, prediction in critical)
    errors = sum(_critical_error(case, prediction) for case, prediction in critical)
    by_class, confusion = {}, {}
    for case, prediction in zip(cases, predictions, strict=True):
        label = case.expected.category.value
        values = by_class.setdefault(label, {"samples": 0, "covered": 0, "category_correct": 0})
        values["samples"] += 1
        values["covered"] += not prediction.abstained
        values["category_correct"] += prediction.category == case.expected.category
        selected = prediction.category.value if prediction.category is not None else "__abstain__"
        confusion.setdefault(label, {}).setdefault(selected, 0)
        confusion[label][selected] += 1
    for values in by_class.values():
        values["category_accuracy_on_covered"] = _ratio(values["category_correct"], values["covered"])
        values["coverage"] = _ratio(values["covered"], values["samples"])
    calibration = []
    for index in range(10):
        cohort = [(case, prediction) for case, prediction in covered
                  if prediction.confidence is not None and min(9, int(prediction.confidence * 10)) == index]
        if cohort:
            calibration.append({"lower": index / 10, "upper": (index + 1) / 10, "samples": len(cohort),
                                "mean_confidence": sum(prediction.confidence for _, prediction in cohort) / len(cohort),
                                "category_accuracy": sum(case.expected.category == prediction.category
                                                         for case, prediction in cohort) / len(cohort)})
    calibrated_count = sum(bucket["samples"] for bucket in calibration)
    complexity = [(case.expected.complexity, prediction.complexity) for case, prediction in covered
                  if case.expected.complexity is not None and prediction.complexity is not None]
    return {
        "samples": len(cases), "covered": len(covered), "abstained": len(cases) - len(covered),
        "coverage": _ratio(len(covered), len(cases)),
        "category_accuracy_on_covered": _ratio(sum(case.expected.category == prediction.category
                                                  for case, prediction in covered), len(covered)),
        "decision_accuracy_on_covered": _ratio(correct, len(covered)),
        "correct_decisions_per_input": _ratio(correct, len(cases)),
        "critical": {"samples": len(critical), "covered": critical_covered,
                     "abstained": len(critical) - critical_covered, "misroutes": errors,
                     "unverified_tiers": unverified_tiers,
                     "misroute_rate_on_covered": None if unverified_tiers else _ratio(errors, critical_covered)},
        "per_class": by_class, "confusion": confusion,
        "complexity": {"paired_labels": len(complexity),
                       "missing_predictions": sum(case.expected.complexity is not None
                                                  and prediction.complexity is None for case, prediction in covered),
                       "mean_absolute_error": _ratio(sum(abs(expected - actual) for expected, actual in complexity), len(complexity))},
        "confidence_diagnostic": {"samples": calibrated_count, "bins": calibration,
                                  "expected_calibration_error": _ratio(sum(bucket["samples"] * abs(
                                      bucket["mean_confidence"] - bucket["category_accuracy"])
                                      for bucket in calibration), calibrated_count)},
        "classifier_latency_ms": _distribution([prediction.classifier_latency_ms for prediction in predictions
                                                if prediction.classifier_latency_ms is not None]),
        "observed": _measurements(predictions, "observed"),
        "estimated": _measurements(predictions, "estimated"),
    }


def evaluate(data: EvaluationData, *, source_sha256: str | None = None) -> dict:
    """Calculate heldout statistics only; no classifier imports, requests or configuration writes."""
    cases = [case for case in data.records if case.split == "heldout"]
    metrics = {side: _policy_metrics(cases, side) for side in ("baseline", "candidate")}
    paired = {}
    for kind in ("observed", "estimated"):
        paired[kind] = {}
        for field in ("cost_usd", "latency_ms"):
            cohort = [(getattr(case.baseline, kind), getattr(case.candidate, kind)) for case in cases]
            deltas = [getattr(candidate, field) - getattr(baseline, field) for baseline, candidate in cohort
                      if baseline is not None and candidate is not None
                      and getattr(baseline, field) is not None and getattr(candidate, field) is not None]
            paired[kind][field + "_candidate_minus_baseline"] = _distribution(deltas)
    paired_outcomes = [(case.baseline.observed.success, case.candidate.observed.success) for case in cases
                       if case.baseline.observed is not None and case.candidate.observed is not None
                       and case.baseline.observed.success is not None and case.candidate.observed.success is not None]
    paired["observed"]["outcomes"] = {"samples": len(paired_outcomes),
                                       "baseline_passed": sum(baseline for baseline, _ in paired_outcomes),
                                       "candidate_passed": sum(candidate for _, candidate in paired_outcomes),
                                       "candidate_pass_rate_minus_baseline": _ratio(
                                           sum(int(candidate) - int(baseline) for baseline, candidate in paired_outcomes), len(paired_outcomes))}
    def signature(prediction):
        return prediction.category, prediction.complexity, prediction.tier, prediction.abstained

    changed = [case for case in cases if signature(case.baseline) != signature(case.candidate)]
    training = [case for case in data.records if case.split == "train"]
    return {
        "schema_version": 1, "evidence_kind": data.evidence_kind, "source_sha256": source_sha256,
        "label_source": data.label_source,
        "policies": {"baseline": data.baseline.model_dump(), "candidate": data.candidate.model_dump()},
        "split_check": {"provided_records": len(data.records), "train": len(training), "heldout": len(cases),
                        "train_groups": len({case.group_id for case in training}),
                        "heldout_groups": len({case.group_id for case in cases}),
                        "status": "passed_for_supplied_manifest" if training else "training_manifest_not_supplied",
                        "input_hashes_unverifiable_without_text": sum(case.query is None for case in data.records)},
        "metrics": metrics, "paired_measurements": paired,
        "decisions": {"changed": len(changed), "changed_ids_first_50": [case.id for case in changed[:50]],
                      "gained_correct": sum(not _correct(case, case.baseline) and _correct(case, case.candidate) for case in cases),
                      "lost_correct": sum(_correct(case, case.baseline) and not _correct(case, case.candidate) for case in cases)},
        "review_signals": {
            "critical_misroutes_increased": metrics["candidate"]["critical"]["misroutes"] > metrics["baseline"]["critical"]["misroutes"],
            "critical_coverage_decreased": metrics["candidate"]["critical"]["covered"] < metrics["baseline"]["critical"]["covered"],
            "coverage_decreased": metrics["candidate"]["coverage"] < metrics["baseline"]["coverage"],
            "critical_policy_checks_unverified": any(metrics[side]["critical"]["unverified_tiers"]
                                                      for side in ("baseline", "candidate")),
            "synthetic_only": data.evidence_kind == "synthetic",
        },
        "promotion": {"promoted": False, "automatic_promotion": False, "status": "manual_review_required"},
        "limitations": [
            "Synthetic records test report behavior; they do not demonstrate learned quality improvements."
            if data.evidence_kind == "synthetic" else "Recorded evidence and review labels are operator-supplied; their truth is not verified here.",
            "Leakage checks cover only supplied groups and normalized exact inputs, not undisclosed training data or semantic near-duplicates.",
            "Classifier correctness is not task success; unknown outcomes and counterfactual routes are never filled in.",
            "Cost-of-Pass uses only records with both measured cost and outcome and includes their failed attempts.",
            "Confidence diagnostics do not establish calibrated probabilities or statistical significance.",
        ],
    }


def _validation_summary(error: ValidationError) -> str:
    """Expose schema field names and row indices, never arbitrary keys or values."""
    known_fields = set().union(*(model.model_fields for model in (
        EvaluationData, RecordedCase, Expected, Prediction, ModelIdentity, Observed, Estimated)))
    errors = error.errors(include_input=False, include_context=False, include_url=False)
    locations = []
    for item in errors[:10]:
        location = ".".join(str(part) if isinstance(part, int) or part in known_fields
                            else "<unknown-field>" for part in item["loc"])
        locations.append(location or "dataset")
    return f"{len(errors)} validation error(s) at: " + ", ".join(locations)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--output", type=Path, help="Create a new report file; existing files are preserved")
    args = parser.parse_args(argv)
    try:
        data, source_sha256 = load_data(args.data)
        report = evaluate(data, source_sha256=source_sha256)
        content = json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n"
        if args.output:
            with args.output.open("x", encoding="utf-8") as stream:
                stream.write(content)
        else:
            print(content, end="")
    except ValidationError as exc:
        parser.error(_validation_summary(exc))
    except OSError as exc:
        parser.error(exc.strerror or "Evaluation file operation failed")
    except (ValueError, RecursionError):
        parser.error("Invalid evaluation input or report; check JSON syntax, file limits and schema")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
