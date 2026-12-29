# Offline classifier and policy comparison

The 1.1 development branch can compare explicitly recorded predictions from a
baseline and a candidate on the same reviewed inputs:

```bash
python -m router.evaluate_classifier \
  --data tests/data/classifier_comparison_synthetic.json

# Creates a new report; refuses to overwrite an existing file.
python -m router.evaluate_classifier --data comparison.json --output report.json
```

This command performs CPU-only validation and arithmetic. It does not load a
model, call the running server, download weights, replay tools, train a
classifier, change configuration or promote a candidate. The bundled fixture is
entirely synthetic, including its example measurements. Its results test report
behavior and provide no evidence that a learned classifier improves muLLM.

Exit status 0 means the report was generated, including when a candidate regresses.
It never means promotion or approval. Invalid input and file errors exit with
status 2. Malformed-input diagnostics show only safe schema fields, row indices
and error counts, without arbitrary input keys or validator values.

Input paths are explicitly selected local CLI files, not sandboxed repository
paths. Intentional symlinks to regular files are allowed. The reader validates the
opened file descriptor, uses nonblocking open where supported so a swapped FIFO
cannot stall it, and enforces the 8 MiB read limit. These descriptor checks have
CPU-only Linux coverage; native Windows behavior still needs validation.

## Input contract

The JSON file identifies both policies by name and revision, names the label
source, declares `evidence_kind` as `recorded` or `synthetic`, and supplies records:

```json
{
  "schema_version": 1,
  "evidence_kind": "recorded",
  "label_source": "Independent review of redacted tasks; acceptance evidence retained locally",
  "baseline": {"name": "current-policy", "revision": "record-the-exact-version"},
  "candidate": {"name": "candidate-policy", "revision": "record-the-exact-version"},
  "records": [
    {
      "id": "opaque-case-id",
      "group_id": "opaque-task-family-id",
      "split": "heldout",
      "query": "Complete input, including relevant conversation context",
      "expected": {
        "category": "code",
        "complexity": 3,
        "acceptable_tiers": ["local_multi"],
        "forbidden_tiers": ["cloud_cheap", "cloud_full", "cloud_power"]
      },
      "critical": true,
      "baseline": {
        "category": "code", "complexity": 3,
        "tier": "local_multi", "confidence": 0.8
      },
      "candidate": {"abstained": true, "confidence": 0.4}
    }
  ]
}
```

This is a schema example, not a labeled benchmark. Use actual reviewed labels in
your dataset. Training records use `split: "train"`; predictions are optional for
those rows and never contribute to reported quality. Held-out records require
both policy predictions. Allowed categories and tiers come from muLLM's existing
`IntentCategory` and `TierLabel` enums. Complexity is an integer from 1 to 5.

`critical: true` marks a case where an accepted incorrect decision is a critical
misroute. A selected forbidden tier is also a critical misroute, independently of
the category. Required but missing complexity or tier predictions are not counted
as correct decisions. Missing tiers on policy-constrained cases are reported as
unverified, rather than assumed safe. If a critical case lacks required tier
evidence, its policy's critical misroute rate is withheld (`null`), an explicit
review signal is set, and raw error/coverage/unknown counts remain visible.
These are evaluation labels; they do not
replace runtime authorization or spending controls.

Record abstention explicitly after applying the policy's documented confidence
threshold or validation rules. An abstaining prediction has no category,
complexity, tier or downstream outcome. Its classifier latency can still be
recorded. The evaluator does not invent a fallback execution or tune thresholds
on held-out labels. Compare a full fallback policy by recording its actual final
prediction as a separate candidate.

To omit raw text, provide `query_sha256` from
`router.evaluate_classifier.query_fingerprint(full_input)`. The function normalizes
Unicode, case and whitespace before hashing. If both text and hash are present,
they must match. Use opaque IDs and redacted content; a hash is an identifier, not
anonymization. The report excludes query text and includes at most 50 changed IDs.
Hash-only records are counted as unverifiable without their source text.

## Splits and existing training

Assign all examples from one conversation, repository issue, task family or
generated variant set to the same `group_id`. Reserve whole groups for evaluation
before training. The evaluator rejects groups spanning training and held-out
partitions, normalized exact inputs crossing partitions, duplicate IDs and
duplicate inputs within a partition. Aggregate repeated attempts into one case's
measurements instead of overweighting it with duplicate rows.

The check applies only to the supplied manifest. It cannot detect undisclosed
pretraining data, semantically similar inputs or incorrectly assigned group IDs.
When no training partition is supplied, the report says so; it does not claim a
verified train/held-out boundary.

The existing `router.train_classifier` accepts `query,category` CSV and creates a
per-class random validation split. It does not consume group IDs or this JSON
manifest. Keep the reserved evaluation groups out of that CSV entirely, including
out of scheduled retraining data. Its internal validation score is a training
diagnostic, not a replacement for this independent comparison. The
`router.retrain_scheduler` retains its dry-run default; this evaluator neither
alters its schedule nor changes the active model path.

