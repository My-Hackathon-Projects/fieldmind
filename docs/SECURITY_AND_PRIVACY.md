# Security and privacy

FieldMind runs on a laptop and a phone on a local Wi-Fi network with no internet. The phone reaches
only the laptop's application programming interface (API), over HTTPS (the encrypted web protocol)
and only with the pairing token; the model servers and the report store are not reachable from the
network. This page lists the threats, the control for each and the test that proves it. Every test
named here runs in the make test command and in continuous integration (GitHub Actions) on every
push to main and every pull request, unless it says otherwise. Tests are named as file::test.

## Privacy: data never leaves the laptop and the phone

Every model, the report store and the speech models run on the laptop; the two classifiers also
run on the phone. At run time nothing calls the internet: the server starts Hugging Face in offline
mode, and the content security policy lets the app's pages connect only to their own origin.
Gradium's cloud voice is the one exception, and only when someone switches it on with a key; the
default voice is local.

The offline run proves it. The make e2e command runs the whole stack under the macOS sandbox with
outbound network denied except to the laptop itself. Its last recorded run (29 November 2026, 05:16
Central European Time, at commit c9dfb30, logs/e2e-offline.json) confirmed that loopback connects
and that 1.1.1.1 on port 443, 140.82.112.3 on port 443, a name lookup at 8.8.8.8 and a lookup of
example.com were all refused inside the sandbox, and all 12 features answered: health, wellbores,
stats, the on-device settings, both phone model files, classify with and without a wellbore,
entries sync, Ask Travis, text to speech and speech to text. What fixed it last time and Hidden problems
were added after that test's feature list and are not in it. The run needs the models, so it runs
on the laptop, not in continuous integration; its result is row OFFLINE-1 of
[Requirements](REQUIREMENTS.md).

- tests/e2e/test_offline.py (marked e2e)

## Threat model

| Threat | Control | Where |
| --- | --- | --- |
| Someone on the same Wi-Fi calls the API | Pairing token on every API route except health, checked before the body is read, compared in constant time, at least 32 characters | server/limits.py, server/auth.py, server/settings.py |
| Someone listens on the local network | HTTPS with a locally made certificate; model servers on 127.0.0.1 with their own key | server/serve.py, pipeline/inference/llama_server.py |
| A client floods or stalls the laptop | Body size caps, rate limit, slow-request limit, body read deadline, field log cap | server/limits.py, server/ratelimit.py, server/upload.py, server/store.py |
| Malformed or hostile input | Typed request schemas with length limits, known wellbores only, bound query parameters, audio checks before decoding | server/schemas.py, server/store.py, server/voice/ |
| Errors leak input or secrets | Validation errors name the field and rule, never the value; fixed messages for model and voice failures | server/app.py |
| A hostile web page or injected script | Content security policy, no inline code, text written as text only, no cross-origin access | server/security.py, web/ |
| Path tricks around model, data and log files | Paths must stay inside their folder and be changeable only by this account; model files opened without following links and checked against start-up | pipeline/paths.py, server/modelfiles.py, pipeline/inference/ |
| Data leaves the laptop | No network calls at run time; offline mode for Hugging Face; the page may connect only to its own origin | server/security.py, tests/e2e/test_offline.py |
| Secrets end up in git | The .env file, certificates and keys ignored; secret scan over the full history in continuous integration | .gitignore, .github/workflows/ci.yml |
| A dependency or build step is tampered with | Dependencies pinned with hashes and audited; workflow actions pinned by commit, no stored credentials, read-only permissions | requirements files, Makefile, .github/workflows/ci.yml |
| A hostile dataset file at build time | Size, row, column and text budgets checked from the Parquet footer before reading | pipeline/data/load.py |

## Controls and their tests

**Secrets never committed.** The .env file (the pairing token and keys), the certs folder and every
key or certificate file ending in .pem are ignored by git, and continuous integration runs gitleaks
over the full history on every push to main and every pull request. The make scan command runs the
same scan locally. The test keys in the voice tests are obviously fake and listed in the gitleaks
ignore file.

