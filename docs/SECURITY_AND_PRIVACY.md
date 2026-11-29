# Security and privacy

FieldMind runs on a laptop and a phone on a local Wi-Fi network with no internet. The phone reaches
only the laptop's application programming interface (API), over HTTPS (the encrypted web protocol)
and only with the pairing token; the model servers and the report store are not reachable from the
network. Each control below names its threat and the tests that prove it. Every test (named as
file::test) runs in make test and in continuous integration (GitHub Actions) on every push to main
and every pull request, unless it says otherwise.

## Privacy

By default nothing leaves the two devices; the optional Gradium cloud voice is off unless configured
(FM_VOICE_BACKEND set to gradium and a Gradium key, both FM variables, the FM_ settings in
server/settings.py). Every model, the report store and the speech models run on the laptop, and the
two classifiers also run on the phone. At run time the server starts Hugging Face in offline mode,
and the content security policy lets the app's pages connect only to their own origin.

make e2e runs the whole stack under the macOS sandbox with outbound network denied except to the
laptop, checks that outside connections and name lookups are refused, and calls every feature in its
list. It needs the models, so it runs on the laptop, not in continuous integration; the latest run
is recorded in [Requirements](REQUIREMENTS.md), row OFFLINE-1.

- tests/e2e/test_offline.py (marked e2e)

## Controls and their tests

**Secrets in git** (.gitignore, .github/workflows/ci.yml). The .env file, the
certs folder and every .pem file are ignored by git; continuous integration and make scan run
gitleaks over the full history. The voice tests use obviously fake keys, listed in the gitleaks
ignore file.

- tests/security/test_secret_files.py::test_a_secret_file_is_ignored_by_git
- tests/security/test_secret_files.py::test_no_secret_file_is_tracked
- tests/security/test_supply_chain.py::test_secrets_are_scanned_over_the_full_history

**Tampered dependencies** (requirements files, Makefile). Every package is locked with its sha256
hash (a file fingerprint) by pip-tools, and installs refuse anything else. make scan runs pip-audit
over the three lock files, bandit (a Python security linter) over the server, and npm audit over the
phone app's development tools (ESLint, never served to the phone).

- tests/security/test_supply_chain.py::test_every_dependency_is_pinned_with_its_hashes
- tests/security/test_supply_chain.py::test_installs_refuse_a_package_whose_hash_is_not_locked
- tests/security/test_supply_chain.py::test_make_scan_audits_the_python_and_the_phone_app_dependencies
- tests/security/test_supply_chain.py::test_ci_audits_the_phone_app_dependencies

**Someone on the same Wi-Fi calls the API** (server/limits.py, server/auth.py). The token is checked
in constant time before any body is read and again on every protected route, and is printed only to
a terminal.

- tests/server/test_limits.py::test_a_flood_without_the_token_is_refused_before_any_of_it_is_read
- tests/server/test_limits.py::test_invalid_json_without_the_token_is_401_not_422
- tests/server/test_api.py::test_protected_routes_need_the_pairing_token
- tests/server/test_app.py::test_output_that_is_not_a_terminal_gets_the_address_without_the_token

**A guessable token** (server/settings.py). A configured pairing token or model server key shorter
than 32 characters stops the server without repeating it; without one, a random 43-character token
is made.

- tests/server/test_settings.py::test_a_short_secret_is_refused_without_echoing_it
- tests/server/test_settings.py::test_a_secret_of_32_characters_loads
- tests/server/test_settings.py::test_a_token_is_generated_when_none_is_set

