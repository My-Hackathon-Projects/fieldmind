# Technical design

How FieldMind is built and why: the technology choices, each component, the report store, the key
algorithms in plain words, the API and the trade-offs. The system view is in
[Architecture](ARCHITECTURE.md); the models are in [Dataset and models](DATASET_AND_MODELS.md).

## Technology choices

- **FastAPI with Pydantic** serves the application programming interface (API) over HTTPS (the
  encrypted web protocol): typed schemas with length limits validate every request before work
  starts, and one process holds the store, the indexes and the model clients.
- **ClickHouse chDB** is the report store inside that process: SQL (the database query language)
  with no server or network port, so it runs offline and is not reachable from the Wi-Fi.
- **llama.cpp** runs the three models as GGUF files (llama.cpp's model file format) with llama-server
  on Apple Metal (the Mac's graphics processor), with a grammar that limits answers to the labels and
  the probability of the first token. **wllama**, llama.cpp compiled to WebAssembly (a portable
  binary format browsers run at near-native speed), runs the same prompts in Safari on 4-bit
  copies of the classifiers (make phone-gguf) with a 1,536-token context, so both fit an iPhone tab.
- **faster-whisper and Gradium Phonon** give local speech in and out, with the voice "Trevor" for
  Travis; the Gradium cloud voice is used only when FM_VOICE_BACKEND is gradium and a key is set.
- **A safety layer** of terms next to the problem model flags kicks, stuck pipe and losses that the
  crews' convention calls OK, and each alert names its reason.
- **The Dockerfile** runs every check in a Linux container. Serving is tested only on macOS on Apple
  silicon; it has not been tested on Linux.

## Component design

**API layer.** Request limits run before any body is read, security headers go on every response,
and errors name the field and rule but never repeat the input. **Model client.** One asynchronous
client reaches the three llama-servers on 127.0.0.1 with a key only the API knows; one set of
functions builds every request body and switches thinking off, as in training. **Phone app.** Plain
ES modules (JavaScript's standard module files) with no build step: one per tab, a recorder, the
on-device classifiers, the outbox and a service worker; no inline script or style, so a strict
content security policy applies.

## The report store

One chDB table holds every entry, from the Volve reports and from the field: its identifier (a field
entry keeps the one the phone made), report, wellbore, date, start and end time, the crew's text,
measured depth, hours, activity label, the crew's problem flag and type, and the split (training,
test or field). It is sorted by wellbore and start time, which suits the dashboard's sums and the
"what came next in this report" lookups. Every query is a fixed statement with bound parameters,
including the table name, so no query text is built from input. Field entries are capped and
removed by rebuilding the store with make db.

## Key algorithms

**Problem alert.** The problem classifier answers "problem" or "OK" under a grammar; the probability
of "problem", read from the first token, is compared with the threshold 0.25. A matcher looks for
safety terms in parallel, skipping other senses (such as a kick drill) and negations, and counting an
overpull only at 20 tonnes or more. Either makes the entry a problem, and the reply names which. The
phone runs a line-for-line port of the matcher on the same term file; a test runs the same cases
through both.

**Retrieval.** TF-IDF (term frequency times inverse document frequency, a word-weight score) over
character pieces of two to four letters finds similar entries despite misspellings and shorthand.
Ask Travis filters by the wellbore, section, depth, dates and kinds of trouble the question names,
ranks by that score mixed with BM25 (a keyword ranking), and sends the top five, each problem entry
with the two entries after it, to the answer model.

**Incidents.** An incident is a run of crew-flagged entries in one training-well report plus the
three entries logged after it, ranked by the same mix. No match is claimed, because a match gate did
not hold on the test wells ([Dataset and models](DATASET_AND_MODELS.md)).

**Offline sync.** A phone entry gets a random 16-byte identifier and waits in the browser's storage;
the outbox sends one at a time, oldest first, backing off from 2 seconds to a minute, and keeps aside
an entry refused for good. The laptop labels it again and stores it once, so a retry cannot
duplicate it.

## API

A JSON (JavaScript Object Notation) API over HTTPS on port 8443. Every /api path except the health
check needs the pairing token, which the phone gets from the pairing QR (quick response) code.

| Method and path | Token | Request | Response |
| --- | --- | --- | --- |
| GET /api/health | no | nothing | whether each model server is up, and the voice backend |
| GET /api/wellbores | yes | nothing | the wellbores known to the store |
| GET /api/stats | yes | nothing | problem hours and entry counts by wellbore and activity |
| GET /api/ondevice | yes | nothing | each classifier's file address, system prompt and labels, the alert threshold and the safety terms |
| POST /api/classify | yes | entry text, up to two earlier entries, optional wellbore (which stores the entry) | activity, problem or OK with reasons, confidence and safety terms, three similar past entries (similar), time taken |
| POST /api/entries | yes | an entry logged on the phone: client id, wellbore, text, earlier entries, time | the stored entry, whether it is new, and similar past entries (similar); a resent id is answered from the store |
| POST /api/incidents | yes | entry text | the nearest past crew-flagged incidents, each with what happened and what the report logged next, and the fixed no-match sentence |
| POST /api/ask | yes | a question, optional wellbore | an answer citing numbered entries, the sources, time taken |
| POST /api/tts | yes | text to speak | WAV audio |
| POST /api/stt | yes | a WAV, WebM or MP4 recording as the body | the transcript, time taken |
| GET /api/hidden | yes | optional wellbore, reason (model, safety term or both), offset, page size | a page of report days with flagged entries the crew logged as OK, or a not-ready message |
| GET /api/brief | yes | a wellbore | the shift brief of its last 12 report hours: the window's entries numbered for citation, the flagged ones (logged as a problem, or logged as OK and flagged by FieldMind) and the hidden problems among them, hours by activity, sentences that each quote one entry or count the entries they cite, and the text Travis speaks (whole sentences within the spoken text limit, no citation numbers); without readable flags, the hidden problems are left out and a message says why |
| GET or HEAD /models/activity.gguf and /models/problem.gguf | no | nothing, or a byte range | the two classifier files; public because the phone's model loader cannot send the token |

Everything else is the phone app, served as static files.

**Shift brief window.** The wellbore's entries in the store are taken in start time order (a field
entry sorts at the start of its day). Walking back from the newest, an entry is in the window
while the entries newer than it log less than 12 hours in total, so the window holds whole entries
and logs at least 12 hours when the wellbore has them; its oldest entry may start before the 12
hours. Stored report entries are not classified again: FieldMind's flags come from the flags file
that Hidden problems reads, and a field entry counts with the label it was stored with. No model
writes the brief.

**Limits.** Bodies are at most 64 KiB (kibibytes), recordings 5 MiB (mebibytes), entries 2,000
characters, questions 500, spoken text 1,200. Each client may make 30 API requests in 10 seconds and
run two slow requests (Ask, speech to text, text to speech) at once; a body must arrive within 15
seconds; the store takes 10,000 field entries. Only the rate limit (FM_RATE_LIMIT_REQUESTS,
FM_RATE_LIMIT_WINDOW_S), the read deadline (FM_BODY_READ_S) and the field entry cap
(FM_MAX_FIELD_ENTRIES) have FM variables, the FM_ settings in server/settings.py; the others are
fixed there.

**Errors.** Errors are JSON with a detail message: 401 without a valid token, 404 for any path under
/models other than the two classifier files, 405 for a method a route does not take, 408 when a body
arrives too slowly, 413 when it is too large, 416 (only a content-range header, no body) for a byte
range outside a model file, 422 for an invalid request or an unusable recording, 429 past the rate
or slow-request limit, 502 when a model server returns an error, 503 when a model server, voice
backend or model file is unavailable, and 507 when the store is full.

## Configuration

Settings come from the environment or a local .env file, with defaults that run offline: FM_TOKEN
and FM_LLM_KEY (pairing token and model server key, random when unset, refused under 32
characters), FM_HOST_IP, the ports, the data folder, the speech model and voice, and
FM_VOICE_BACKEND (local unless set to gradium with GRADIUM_API_KEY). What the app flags (safety
terms, threshold, glossary) lives in config/.

## Tools and libraries

| Name | Used for | When |
| --- | --- | --- |
| Python 3.12, FastAPI, Pydantic, uvicorn, python-multipart, python-dotenv, qrcode | The HTTPS API, its server, the recording upload, the .env file and the pairing QR code | Run time |
| httpx | Calls to the local model servers and the optional Gradium API | Run time |
| chdb | The ClickHouse chDB report store | Run time |
| pandas, pyarrow, scikit-learn | Reading the Parquet reports, preparing data, TF-IDF retrieval and baseline | Build and run time |
| faster-whisper, ptts | Speech to text; Gradium Phonon text to speech | Run time |
| wllama 4.0.0 | The classifiers in the phone's browser, vendored in web/vendor/wllama | Run time |
| llama.cpp | llama-server, the GGUF converter and llama-quantize | Build and run time |
| huggingface_hub (the Hugging Face Hub client) | Downloading the dataset and models | Build time |
| torch (PyTorch), transformers, peft (parameter-efficient fine-tuning), Hugging Face accelerate | Merging the trained adapter into Qwen3-0.6B | Build time |
| Hugging Face datasets | Installed with the build tools; no FieldMind module imports it | Build time |
| tavily-python | Tavily search for the glossary | Build time |
| distil CLI (the distil labs command-line tool) | Training and downloading the models (distil slm download) | Build time |
| matplotlib | Drawing the results chart (docs/figures/contestants.png), in a separate environment | Build time |
| mkcert, Homebrew | The local HTTPS certificate; installing llama.cpp, mkcert and Node | Setup |
| Node, ESLint, Playwright | Linting the phone app; browser tests in Chromium and WebKit (make e2e) | Development |
| ruff, mypy, pytest, pytest-cov, pip-tools, pip-audit, bandit, gitleaks, PyYAML | Lint, type checks, tests and coverage, locked installs, dependency and secret scans, YAML (plain-text configuration) files in tests | Development and continuous integration |

**Pinned downloads.** Pinned: the dataset (DATASET_REVISION in the Makefile), the Qwen3-0.6B merge
base (pipeline/inference/merge_lora.py), the llama.cpp converter (distil/provenance.json) and
gradium/phonon-31m-en (a revision in the README). Not pinned: the answer model, faster-whisper
small.en and gradium/phonon-voices.

## Trade-offs

- **A small model plus a rule list**, not one large model: it fits a phone and wins on activity, and
  the safety terms cover the crews' convention at about one false-alarm event every two report-days.
- **No incident match claimed** rather than a weak one.
- **8-bit files, not 4-bit:** 4-bit files are 38.0% smaller and score the same but change more
  activity labels ([roadmap](ROADMAP.md)).
- **Ask Travis on the laptop only:** the answer model is about four times a classifier's size.
- **One table in one process:** no database server to secure, but store requests run one at a time.
- **Re-labelling on sync:** every stored label comes from the same models, at a second model call.