- tests/security/test_secret_files.py::test_a_secret_file_is_ignored_by_git
- tests/security/test_secret_files.py::test_no_secret_file_is_tracked
- tests/security/test_supply_chain.py::test_secrets_are_scanned_over_the_full_history

**Dependencies pinned with hashes and audited.** The three requirements files are compiled by
pip-tools with a sha256 hash (a file fingerprint) for every package, and the install commands refuse
anything whose hash is not locked. The make scan command runs pip-audit over all three files, bandit
(a Python security linter) over the server, and npm audit over the phone app's development tools
(ESLint and its packages, pinned with integrity hashes and never served to the phone).

- tests/security/test_supply_chain.py::test_every_dependency_is_pinned_with_its_hashes
- tests/security/test_supply_chain.py::test_installs_refuse_a_package_whose_hash_is_not_locked
- tests/security/test_supply_chain.py::test_make_scan_audits_the_python_and_the_phone_app_dependencies
- tests/security/test_supply_chain.py::test_ci_audits_the_phone_app_dependencies

**Pairing token checked before the body is read.** The request limits check the token on every API
request except the health check before any of the body is read, and every protected route checks it
again. The comparison takes the same time whatever the input. The pairing address with the token is
printed only to a terminal, never to a log file.

- tests/server/test_limits.py::test_a_flood_without_the_token_is_refused_before_any_of_it_is_read
- tests/server/test_limits.py::test_invalid_json_without_the_token_is_401_not_422
- tests/server/test_api.py::test_protected_routes_need_the_pairing_token
- tests/server/test_app.py::test_output_that_is_not_a_terminal_gets_the_address_without_the_token

**Token minimum length.** A configured pairing token or model server key shorter than 32 characters
stops the server with a message that does not repeat it. Without one, a random 43-character token is
made at start-up.

- tests/server/test_settings.py::test_a_short_secret_is_refused_without_echoing_it
- tests/server/test_settings.py::test_a_secret_of_32_characters_loads
- tests/server/test_settings.py::test_a_token_is_generated_when_none_is_set

**Body size and rate limits.** Request bodies are capped at 64 KiB (kibibytes) and recordings at 5
MiB (mebibytes), whether the size is declared or the body is streamed; entries are limited to 2,000
characters and questions to 500. Each client may make 30 API requests per 10 seconds, and unpaired
requests do not use up the paired budget. The field log holds at most 10,000 entries; past that a new
entry is refused before any model runs.

- tests/server/test_limits.py::test_json_over_the_cap_is_413_before_it_is_parsed
- tests/server/test_limits.py::test_a_declared_length_over_the_cap_is_refused_without_reading
- tests/server/test_limits.py::test_a_chunked_recording_stops_at_the_audio_cap
- tests/server/test_limits.py::test_requests_past_the_rate_limit_get_429_with_retry_after
- tests/server/test_limits.py::test_a_flood_without_the_token_does_not_use_up_the_paired_budget
- tests/server/test_api.py::test_a_full_field_log_is_507_before_any_model_runs

**Slow-request limit and body read deadline.** Ask Travis, speech to text and text to speech each hold a
large model for seconds, so each client may run two of them at once. A body that has not fully
arrived within 15 seconds is refused and frees its slot. A short recording that would decode to more
than 120 seconds of audio is refused before the speech model loads.

- tests/server/test_limits.py::test_only_two_slow_requests_per_client_run_at_once
- tests/server/test_limits.py::test_speech_counts_as_a_slow_request
- tests/server/test_limits.py::test_a_body_that_stops_arriving_gets_408_and_frees_its_slow_slot
- tests/server/voice/test_voice_local.py::test_a_recording_past_the_limit_is_refused_before_the_model_loads

