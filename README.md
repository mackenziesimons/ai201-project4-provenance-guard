# ai201-project4-provenance-guard

## Project Summary
Provenance Guard is a Flask API that classifies submitted writing as likely human-written, uncertain, or likely AI-assisted using two heuristic detection signals. It provides:
- Submission classification via POST /submit
- Appeal intake via POST /appeal
- Structured audit visibility via GET /log

## Portfolio Walkthrough
Short Loom walkthrough: https://www.loom.com/share/1641634fb5c544babcf4021a1da6f8ab

## Architecture and Flow
Submission flow:
- Client sends text and creator_id to POST /submit
- Signal 1 runs (sentence-length burstiness)
- Signal 2 runs (repetition plus lexical diversity plus marker density)
- Scores are combined into confidence
- Confidence maps to attribution and transparency label
- Structured audit event is written
- JSON response is returned

Appeal flow:
- Client sends content_id and creator_reasoning to POST /appeal
- Status is updated to under_review
- Structured appeal event is written to audit log
- JSON confirmation is returned

Detailed planning artifact: [planning.md](planning.md)

## API Endpoints
- POST /submit
- POST /appeal
- GET /log

## Detection Signals
### Signal 1: Sentence-Length Burstiness
What it measures:
- Coefficient of variation of sentence lengths

Why this signal:
- Highly uniform sentence structure is often seen in generated writing, while human writing tends to vary sentence rhythm more unpredictably.

Output:
- signal_1_score_ai in [0, 1]
- signal_1_raw_cv as raw metric

### Signal 2: Repetition and Lexical Patterning
What it measures:
- Repeated 3-gram pressure
- Type-token ratio (lexical diversity)
- AI-template marker density (phrases such as "it is important to note", "furthermore")

Why this signal:
- AI-like text can show repeated phrasing and discourse-template language, while human text is often less template-regular.

Output:
- signal_2_score_ai in [0, 1]
- signal_2_raw_repetition_ratio
- signal_2_raw_ttr
- signal_2_raw_marker_density

## Confidence Scoring
Signal combination:
- combined_score_ai = 0.45 * signal_1_score_ai + 0.55 * signal_2_score_ai

Adjustments:
- If abs(signal_1_score_ai - signal_2_score_ai) > 0.35, subtract 0.08
- If token_count < 80, subtract 0.12
- Clamp final confidence to [0, 1]

Threshold mapping:
- likely_human if confidence < 0.40
- uncertain if 0.40 <= confidence <= 0.70
- likely_ai if confidence > 0.70

Why this approach:
- Weighted blending balances structural and lexical signals.
- Disagreement penalty reduces overconfidence when signals conflict.
- Short-text penalty handles instability on small samples.
- Three-band mapping avoids forced binary claims.

If deployed for real:
- Replace hand-tuned normalization with calibration on labeled evaluation sets.
- Add domain-aware controls (for technical/legal writing) and language-aware tokenization.
- Move from in-memory process state to persistent submission storage.

### Confidence Variation Evidence (Actual Tests)
High-confidence case:
- Input type: intentionally repetitive/template-heavy AI-like sample
- Result: confidence 0.9002, attribution likely_ai

Lower-confidence case:
- Input type: casual human review text
- Result: confidence 0.0038, attribution likely_human

These examples demonstrate the scorer is not constant and produces materially different confidence values across inputs.

## Transparency Labels
The system returns all three variants based on confidence.

### High-confidence AI variant
Title:
- Likely AI-Assisted
Body:
- This text shows multiple AI-like writing patterns in our heuristic checks. This is a probabilistic assessment, not proof.

### High-confidence human variant
Title:
- Likely Human-Written
Body:
- This text aligns more strongly with human-like variation patterns in our heuristic checks. This is a probabilistic assessment, not proof.

### Uncertain variant
Title:
- Uncertain / Mixed Signals
Body:
- The signal results are mixed or near threshold. The system cannot make a strong attribution for this text.

Observed reachability from live submit tests:
- likely_ai: confidence 0.9002, label title Likely AI-Assisted
- likely_human: confidence 0.0038, label title Likely Human-Written
- uncertain: confidence 0.5697, label title Uncertain / Mixed Signals

## Appeals Workflow
Request fields:
- content_id
- creator_reasoning

