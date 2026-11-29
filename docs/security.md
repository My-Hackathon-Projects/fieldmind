# Security

FieldMind runs on a laptop and a phone on a local network with no internet. The phone reaches only
the laptop's HTTPS API, and only with the pairing token; the model servers and the database are
not reachable from the network. This page lists the threats, the control for each, and the test
that proves it. Every test named here runs in `make test` and in continuous integration (CI,
GitHub Actions) on every push to main and every pull request, unless it says otherwise. Tests are named as `file::test`.

## Threat model

| Threat | Control | Where |
| --- | --- | --- |
| Someone on the same Wi-Fi calls the API | Pairing token on every `/api` route except health, checked before the body is read, compared in constant time, at least 32 characters | `server/limits.py`, `server/auth.py`, `server/settings.py` |
| Someone listens on the local network | HTTPS with a locally made certificate (mkcert); model servers on 127.0.0.1 with their own key | `make serve`, `server/serve.py`, `pipeline/inference/llama_server.py` |
| A client floods or stalls the laptop | Body size caps, rate limit, slow-request limit, body read deadline, field log cap | `server/limits.py`, `server/ratelimit.py`, `server/upload.py`, `server/store.py` |
| Malformed or hostile input | Typed request schemas with length limits, known wellbores only, query parameters for the database, audio checks before decoding | `server/schemas.py`, `server/store.py`, `server/voice/` |
| Errors leak input or secrets | Validation errors name the field and rule, never the value; fixed messages for model and voice failures | `server/app.py` |
| A hostile web page or injected script | Content Security Policy (CSP), no inline code, text written as text only, no cross-origin (CORS) access | `server/security.py`, `web/` |
| Path tricks around model, data and log files | Paths must stay inside their folder and be changeable only by this account; model files opened without following links and checked against start-up | `pipeline/paths.py`, `server/modelfiles.py`, `pipeline/inference/` |
| Data leaves the laptop | No network calls at run time; offline mode for Hugging Face; the page may connect only to its own origin | `make serve`, `server/security.py`, `tests/e2e/test_offline.py` |
| Secrets end up in git | `.env`, certificates and keys ignored; secret scan over the full history in CI | `.gitignore`, `.github/workflows/ci.yml` |
| A dependency or CI step is tampered with | Dependencies pinned with hashes and audited; CI actions pinned by commit, no stored credentials, read-only permissions | `requirements*.txt`, `Makefile` (`scan`), `.github/workflows/ci.yml` |
| A hostile dataset file at build time | Size, row, column and text budgets checked from the Parquet footer before reading | `pipeline/data/load.py` |

## Controls and their tests

**Secrets never committed.** `.env` (the pairing token and keys), `certs/` and every `*.pem` file
are git-ignored, and CI runs gitleaks over the full history on every push to main and every pull
request (`secrets` job, checkout with `fetch-depth: 0`). `make scan` runs the same scan locally.
The test keys in the voice tests are obviously fake and listed in `.gitleaksignore`.

- `tests/security/test_secret_files.py::test_a_secret_file_is_ignored_by_git`
- `tests/security/test_secret_files.py::test_no_secret_file_is_tracked`
- `tests/security/test_supply_chain.py::test_secrets_are_scanned_over_the_full_history`

**Dependencies pinned with hashes and audited.** `requirements.txt`, `requirements-dev.txt` and
`requirements-build.txt` are compiled by pip-tools with a sha256 hash for every package, and
`make install` and `make install-build` refuse anything whose hash is not locked. `make scan` runs
pip-audit over all three files, bandit (a Python security linter) over `server/`, and npm audit
over the phone app's development dependencies. Those are ESLint and its packages, pinned with
integrity hashes in `package-lock.json` and installed with `npm ci`; none of them is served to the
phone. CI runs npm audit in its `lint-web` job.

- `tests/security/test_supply_chain.py::test_every_dependency_is_pinned_with_its_hashes`
- `tests/security/test_supply_chain.py::test_installs_refuse_a_package_whose_hash_is_not_locked`
- `tests/security/test_supply_chain.py::test_make_scan_audits_the_python_and_the_phone_app_dependencies`
- `tests/security/test_supply_chain.py::test_ci_audits_the_phone_app_dependencies`