**Input validation.** Every request body is a typed schema with length limits; a wellbore must be one
the store knows; a phone entry's logged time must fall within the last 30 days; uploads must be audio
of a known type. The store is queried with fixed statements and bound parameters. The classifiers
answer under a grammar that allows only their labels.

- tests/server/test_api.py::test_invalid_input_is_rejected_before_any_model_runs
- tests/server/test_api.py::test_an_invalid_phone_entry_is_rejected_before_anything_runs
- tests/server/test_api.py::test_stt_rejects_a_missing_empty_or_unsupported_upload
- tests/server/test_store.py::test_an_entry_for_an_unknown_wellbore_is_rejected
- tests/server/voice/test_voice_local.py::test_audio_that_cannot_be_decoded_is_rejected_before_the_model_loads

**No input echoed in errors.** A validation error names the field and the rule, never the value; an
unknown wellbore or upload name is not repeated; a rejected Gradium key is not logged.

- tests/server/test_limits.py::test_a_422_names_the_field_and_the_rule_but_never_echoes_the_input
- tests/server/test_api.py::test_an_unknown_wellbore_is_refused_without_echoing_it
- tests/server/test_api.py::test_an_unsupported_upload_is_refused_without_echoing_its_name
- tests/server/voice/test_voice_select.py::test_a_rejected_key_falls_back_to_local_without_logging_the_key

**Safe file paths.** A path that leaves its folder, including through a symbolic link, is refused,
and so is a file or folder another account can change. The server serves exactly the two classifier
files to the phone: it checks them at start-up, opens each request's file relative to the models
folder it opened then, follows no symbolic link, and serves it only if it is still the file
start-up recorded (device, inode, size and modification time). The adapter archive is unpacked only
if every member is a plain file or folder inside the destination, and the model server logs and key
files are private to the account.

- tests/pipeline/test_paths.py::test_a_path_that_climbs_out_is_refused
- tests/pipeline/test_paths.py::test_a_symlink_that_points_out_is_refused
- tests/pipeline/test_paths.py::test_a_file_others_can_write_is_refused
- tests/server/test_modelfiles.py::test_a_symlink_swapped_in_after_start_is_refused
- tests/server/test_modelfiles.py::test_a_hard_link_to_another_file_swapped_in_after_start_is_refused
- tests/server/test_modelfiles.py::test_a_file_rewritten_in_place_after_start_is_refused
- tests/server/test_api.py::test_no_other_file_is_reachable_under_models
- tests/pipeline/inference/test_unpack.py::test_names_that_leave_the_folder_are_refused
- tests/pipeline/inference/test_llama_server.py::test_the_key_file_is_private_and_removed_afterwards

The two classifier files are served without the token, like the app's own files, because the phone's
on-device loader sizes the download with a request that cannot carry it. They hold model weights
only, no report text.

**Security headers and content security policy.** Every response, refusals included, carries a
content security policy that allows scripts, styles and connections only from the app's own origin,
workers from that origin and from in-memory addresses, and WebAssembly for the on-device models; it
forbids framing. Other headers tell the browser not to guess content types, not to send the referring
address, and to give the microphone to the app while denying the camera and location. The page has
no inline script, style or event handler and writes every text as text, never as markup. The
interactive API documentation is switched off, and the service worker answers only requests to its
own origin.

- tests/security/test_response_headers.py::test_every_response_carries_the_whole_content_security_policy
- tests/security/test_response_headers.py::test_every_response_carries_the_whole_permissions_policy
- tests/server/test_app.py::test_responses_carry_security_headers_even_when_refused
- tests/server/test_app.py::test_api_docs_are_disabled
- tests/web/test_web.py::test_index_has_no_inline_script_style_or_handlers
- tests/web/test_web.py::test_modules_add_no_markup_inline_style_or_code_strings
- tests/web/test_web.py::test_service_worker_refuses_requests_to_other_origins