Workflow behavior:
- Validate required fields
- Validate content_id exists in current store
- Update status to under_review
- Set appeal_filed true
- Append structured appeal event to audit log
- Return confirmation JSON

Example response:
```json
{
  "content_id": "9b16035b-6203-43ea-8589-57249e4ac89e",
  "status": "under_review",
  "message": "Your appeal was received and is under review."
}
```

## Rate Limiting
Submit endpoint limit:
- 10 requests per minute
- 100 requests per day

Implementation:
- Flask-Limiter keyed by client IP (get_remote_address)
- storage_uri set to memory:// for local development

Why these limits:
- Allows normal writer usage and iterative testing
- Blocks burst flooding and basic abuse scripts

Evidence (12 rapid requests to POST /submit):
```text
200
200
200
200
200
200
200
200
200
200
429
429
```

## Structured Audit Log
Format:
- JSON Lines in audit_log.jsonl (one JSON object per line)

Submission entries capture:
- timestamp
- content_id
- creator_id
- attribution
- confidence
- signal_1_score
- signal_2_score
- combined_score_ai
- status
- appeal_filed

Appeal entries capture:
- timestamp
- content_id
- status (under_review)
- appeal_reasoning
- appeal_filed

Submission sample:
```json
{
  "event_type": "submit",
  "content_id": "d6e683cc-3f6c-48b8-aee4-b6ca30e8fd5a",
  "creator_id": "label-test-ai",
  "timestamp": "2026-06-24T23:14:59.251554+00:00",
  "attribution": "likely_ai",
  "confidence": 0.9002,
  "signal_1_score": 0.85,
  "signal_2_score": 0.9412,
  "combined_score_ai": 0.9002,
  "status": "classified",
  "appeal_filed": false
}
```

Appeal sample:
```json
{
  "event_type": "appeal",
  "content_id": "9b16035b-6203-43ea-8589-57249e4ac89e",
  "timestamp": "2026-06-24T23:15:10.174710+00:00",
  "status": "under_review",
  "appeal_reasoning": "I wrote this myself from personal experience. I am a non-native English speaker and my writing style may appear more formal than typical.",
  "appeal_filed": true
}
```

Current run produced more than 3 structured entries, including both submissions and appeals.

## Known Limitations
1. Formal academic human writing can be over-scored as AI-like.
- Why:
  - Signal 1 can interpret low sentence-variance prose as AI-like.
  - Signal 2 can treat discourse markers common in formal writing as template markers.

2. Very short submissions are unstable.
- Why:
  - Both burstiness and repetition metrics need enough token/sentence volume.
  - The short-text penalty helps, but does not fully solve sparse evidence.

3. Heavily edited AI drafts can land in uncertain.
- Why:
  - Human edits can break template cues while retaining some generated structure.

## Spec Reflection
How the spec helped:
- The milestone structure forced a contract-first build order: endpoint shape, then signals, then confidence and labels, then appeals and logging. This reduced rework and made each layer testable.

How implementation diverged and why:
- The planning spec initially described a pure repetition-plus-TTR signal 2. In testing, that was under-sensitive for short formal AI-like samples, so marker-density was added as a third metric to improve separation while preserving the same confidence thresholds.

## AI Usage
### Instance 1: M3 scaffold and signal-1 function draft
Prompted AI with:
- Detection Signal 1 requirements
- Architecture flow
- POST /submit contract

What AI produced:
- Flask skeleton
- Burstiness function
- Basic test snippet

What I revised:
- Kept existing route structure and limiter integration
- Corrected return contract alignment with existing app
- Removed unsafe assumptions and preserved current logging style

### Instance 2: M4 signal-2 and scorer generation
Prompted AI with:
- Detection signals section
- Uncertainty representation
- Exact threshold boundaries

What AI produced:
- Signal 2 function
- Combined scoring function
- Threshold validation checklist

What I revised:
- Replaced hardcoded signal test assumptions with computed values
- Tuned signal-2 behavior after observing poor separation
- Ensured threshold boundaries match planning exactly (0.40 and 0.70 inclusive uncertain)

### Instance 3: M5 label and appeal draft
Prompted AI with:
- Label variants section
- Appeals workflow section
- Architecture flow

What AI produced:
- Label-generation function
- Appeal endpoint snippet

What I revised:
- Enforced exact label body text from planning
- Updated log field name to appeal_reasoning
- Added explicit appeal_filed tracking for clearer audit state