**A client floods or stalls the laptop** (server/limits.py, server/ratelimit.py, server/upload.py,
server/store.py). Every limit in [Technical design](TECHNICAL_DESIGN.md#api) is enforced: sizes
whether declared or streamed, a rate limit that unpaired requests cannot use up, two slow requests
per client, a 15-second body deadline, recordings that would decode past 120 seconds, and a full
field log, each refused before any model runs.

- tests/server/test_limits.py::test_json_over_the_cap_is_413_before_it_is_parsed
- tests/server/test_limits.py::test_a_declared_length_over_the_cap_is_refused_without_reading
- tests/server/test_limits.py::test_a_chunked_recording_stops_at_the_audio_cap
- tests/server/test_limits.py::test_requests_past_the_rate_limit_get_429_with_retry_after
- tests/server/test_limits.py::test_a_flood_without_the_token_does_not_use_up_the_paired_budget
- tests/server/test_api.py::test_a_full_field_log_is_507_before_any_model_runs
- tests/server/test_limits.py::test_only_two_slow_requests_per_client_run_at_once
- tests/server/test_limits.py::test_speech_counts_as_a_slow_request
- tests/server/test_limits.py::test_a_body_that_stops_arriving_gets_408_and_frees_its_slow_slot
- tests/server/voice/test_voice_local.py::test_a_recording_past_the_limit_is_refused_before_the_model_loads

**Malformed or hostile input** (server/schemas.py, server/store.py, server/voice/). Every body is a
typed schema with length limits; a wellbore must be one the store knows; a phone entry's time must
fall within the last 30 days; uploads must be audio of a known type. The store uses fixed statements
with bound parameters, and the classifiers answer under a grammar that allows only their labels.

- tests/server/test_api.py::test_invalid_input_is_rejected_before_any_model_runs
- tests/server/test_api.py::test_an_invalid_phone_entry_is_rejected_before_anything_runs
- tests/server/test_api.py::test_stt_rejects_a_missing_empty_or_unsupported_upload
- tests/server/test_store.py::test_an_entry_for_an_unknown_wellbore_is_rejected
- tests/server/voice/test_voice_local.py::test_audio_that_cannot_be_decoded_is_rejected_before_the_model_loads

**Errors leak input or secrets** (server/app.py). A validation error names the field and the rule,
never the value; an unknown wellbore or upload name is not repeated; a rejected Gradium key is not
logged.

- tests/server/test_limits.py::test_a_422_names_the_field_and_the_rule_but_never_echoes_the_input
- tests/server/test_api.py::test_an_unknown_wellbore_is_refused_without_echoing_it
- tests/server/test_api.py::test_an_unsupported_upload_is_refused_without_echoing_its_name
- tests/server/voice/test_voice_select.py::test_a_rejected_key_falls_back_to_local_without_logging_the_key

**Path tricks around model, data and log files** (pipeline/paths.py, server/modelfiles.py,
pipeline/inference/). A path that leaves its folder, including through a symbolic link, is refused,
and so is a file or folder another account can change. The two classifier files are checked at
start-up, opened relative to the models folder without following links, and served only while they
are still the file start-up recorded: same device, inode (the number that identifies a file on its
disk), size and modification time. The adapter archive is unpacked only if every member stays inside
the destination, and model server logs and key files are private to the account.

- tests/pipeline/test_paths.py::test_a_path_that_climbs_out_is_refused
- tests/pipeline/test_paths.py::test_a_symlink_that_points_out_is_refused
- tests/pipeline/test_paths.py::test_a_file_others_can_write_is_refused
- tests/server/test_modelfiles.py::test_a_symlink_swapped_in_after_start_is_refused
- tests/server/test_modelfiles.py::test_a_hard_link_to_another_file_swapped_in_after_start_is_refused
- tests/server/test_modelfiles.py::test_a_file_rewritten_in_place_after_start_is_refused
- tests/server/test_api.py::test_no_other_file_is_reachable_under_models
- tests/pipeline/inference/test_unpack.py::test_names_that_leave_the_folder_are_refused
- tests/pipeline/inference/test_llama_server.py::test_the_key_file_is_private_and_removed_afterwards

The two classifier files are served without the token because the phone's loader sizes the download
with a request that cannot carry it. They hold model weights only, no report text.

**A hostile web page or injected script** (server/security.py, web/). Every response, refusals
included, carries a content security policy that allows scripts, styles and connections only from
the app's own origin, workers from that origin and in-memory addresses, and WebAssembly (the
portable binary format the on-device models run in), and forbids framing. Other headers stop
content-type guessing and referrer leaks and allow the microphone but not the camera or location.
The page has no inline script, style or event handler and writes text only as text; the interactive
API documentation is off; the service worker answers only its own origin. The app sends no
cross-origin resource sharing headers, so a page on another site cannot use the phone's token.

