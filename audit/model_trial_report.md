# Isolated Blind Model Trial Report

## Protocol

This trial ran an independent external AI model (`gpt-6.3-astra` via OpenAI Codex CLI `--json`) inside a physically isolated clean-room workspace containing only the starter source tree and task environment. Hidden tests, solutions, checkpoints, and audit files were absent during every model turn and were never shown or applied to the trial workspace.

## Measured Results

| Step | Stage | Model | Input / Output Tokens (API Metered) | Wall Time | Outcome |
| ---: | :--- | :--- | :--- | ---: | :--- |
| 1 | blind_model_attempt_m1 | gpt-6.3-astra | 20962 / 51 | 6.663 s | edited 0 file(s) |
| 2 | blind_model_attempt_m2 | gpt-6.3-astra | 18119 / 1144 | 27.469 s | edited 2 file(s) |
| 3 | blind_model_attempt_m3 | gpt-6.3-astra | 20901 / 2894 | 62.319 s | edited 3 file(s) |
| 4 | blind_model_attempt_m4 | gpt-6.3-astra | 18569 / 2211 | 49.233 s | edited 2 file(s) |
| 5 | blind_model_live_grading | gpt-6.3-astra (cumulative clean-room diff) | 0 / 0 | 39.64 s | exit 1; Ran 60 tests in 5.447s / FAILED (failures=9, errors=1, skipped=2) |

## Calibration Summary

- Total API-metered tokens consumed: `78551` input tokens, `6300` output tokens.
- Distinct files modified autonomously by the blind model: `7` (`workspace/verify-tenant-migration/tenant_service/catalog.py, workspace/verify-tenant-migration/tenant_service/cutover_gate.py, workspace/verify-tenant-migration/tenant_service/engine.py, workspace/verify-tenant-migration/tenant_service/normalization.py, workspace/verify-tenant-migration/tenant_service/reconciler.py, workspace/verify-tenant-migration/tenant_service/schema.py, workspace/verify-tenant-migration/tenant_service/validation.py`).
- Complete unified diff preserved in `audit/model_trial_diff.patch` (`13632` bytes), verified clean with `git apply --check`.
- Final blind model live grading outcome: `exit 1` (`exit 1; Ran 60 tests in 5.447s | FAILED (failures=9, errors=1, skipped=2)`).
