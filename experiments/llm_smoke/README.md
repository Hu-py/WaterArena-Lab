# M2.1–M2.2: optional public synthetic DeepSeek smoke

Dedicated experiment branch only. Unlike ordinary credential-free Lab
experiments, this optional probe requires an owner-configured repository
Actions secret named DEEPSEEK_API_KEY. Without it the live stage explicitly
reports skipped_missing_secret and makes zero calls. Public job success alone
is not a live API pass. Add the secret using the repository's Settings UI,
never in source or logs. Re-run the dedicated trusted workflow only when
authorized. No fork/PR-triggered jobs, no arbitrary input or endpoint, and no
private checkout or source copied here.

- Model: deepseek-flash, explicitly non-thinking, JSON response.
- Four fixed public cases: connectivity/JSON, action selection, observation
  conditioned selection, unsupported capability abstention. Maximum 128
  completion tokens per call; no automatic retries; stop on provider failure.
- Results: allowlisted route ID or null, expected result, HTTP status,
  elapsed time and numeric usage only; no raw model output, credential,
  error body, private data, or artifact upload.
- Offline parser tests cover two valid and eight invalid responses.
- Only a summary with status=passed and passed=4 is a complete live smoke pass.
- This is a synthetic provider-facing protocol experiment, NOT execution of
  the private Agent Runtime, benchmark construction, native SWMM, scientific
  validation, or a generalization/agent performance study.

Official interface:
https://api-docs.deepseek.com/api/create-chat-completion/
https://api-docs.deepseek.com/guides/thinking_mode/