**No cross-origin access.** The app adds no cross-origin resource sharing headers, so a browser lets
only pages from the app's own origin read its answers and refuses a cross-origin preflight. A page
on another site cannot use the phone's token through the browser.

- tests/security/test_cross_origin.py::test_a_request_from_another_origin_gets_no_cors_header
- tests/security/test_cross_origin.py::test_a_preflight_from_another_origin_is_not_approved

**Least-privilege binding.** The make serve and make run commands bind the API to 127.0.0.1 unless
the laptop's address is configured, and make serve warns that no phone can reach a loopback address.
The model servers always bind to 127.0.0.1 and require a key that only the API knows (random when
unset).

- tests/security/test_binding.py::test_the_api_binds_to_loopback_by_default
- tests/server/test_serve.py::test_a_loopback_address_warns_that_no_phone_can_pair
- tests/pipeline/inference/test_llama_server.py::test_server_binds_to_localhost_with_jinja_and_a_key_file
- tests/server/test_serve.py::test_servers_and_api_share_the_keys_and_stop_after_the_api

**Continuous integration hardening.** Every workflow action is pinned to a full 40-character commit,
every checkout leaves no git credentials behind, and the workflow may only read the repository.

- tests/security/test_supply_chain.py::test_every_action_is_pinned_to_a_full_commit
- tests/security/test_supply_chain.py::test_every_checkout_leaves_no_git_credentials_behind
- tests/security/test_supply_chain.py::test_workflows_may_only_read_the_repository

**Hostile dataset files.** Before the raw reports are read, the loader checks the number of files,
their size, and the row, column and text budgets in each Parquet footer, and caps every text field it
reads.

- tests/pipeline/data/test_load.py::test_too_many_bytes_are_refused
- tests/pipeline/data/test_load.py::test_text_that_decodes_past_the_budget_is_refused_before_it_is_expanded

## Aikido

Aikido scans the repository from its dashboard: code, secrets, open-source dependencies,
infrastructure as code and licences, plus an automated penetration test of the app. The 15
penetration test findings were fixed and closed with commits, and on 29 November 2026 the repository
showed 0 open issues. The make scan command runs the local part before each push: pip-audit, bandit,
gitleaks and npm audit.

The fieldmind repository in Aikido after the last scan on 29 November 2026: 0 issues.

![Aikido repository page for fieldmind showing 0 issues](figures/aikido-repository.png)

The Aikido dashboard for the organisation on the same day: 0 grouped issues, 0 outside the
service-level agreement, 8 fixed within it.

![Aikido dashboard showing 0 open issues](figures/aikido-dashboard.png)

The repository's Aikido checks on the same day: open-source dependencies, exposed secrets, licences,
static code analysis (SAST), infrastructure as code, supply-chain malware, mobile manifests and
GitHub access control, each compliant with 0 issues.

![Aikido checks for fieldmind, all eight compliant with 0 issues](figures/aikido-checks.png)

## Residual risks

- **A model file rewritten in place with the same size and time.** The served-file check compares
  device, inode, size and modification time. A process of the laptop's own account that rewrites a
  model file in place and restores its size and time would pass; other accounts are kept out.
- **Parquet page headers that lie.** The build-time budgets are read from the footer, so a file
  whose page headers disagree with it is not refused by those checks. The dataset is downloaded at a
  pinned revision.
- **GitHub address allow list.** Restricting the organisation to known network addresses needs
  GitHub Enterprise Cloud, which the team does not have, and would also block the hosted runners that
  continuous integration uses. Instead every organisation member must use two-factor authentication
  (required since 29 November 2026). Aikido records this finding as accepted with that reason.
- **Labels can be steered by the text.** An instruction written into an entry changed the label in 2
  of 10 crafted entries for each classifier in the verification run of 28 November 2026; the grammar
  keeps every answer inside the label set.
- **Whoever holds the phone holds the token.** The paired phone keeps the token in its browser
  storage. Restarting the server with a new pairing token unpairs every phone.