**Pairing token checked before the body is read.** The request limits check the token on every
`/api` request except `GET /api/health` before any of the body is read, and every protected route
checks it again. The comparison is constant time (`secrets.compare_digest`). The pairing address
with the token is printed only to a terminal, never to a log file.

- `tests/server/test_limits.py::test_a_flood_without_the_token_is_refused_before_any_of_it_is_read`
- `tests/server/test_limits.py::test_invalid_json_without_the_token_is_401_not_422`
- `tests/server/test_api.py::test_protected_routes_need_the_pairing_token`
- `tests/server/test_app.py::test_output_that_is_not_a_terminal_gets_the_address_without_the_token`

**Token minimum length.** A configured `FM_TOKEN` or `FM_LLM_KEY` shorter than 32 characters stops
the server with a message that does not repeat it. Without one, a random 43-character token is made
at start-up. Make one with `python3 -c "import secrets; print(secrets.token_urlsafe(32))"`.

- `tests/server/test_settings.py::test_a_short_secret_is_refused_without_echoing_it`
- `tests/server/test_settings.py::test_a_secret_of_32_characters_loads`
- `tests/server/test_settings.py::test_a_token_is_generated_when_none_is_set`

**Body size and rate limits.** JSON bodies are capped at 64 KiB and recordings at 5 MiB, whether the
size is declared or the body is streamed; entries are limited to 2,000 characters and questions to
500. Each client may make 30 `/api` requests per 10 seconds (`FM_RATE_LIMIT_REQUESTS`,
`FM_RATE_LIMIT_WINDOW_S`), and unpaired requests do not use up the paired budget. The field log
holds at most 10,000 entries logged on the laptop and the phone (`FM_MAX_FIELD_ENTRIES`); past that
a new entry gets 507 before any model runs.

- `tests/server/test_limits.py::test_json_over_the_cap_is_413_before_it_is_parsed`
- `tests/server/test_limits.py::test_a_declared_length_over_the_cap_is_refused_without_reading`
- `tests/server/test_limits.py::test_a_chunked_recording_stops_at_the_audio_cap`
- `tests/server/test_limits.py::test_requests_past_the_rate_limit_get_429_with_retry_after`
- `tests/server/test_limits.py::test_a_flood_without_the_token_does_not_use_up_the_paired_budget`
- `tests/server/test_api.py::test_a_full_field_log_is_507_before_any_model_runs`

**Slow-request limit and body read deadline.** Ask, speech to text and text to speech each hold a
large model for seconds, so each client may run two of them at once. A body that has not fully
arrived within 15 seconds (`FM_BODY_READ_S`) gets 408 and frees its slot. A short recording that
would decode to more than 120 seconds of audio is refused before the speech model loads.

- `tests/server/test_limits.py::test_only_two_slow_requests_per_client_run_at_once`
- `tests/server/test_limits.py::test_speech_counts_as_a_slow_request`
- `tests/server/test_limits.py::test_a_body_that_stops_arriving_gets_408_and_frees_its_slow_slot`
- `tests/server/voice/test_voice_local.py::test_a_recording_past_the_limit_is_refused_before_the_model_loads`

**Input validation.** Every request body is a typed schema (Pydantic) with length limits; a
wellbore must be one the store knows; a phone entry's logged time must fall within the last 30 days
and the clock tolerance; uploads must be audio of a known type. The database is queried with
fixed statements and bound parameters. The classifiers answer under a grammar that allows only
their labels.

- `tests/server/test_api.py::test_invalid_input_is_rejected_before_any_model_runs`
- `tests/server/test_api.py::test_an_invalid_phone_entry_is_rejected_before_anything_runs`
- `tests/server/test_api.py::test_stt_rejects_a_missing_empty_or_unsupported_upload`
- `tests/server/test_store.py::test_an_entry_for_an_unknown_wellbore_is_rejected`
- `tests/server/voice/test_voice_local.py::test_audio_that_cannot_be_decoded_is_rejected_before_the_model_loads`