## Observed evidence and estimates

A non-abstaining prediction can carry either or both of these optional blocks:

```json
{
  "observed": {
    "evidence_id": "accepted-run-42",
    "success": true,
    "cost_usd": 0.002,
    "latency_ms": 850
  },
  "estimated": {
    "basis": "Explicit token estimate at a documented price snapshot",
    "cost_usd": 0.003,
    "latency_ms": 900
  }
}
```

The values above illustrate the schema. Actual `observed` values must come from
retained execution evidence. `success` means independently accepted task outcome,
not a successful HTTP response or the classifier agreeing with its own label.
Cost and latency cover the complete task, including failed attempts, fallback
calls and tools. Record classifier timing separately as `classifier_latency_ms`.
Use the same accounting scope, acceptance criteria and runtime conditions for
both policies; retain hardware/runtime details beside their evidence.

Every field is optional when unknown. Missing values stay unknown: they never
become zero cost, zero latency or success. Estimates require a stated basis and
cannot contain an outcome. A cheaper predicted tier does not establish an
observed cost saving. The report keeps observed and estimated cohorts separate.
Paired differences use only cases with the same measurement present on both
sides and disclose the cohort size; unpaired aggregate rates can cover different
cases and should not be interpreted as a controlled comparison.

[Cost-of-Pass](COST_OF_PASS.md) uses only cases having both observed cost and
observed outcome: total cost, including failures, divided by accepted outcomes.
With no accepted outcome it is unknown, not zero. This remains incomplete if the
input omits retry/tool costs. The evaluator validates the schema, not the truth of
operator-supplied evidence.

The report also provides coverage, abstention, category and complete-decision
accuracy, per-class counts, confusion, critical errors and coverage, complexity
error, and nearest-rank p50/p95 latency. Its confidence bins compare scores to
category accuracy on covered records. Many adapter scores are not probabilities:
this diagnostic alone does not establish calibration or statistical significance.

## Relation to routing replay

`GET /api/routing/replay` is an existing dashboard trace of decisions that actually
ran. It provides useful IDs and routing context for curation. Its category is a
prediction, not an independent label, and it does not provide the outcome of an
unexecuted candidate policy. Some dashboard fields default to success or zero
when absent in the underlying record; confirm the original evidence before
using them as measurements. Its existing `query_hash` need not use this
evaluator's normalization, so do not rename it blindly.

There is deliberately no automatic import from replay into labeled evaluation.
Review/redact selected tasks, assign group IDs, preserve original evidence, and
record candidate predictions under an explicitly authorized offline evaluation.
Comparing stored results never repeats tool writes, messages or purchases.

## Adapter groundwork

| Candidate | Existing interface and proposed offline adapter |
| --- | --- |
| Current rules, DeBERTa and ONNX | Capture the existing classifier's category, complexity and confidence. Record the policy's final tier separately; classification alone does not execute that tier. Retain the current baseline while gathering evidence. |
| Local Kev / System One | `router.decision_classifier` already builds bounded intent/complexity questions and parses their answers. Its existing connection is restricted to literal loopback addresses. Record the exact local checkpoint and policy threshold. The upstream [Kev API](https://github.com/jaredpalmer/kev) distinguishes confidence from a measured accuracy rate; do not interpret the adapter's minimum score as a calibrated probability. |
| GLiNER2 family | The upstream [classification API](https://github.com/fastino-ai/GLiNER2#2-text-classification) supports named label sets and optional confidence. A separately installed local adapter can map intent labels to muLLM categories and validate complexity as a distinct decision. Entity extraction by itself is not routing classification. Pin the exact package/checkpoint revision and abstain on missing/invalid fields. No GLiNER runtime dependency is added here. |
| Qwen 0.5–0.6B | [Qwen2.5-0.5B-Instruct](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct) and [Qwen3-0.6B](https://huggingface.co/Qwen/Qwen3-0.6B) are candidate generative specialists. A local adapter should request bounded structured output, validate enums and field types, and abstain on invalid output. Record decoding/token limits and, for Qwen3, its thinking-mode configuration. Self-reported confidence is not a measured probability. |

The existing external classifier shape is `category`, `complexity`, `confidence`
with optional `keywords`, `needs_web` and `needs_vision`. A future GLiNER/Qwen
gateway can translate into that shape; this comparison utility does not start
one or install it into the request path. It currently evaluates category,
complexity and tier, not tool-ID ranking, entity spans or freshness extraction.
Those require their own reviewed labels and measurements. Keep deterministic
arithmetic, parsing, permissions, credential handling and spend guards outside
learned classifier authority.

Promotion always remains an explicit operator decision. The report records
`promoted: false` and calls out reduced coverage or increased critical errors.
It does not select a winner automatically. Before a future bounded shadow run or
promotion, review representative held-out support, critical misroutes, task
acceptance, cost accounting, latency/resource evidence and a rollback plan. This
change provides comparison groundwork, not claims of trained quality or
enterprise scale.
