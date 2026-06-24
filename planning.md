# Provenance Guard Planning

This document defines implementation-ready behavior for Milestones 3-5 and will be treated as the source specification before stretch features.

## Detection Signals

### Signal 1: Sentence-Length Burstiness
- What it measures:
  - Variation in sentence length across the sample.
  - Computed from sentence token counts using coefficient of variation (CV = std_dev / mean).
- Why it may differ for human vs AI writing:
  - Human drafting often alternates short and long sentences unpredictably.
  - Many AI outputs (especially generic prompt outputs) are structurally smoother.
- Blind spots:
  - Human formal writing can be intentionally uniform.
  - Prompted AI can imitate high burstiness.
  - Very short submissions (< 4 sentences) are unreliable for this metric.
- Output format:
  - signal_1_score_ai: float in [0, 1], where 1 means "more AI-like by this signal".
  - signal_1_raw_cv: float (for audit/debug visibility).
- Initial mapping from raw CV to AI-likeness:
  - cv <= 0.25 -> 0.85
  - 0.25 < cv < 0.65 -> linear map down to 0.35
  - cv >= 0.65 -> 0.15

### Signal 2: Repetition Pressure + Lexical Diversity
- What it measures:
  - Repetition pressure from repeated 3-grams.
  - Lexical diversity from type-token ratio (TTR).
- Why it may differ for human vs AI writing:
  - AI text often repeats discourse templates and phrase patterns.
  - Human text usually shows noisier local phrasing and uneven reuse.
- Blind spots:
  - Technical writing repeats domain terms naturally.
  - Poems, chants, and rhetorical pieces can intentionally repeat.
  - Human non-native writing may have low TTR and high repetition.
- Output format:
  - signal_2_score_ai: float in [0, 1], where 1 means "more AI-like by this signal".
  - signal_2_raw_repetition_ratio: float.
  - signal_2_raw_ttr: float.
- Initial mapping:
  - repetition_ratio and low TTR are combined:
  - signal_2_score_ai = clamp(0.65 * repetition_ratio_normalized + 0.35 * (1 - ttr_normalized), 0, 1)

### Combined Confidence Score
- Weighted blend:
  - combined_score_ai = 0.45 * signal_1_score_ai + 0.55 * signal_2_score_ai
- Agreement adjustment:
  - If |signal_1_score_ai - signal_2_score_ai| > 0.35, reduce confidence by 0.08 to reflect disagreement.
- Reliability adjustment:
  - If token_count < 80, reduce confidence by 0.12.
- Final output:
  - confidence_ai in [0, 1] after adjustments and clamping.

## Uncertainty Representation

### Meaning of 0.6
- A confidence score of 0.6 means weak-to-moderate evidence toward AI-like patterns, not a definitive attribution.
- In this system, 0.6 must map to the uncertain band unless both signals strongly agree.

### Calibration Strategy
- Phase 1 (pre-calibration in Milestone 4):
  - Rule-based mapping above, fixed thresholds below.
- Phase 2 (post-sample calibration):
  - Run a labeled validation set and re-scale score cutoffs so uncertain captures most near-boundary cases.
- Calibration artifacts logged:
  - scoring_version, threshold_version, and adjustment flags.

### Label Thresholds (Three-way, not binary)
- Likely human: confidence_ai < 0.40
- Uncertain / mixed signals: 0.40 <= confidence_ai <= 0.70
- Likely AI-assisted: confidence_ai > 0.70

These ranges intentionally create a wide uncertain zone to reduce false positives.

## Transparency Label Design

Label text is locked before UI implementation.

### High-confidence AI result
- Label title:
  - Likely AI-Assisted
- Label body:
  - This text shows multiple AI-like writing patterns in our heuristic checks. This is a probabilistic assessment, not proof.

### High-confidence human result
- Label title:
  - Likely Human-Written
- Label body:
  - This text aligns more strongly with human-like variation patterns in our heuristic checks. This is a probabilistic assessment, not proof.

### Uncertain result
- Label title:
  - Uncertain / Mixed Signals
- Label body:
  - The signal results are mixed or near threshold. The system cannot make a strong attribution for this text.

Revision check:
- Labels avoid absolute claims.
- Labels include uncertainty framing.
- Labels are distinct and map directly to score bands.

## Appeals Workflow

### Who can submit an appeal
- The original submitter (if authenticated), or
- An authorized reviewer role on behalf of the submitter.

### Appeal input
- Required:
  - submission_id
  - reason (free text, minimum 20 chars)
- Optional:
  - appellant_id
  - supporting_context (free text)