**No input echoed in errors.** A validation error names the field and the rule, never the value;
an unknown wellbore or upload name is not repeated; a rejected Gradium key is not logged.

- `tests/server/test_limits.py::test_a_422_names_the_field_and_the_rule_but_never_echoes_the_input`
- `tests/server/test_api.py::test_an_unknown_wellbore_is_refused_without_echoing_it`
- `tests/server/test_api.py::test_an_unsupported_upload_is_refused_without_echoing_its_name`
- `tests/server/voice/test_voice_select.py::test_a_rejected_key_falls_back_to_local_without_logging_the_key`

**Safe file paths.** `inside` refuses a path that leaves its folder, including through a symbolic
link; `owner_only` refuses a file or folder another account can change. The server serves exactly
the two classifier files to the phone: it checks them at start-up, then opens each request's file
relative to the models folder it opened at start-up, follows no symbolic link (`O_NOFOLLOW`), and
serves it only if it is still the file start-up recorded (device, inode, size and modification
time). The adapter archive is unpacked only if every member is a plain file or folder inside the
destination, and the llama-server logs and key files are private to the account.

- `tests/pipeline/test_paths.py::test_a_path_that_climbs_out_is_refused`
- `tests/pipeline/test_paths.py::test_a_symlink_that_points_out_is_refused`
- `tests/pipeline/test_paths.py::test_a_file_others_can_write_is_refused`
- `tests/server/test_modelfiles.py::test_a_symlink_swapped_in_after_start_is_refused`
- `tests/server/test_modelfiles.py::test_a_hard_link_to_another_file_swapped_in_after_start_is_refused`
- `tests/server/test_modelfiles.py::test_a_file_rewritten_in_place_after_start_is_refused`
- `tests/server/test_api.py::test_no_other_file_is_reachable_under_models`
- `tests/pipeline/inference/test_unpack.py::test_names_that_leave_the_folder_are_refused`
- `tests/pipeline/inference/test_llama_server.py::test_the_key_file_is_private_and_removed_afterwards`

The two classifier files are served without the token, like the app's own files: the phone's
on-device loader sizes the download with a request that cannot carry the token. They hold model
weights only, no report text.

**Security headers and Content Security Policy.** Every response, refusals included, carries a CSP
that allows scripts, styles and connections only from the app's own origin, workers from that
origin and from `blob:` addresses, and WebAssembly for the on-device models; it forbids framing.
It is sent with `nosniff`, `no-referrer` and a permissions policy that gives the microphone to the
app and denies the camera and location. The page has no inline script, style or event handler,
and writes every text as text, never as markup. The interactive API documentation
is switched off. The service worker answers only requests to its own origin.

- `tests/security/test_response_headers.py::test_every_response_carries_the_whole_content_security_policy`
- `tests/security/test_response_headers.py::test_every_response_carries_the_whole_permissions_policy`
- `tests/server/test_app.py::test_responses_carry_security_headers_even_when_refused`
- `tests/server/test_app.py::test_api_docs_are_disabled`
- `tests/server/test_web.py::test_index_has_no_inline_script_style_or_handlers`
- `tests/server/test_web.py::test_modules_add_no_markup_inline_style_or_code_strings`
- `tests/server/test_web.py::test_service_worker_refuses_requests_to_other_origins`

**Cross-origin resource sharing (CORS).** The app adds no CORS headers, so a browser lets only pages
from the app's own origin read its answers, and refuses a cross-origin preflight. A page on another
site cannot use the phone's token through the browser.

- `tests/security/test_cross_origin.py::test_a_request_from_another_origin_gets_no_cors_header`
- `tests/security/test_cross_origin.py::test_a_preflight_from_another_origin_is_not_approved`

**HTTPS certificates kept out of git.** The certificate and key made by mkcert live in `certs/`,
which is git-ignored, as is every `*.pem` file. Install only `rootCA.pem` on the phone, never
`rootCA-key.pem`.

- `tests/security/test_secret_files.py::test_a_secret_file_is_ignored_by_git`

