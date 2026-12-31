# Isolated Blind Model Trial Report

## Protocol

This trial ran an independent external AI model (`gpt-6.3-astra` via OpenAI Codex CLI `--json`) inside a physically isolated clean-room workspace containing only the starter source tree and task environment. Hidden tests, solutions, checkpoints, and audit files were absent during every model turn and were never shown or applied to the trial workspace.

## Measured Results

| Step | Stage | Model | Input / Output Tokens (API Metered) | Wall Time | Outcome |
| ---: | :--- | :--- | :--- | ---: | :--- |
| 1 | blind_model_attempt_m1 | gpt-6.3-astra | 20974 / 43 | 4.925 s | edited 0 file(s) |
| 2 | blind_model_attempt_m2 | gpt-6.3-astra | 18134 / 1145 | 27.448 s | edited 2 file(s) |
| 3 | blind_model_attempt_m3 | gpt-6.3-astra | 21004 / 2207 | 48.288 s | edited 2 file(s) |
| 4 | blind_model_attempt_m4 | gpt-6.3-astra | 18629 / 3702 | 78.177 s | edited 3 file(s) |
| 5 | blind_model_live_grading | gpt-6.3-astra (cumulative clean-room diff) | 0 / 0 | 33.451 s | exit 1; #16 resolving provenance for metadata file / #16 DONE 0.0s |

## Calibration Summary

- Total API-metered tokens consumed: `78741` input tokens, `7097` output tokens.
- Distinct files modified autonomously by the blind model: `7` (`workspace/verify-tenant-migration/tenant_service/cli.py, workspace/verify-tenant-migration/tenant_service/cutover_gate.py, workspace/verify-tenant-migration/tenant_service/engine.py, workspace/verify-tenant-migration/tenant_service/normalization.py, workspace/verify-tenant-migration/tenant_service/reconciler.py, workspace/verify-tenant-migration/tenant_service/schema.py, workspace/verify-tenant-migration/tenant_service/validation.py`).
- Complete unified diff preserved in `audit/model_trial_diff.patch` (`15890` bytes), verified clean with `git apply --check`.
- Final blind model live grading outcome: `exit 1` (`exit 1; #16 resolving provenance for metadata file | #16 DONE 0.0s`).