### System behavior on appeal receipt
1. Validate submission exists and is in classified state.
2. Create appeal record with status = received.
3. Transition status to under_review immediately after queue insertion.
4. Append immutable audit log events:
  - appeal_created
  - appeal_status_changed
  - actor metadata + timestamp
5. Return appeal_id and current status to caller.

### Appeal queue reviewer view
- reviewer sees:
  - submission_id
  - original text excerpt (or hash + secure fetch link)
  - signal_1_score_ai + raw metrics
  - signal_2_score_ai + raw metrics
  - combined confidence and threshold band
  - label shown to user
  - appeal reason and timestamps
  - prior audit trail entries
- reviewer actions:
  - uphold_decision or reverse_decision
  - required reviewer_note
  - decision event written to audit log

## Anticipated Edge Cases

1. Poem or spoken-word text with intentional repetition and simple vocabulary.
- Risk:
  - Signal 2 may over-score AI-likeness due to high repetition and low TTR.

2. Very short submission (tweet-length paragraph).
- Risk:
  - Signal 1 and Signal 2 are statistically unstable; uncertainty should dominate.

3. Heavily edited AI draft with human post-processing.
- Risk:
  - Signals may conflict and produce ambiguous intermediate scores.

4. Technical legal/medical text with repeated terms and rigid sentence patterns.
- Risk:
  - Domain repetition can resemble template-like generation.

## Architecture

### Diagram

```text
SUBMISSION FLOW
[Client]
  | raw text
  v
[POST /submit]
  | normalized text
  v
[Signal 1: Burstiness]
  | signal_1_score
  v
[Signal 2: Repetition+TTR]
  | signal_1_score + signal_2_score
  v
[Confidence Scoring]
  | combined score + confidence band
  v
[Transparency Label Generator]
  | label text + rationale
  v
[Audit Log Writer]
  | submission_id + decision payload
  v
[API Response to Client]

APPEAL FLOW
[Client]
  | submission_id + reason
  v
[POST /appeal]
  | appeal record
  v
[Status Update: received -> under_review]
  | appeal status event
  v
[Audit Log Writer]
  | appeal_id + status
  v
[API Response to Client]
```

### Narrative
A submission enters POST /submit, is normalized, scored by two independent signals, and then converted into a confidence band and user-facing transparency label. The decision path (raw signal outputs, combined score, label, and scoring version) is persisted and audit logged before the response returns. Appeals enter POST /appeal, transition status into review, and write a full event trail so reviewers can inspect both the original decision inputs and the appellant's rationale.

## AI Tool Plan

### M3 (submission endpoint + first signal)
- Spec sections to provide to AI tool:
  - Detection Signals (Signal 1 details)
  - Architecture diagram
  - Appeals Workflow (only endpoint shape reference)
- Ask AI tool to generate:
  - Flask app skeleton
  - POST /submit route with validation and stubbed persistence
  - sentence burstiness function returning score + raw metric
- Verification steps:
  - Unit-test Signal 1 with 3 hand-written samples (uniform, mixed, highly variable).
  - Directly call POST /submit with curl and confirm payload includes signal_1 outputs.
  - Verify short-text handling returns uncertainty-friendly response.

### M4 (second signal + confidence scoring)
- Spec sections to provide to AI tool:
  - Detection Signals (Signal 2 + combination math)
  - Uncertainty Representation (thresholds and score meaning)
  - Architecture diagram
- Ask AI tool to generate:
  - second signal function (repetition + TTR)
  - confidence scoring module with disagreement and short-text adjustments
  - response shape containing confidence_ai + band
- Verification steps:
  - Compare clearly human and clearly AI-like paragraphs and confirm meaningful score separation.
  - Confirm threshold mapping reaches all three bands.
  - Confirm disagreement penalty changes borderline decisions.

### M5 (production layer)
- Spec sections to provide to AI tool:
  - Transparency Label Design (exact label variants)
  - Appeals Workflow
  - Architecture diagram
- Ask AI tool to generate:
  - label generation logic bound to score bands
  - POST /appeal endpoint
  - SQLite persistence + audit log writes for both submission and appeal events
- Verification steps:
  - Confirm all three label variants are reachable by test fixtures.
  - Submit appeal and verify status changes received -> under_review.
  - Verify audit log contains submission and appeal lifecycle events.

## Checkpoint

- planning.md addresses all five required questions with implementation-ready details.
- Three label variants are explicitly written: high-confidence AI, high-confidence human, uncertain.
- Confidence approach is three-band with thresholds, not a binary flip at 0.5.
- Architecture section includes milestone diagram and flow narrative.
- AI Tool Plan covers M3, M4, M5 with concrete spec inputs, generation requests, and verification checks.