- tests/security/test_response_headers.py::test_every_response_carries_the_whole_content_security_policy
- tests/security/test_response_headers.py::test_every_response_carries_the_whole_permissions_policy
- tests/server/test_app.py::test_responses_carry_security_headers_even_when_refused
- tests/server/test_app.py::test_api_docs_are_disabled
- tests/web/test_web.py::test_index_has_no_inline_script_style_or_handlers
- tests/web/test_web.py::test_modules_add_no_markup_inline_style_or_code_strings
- tests/web/test_web.py::test_service_worker_refuses_requests_to_other_origins
- tests/security/test_cross_origin.py::test_a_request_from_another_origin_gets_no_cors_header
- tests/security/test_cross_origin.py::test_a_preflight_from_another_origin_is_not_approved

**Someone listens on the local network** (server/serve.py, pipeline/inference/llama_server.py).
HTTPS with a locally made certificate. make serve and make run bind the API to 127.0.0.1 unless the
laptop's address is configured, and warn that no phone can then pair; the model servers always bind
to 127.0.0.1 and need a key only the API knows.

- tests/security/test_binding.py::test_the_api_binds_to_loopback_by_default
- tests/server/test_serve.py::test_a_loopback_address_warns_that_no_phone_can_pair
- tests/pipeline/inference/test_llama_server.py::test_server_binds_to_localhost_with_jinja_and_a_key_file
- tests/server/test_serve.py::test_servers_and_api_share_the_keys_and_stop_after_the_api

**A tampered build step** (.github/workflows/ci.yml). Every workflow action is pinned to a full
40-character commit, checkouts keep no git credentials, and the workflow may only read the
repository.

- tests/security/test_supply_chain.py::test_every_action_is_pinned_to_a_full_commit
- tests/security/test_supply_chain.py::test_every_checkout_leaves_no_git_credentials_behind
- tests/security/test_supply_chain.py::test_workflows_may_only_read_the_repository

**A hostile dataset file at build time** (pipeline/data/load.py). The loader checks the number and
size of files and the row, column and text budgets in each Parquet footer before reading, and caps
every text field.

- tests/pipeline/data/test_load.py::test_too_many_bytes_are_refused
- tests/pipeline/data/test_load.py::test_text_that_decodes_past_the_budget_is_refused_before_it_is_expanded

## Aikido

Aikido scans the repository from its dashboard: code (SAST, static application security testing),
secrets, dependencies, infrastructure as code, licences, supply-chain malware, mobile manifests and
GitHub access control. It also ran a penetration test of the app, whose findings were closed in the
Aikido dashboard as the screenshots show. make scan is the local equivalent, not Aikido: pip-audit,
bandit, gitleaks and npm audit. After the last scan on 29 November 2026, the repository had 0 issues:

![Aikido repository page for fieldmind showing 0 issues](figures/aikido-repository.png)

The organisation dashboard: 0 grouped issues, 0 outside the SLA (service-level agreement), 8 fixed
within it.

![Aikido dashboard showing 0 open issues](figures/aikido-dashboard.png)

The repository's eight Aikido checks, each compliant.

![Aikido checks for fieldmind, all eight compliant with 0 issues](figures/aikido-checks.png)

## Residual risks

- **A model file rewritten in place with the same size and time** by a process of the laptop's own
  account would pass the served-file check; other accounts are kept out.
- **Parquet page headers that disagree with the footer** are not refused by the build-time budgets.
  The dataset is downloaded at a pinned revision.
- **No GitHub address allow list:** it needs GitHub Enterprise Cloud and would block the hosted
  runners. Two-factor authentication is required instead (since 29 November 2026); Aikido records
  the finding as accepted.
- **Labels can be steered by the text.** An instruction written into an entry changed the label in 2
  of 10 crafted entries for each classifier on 28 November 2026; the grammar keeps every answer
  inside the label set.
- **Whoever holds the phone holds the token.** It is kept in the browser's storage; restarting the
  server with a new pairing token unpairs every phone.