**Least-privilege binding.** `make serve` and `make run` bind the HTTPS API to 127.0.0.1 unless
`FM_HOST_IP` (or `HOST`) names the laptop's address; `make serve` warns that no phone can reach a
loopback address. The llama-servers always bind to 127.0.0.1 and require an API key that only the
app knows (`FM_LLM_KEY`, random when unset).

- `tests/security/test_binding.py::test_the_api_binds_to_loopback_by_default`
- `tests/server/test_serve.py::test_a_loopback_address_warns_that_no_phone_can_pair`
- `tests/pipeline/inference/test_llama_server.py::test_server_binds_to_localhost_with_jinja_and_a_key_file`
- `tests/server/test_serve.py::test_servers_and_api_share_the_keys_and_stop_after_the_api`

**Offline at run time.** `make serve` sets Hugging Face offline mode, the CSP limits the page to its
own origin, and `make e2e` exercises every feature under macOS `sandbox-exec` with outbound network
denied except loopback. That test needs the models, so it runs on the laptop, not in CI; its last
result is in `logs/e2e-offline.json` and in [requirements.md](requirements.md) (OFFLINE-1).

- `tests/e2e/test_offline.py` (marked `e2e`)

**CI hardening.** Every action is pinned to a full 40-character commit, every checkout sets
`persist-credentials: false`, and the workflow may only read the repository.

- `tests/security/test_supply_chain.py::test_every_action_is_pinned_to_a_full_commit`
- `tests/security/test_supply_chain.py::test_every_checkout_leaves_no_git_credentials_behind`
- `tests/security/test_supply_chain.py::test_workflows_may_only_read_the_repository`

**Hostile dataset files.** Before the raw reports are read, `pipeline/data/load.py` checks the
number of files, their size, and the row, column and text budgets in each Parquet footer, and caps
every text field it reads.

- `tests/pipeline/data/test_load.py::test_too_many_bytes_are_refused`
- `tests/pipeline/data/test_load.py::test_text_that_decodes_past_the_budget_is_refused_before_it_is_expanded`

## Aikido

Aikido scans the repository from its dashboard: code, secrets, open-source dependencies,
infrastructure as code and licences, plus an automated penetration test of the app. The 15
penetration test findings were fixed and closed with commits, and on 29 November 2026 the
repository feed showed 0 open issues. The dashboard screenshot is the evidence for the hackathon's
Most Secure Build challenge ([requirements.md](requirements.md), PARTNER-5 and RULE-6, checked by
hand). `make scan` runs the local part before each push: pip-audit, bandit, gitleaks and npm
audit.

The fieldmind repository in Aikido after the last scan on 29 November 2026: 0 issues.

![Aikido repository page for fieldmind showing 0 issues](figures/aikido-repository.png)

The Aikido dashboard for the organisation on the same day: 0 grouped issues, 0 outside the
service-level agreement (SLA), 8 fixed within it.

![Aikido dashboard showing 0 open issues](figures/aikido-dashboard.png)

## Residual risks

- **A model file rewritten in place with the same size and time.** The served-file check compares
  device, inode, size and modification time. A process of the laptop's own account that rewrites a
  model file in place and restores its size and time would pass; `owner_only` keeps other accounts
  out.
- **Parquet page headers that lie.** The build-time budgets are read from the footer. A file whose
  page headers disagree with its footer is not refused by those checks. `make raw-data` downloads
  the dataset at a pinned revision.
- **GitHub IP allow list.** Restricting the organisation to known addresses needs GitHub
  Enterprise Cloud, which the team does not have, and would also block the GitHub-hosted runners
  that CI uses. Instead, every organisation member must use two-factor authentication (required
  since 29 November 2026). Aikido records this finding as accepted with that reason.
- **Labels can be steered by the text.** An instruction written into an entry changed the label in
  2 of 10 crafted entries for each classifier in the verification run of 28 November 2026; the
  grammar keeps every answer inside the label set.
- **Whoever holds the phone holds the token.** The paired phone keeps the token in its browser
  storage. Restarting `make serve` with a new `FM_TOKEN` unpairs every phone.
