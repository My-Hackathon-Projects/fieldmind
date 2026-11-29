# Technical design

This page explains how FieldMind is built and why: the technology choices, the design of each
component, the report store, the key algorithms in plain words, and the trade-offs. The system view
is in [Architecture](ARCHITECTURE.md); the models are in [Dataset and models](DATASET_AND_MODELS.md).

## Technology choices

| Choice | What it does | Why |
| --- | --- | --- |
| Python 3.12, FastAPI, uvicorn, Pydantic | The application programming interface (API) on the laptop, served over HTTPS (the encrypted web protocol), with typed request schemas | Typed schemas with length limits validate every request before work starts; one process holds the store, the indexes and the clients to the model servers |
| ClickHouse chDB | The report store, inside the API process | A column store with SQL (the database query language) that needs no separate server or network port, so it runs offline and is not reachable from the Wi-Fi |
| llama.cpp and GGUF files | llama-server runs the three models on the laptop; GGUF is llama.cpp's model file format | Runs small models fast on Apple Metal (the Mac's graphics processor), supports a grammar that limits answers to the labels, and reports the probability of the first token |
| wllama | llama.cpp compiled to WebAssembly, running both classifiers in Safari on the phone | The same GGUF files and the same prompts as the laptop, with no app store install |
| faster-whisper (small.en, 8-bit) | Speech to text on the laptop | Accurate English speech recognition that runs on the laptop's processor without a network |
| Gradium Phonon 31m-en | Text to speech on the laptop | A small local voice; Gradium's cloud voice is optional and only used when switched on with a key |
| Safety layer | A list of safety terms next to the problem model | The model learned the crews' convention, which calls many kicks, stuck pipe and losses OK; the terms flag those whatever the convention, and each alert names its reason |
| Dockerfile | The lint, type check, tests and phone app lint in a Linux container | A reviewer can run every check without a Mac. The app itself does not run in the container: its model servers use Apple Metal through llama-server, which a Linux container on a Mac cannot reach |

## Component design

**API layer.** The app wraps every route in request limits (rate limit, pairing token, body size,
read deadline and the count of slow requests, all checked before the body is read), adds security
headers to every response, and maps errors to messages that name the field and rule but never repeat
the input.
Routes are grouped by feature: classify and entries, ask, incidents, hidden problems, stats, speech
and the phone's model files.

**Model client.** One asynchronous client talks to the three llama-servers on 127.0.0.1 with a key
only the API knows. Every request body is built by one set of functions that also switch thinking
off, as in training. A server that cannot be reached becomes a clear "model unavailable" error.

**Phone app.** Plain JavaScript modules with no build step: one module per tab, a recorder, the
on-device classifiers, the outbox and a service worker that keeps the app's files on the phone. Text
is always written as text, never as markup, and there is no inline script or style, so a strict
content security policy applies.

**Build pipeline.** Small Python modules for each step: data preparation, export to distil labs,
merging and conversion of the trained models, evaluation, and the requirements check that writes
[Requirements](REQUIREMENTS.md).

## The report store

One table holds every entry, from the Volve reports and from the field:

| Field | Meaning |
| --- | --- |
| id | The report's identifier and the entry's place in it; a field entry keeps the identifier the phone made |
| doc | The daily report the entry belongs to |
| wellbore | The wellbore, checked against the wellbores the store knows |
| date, t_start, t_end | The report day and the time the entry covers |
| comment | The crew's free text |
| md_m | Measured depth in metres, when the crew gave one |
| hours | How long the operation took |
| label | The activity label (one of 16) |
| problem, problem_type | The crew's problem flag and, when named, its type |
| split | Training, test or field |

The table is sorted by wellbore and start time, which suits the dashboard's per-wellbore sums and
the "what came next in this report" lookups. Every query is a fixed statement with bound parameters,
including the table name, so no query text is ever built from input. Field entries are capped (10,000
by default) and rebuilt away with the make db command.

## Key algorithms

**Problem alert.** The problem classifier answers under a grammar that allows only "problem" or
"OK". The probability of "problem" is read from the model's first answer token and compared with the
threshold, 0.25, chosen on training wells. In parallel, a matcher looks for safety terms: it splits
the entry into clauses, lowercases words and numbers, removes phrases that use a term in another
sense (such as a kick drill), skips negated terms, and counts an overpull only at 20 tonnes or more.
The entry is a problem when either fires, and the reply lists which: "crew-convention model",
"safety term" with the terms named, or both. The phone runs a line-for-line port of the same matcher
on the same term file, and a test runs the same cases through both.

**Retrieval.** Similar entries use TF-IDF (term frequency times inverse document frequency, a
word-weight score) over character pieces of two to four letters, which also matches misspellings
and shorthand, plus a weighted match on the crew's problem type. Ask Travis reads the wellbore, hole
section, depth, dates and kinds of trouble the question names, filters by them (dropping the least
certain filter when none match), and ranks by a mix of that TF-IDF score and BM25 (a keyword ranking)
over drilling word tokens, with a boost for problem entries when the question asks what went wrong.
The top five go to the answer model, each problem entry with the two entries that followed it.

**Incident matching.** An incident is a run of consecutive crew-flagged entries in one report, plus
the three entries the report logged after it, where the crew wrote what they did. Only incidents
from training-well reports with a named problem type that share a word with the new entry are
returned, ranked by the same mix as Ask Travis plus a bonus when the incident's problem type is one the
entry's words point to. The app claims no match: a match gate chosen on training wells did not
hold on the test wells (Dataset and models), so for every alert the panel shows and speaks
"No close past incident found. Here are the nearest reports for reference." and lists the incidents found, collapsed, each marked as a partial match.

**Offline sync.** An entry logged on the phone with a wellbore gets a random 16-byte identifier and
the phone's local time, and goes into the outbox in the browser's storage. The outbox sends entries
one at a time, oldest first. When the laptop is away or busy it waits 2 seconds, doubling up to a
minute; an entry the laptop refuses for good (too large or invalid) is kept aside with the reason.
The laptop labels each entry again with its own models and stores it once: a resent identifier is
answered from the store, so a retry after a lost reply cannot duplicate an entry.

## API

The laptop serves a JSON API over HTTPS on port 8443. Every path under /api needs the pairing token
as a bearer token in the Authorization header, except the health check; the phone gets the
token from the pairing QR code.

| Method and path | Token | Request | Response |
| --- | --- | --- | --- |
| GET /api/health | no | nothing | whether each model server is up, and the voice backend in use |
| GET /api/wellbores | yes | nothing | the wellbore names known to the store |
| GET /api/stats | yes | nothing | problem hours and entry counts by wellbore and activity, for the Dashboard |
| GET /api/ondevice | yes | nothing | for each classifier: its model file address, system prompt and labels; plus the alert threshold and safety terms, so the phone decides as the laptop does |
| POST /api/classify | yes | the entry text, up to two earlier entries of the same report, and an optional wellbore (with one, the entry is stored) | the activity label, problem or OK with its reasons, confidence and safety terms, three similar past entries, and the time taken |
| POST /api/entries | yes | an entry the phone logged while the laptop was away: its client id, wellbore, text, earlier entries and time | the stored entry and whether it is new; a resent id is answered from the store, so each entry is stored once |
| POST /api/incidents | yes | the entry text | the nearest past crew-flagged incidents from training wells, each with what happened and what the report logged next, and the fixed sentence that no close match is claimed |
| POST /api/ask | yes | a question and an optional wellbore | an answer that cites numbered entries, the sources, and the time taken |
| POST /api/tts | yes | the text to speak | the speech as a WAV file |
| POST /api/stt | yes | a recording (WAV, WebM or MP4 audio) as the request body | the transcript and the time taken |
| GET /api/hidden | yes | optional wellbore, reason (model, safety term or both), offset and page size | a page of report days with entries the crew logged as OK that FieldMind flags, or a not-ready message |
| GET or HEAD /models/activity.gguf and /models/problem.gguf | no | nothing | the two classifier files for the phone; public because the phone's model loader cannot send the token |

Everything else is the phone app itself, served as static files.

**Limits.** An entry is at most 2,000 characters, a question 500 and spoken text 1,200; a recording is
at most 5 MiB. Each client may make 30 API requests in 10 seconds, at most two slow requests (Ask,
speech to text and text to speech) run at once, and the store accepts at most 10,000 logged entries.
Each limit has an FM variable in server/settings.py.

**Errors.** Every error is JSON with a detail message: 401 without a valid token, 408 when a body
arrives too slowly, 413 when it is too large, 422 for an invalid request or an unusable recording,
429 past the rate or slow-request limit, 502 when a model server returns an error, 503 when a model
server or voice backend is unreachable, and 507 when the store is full.

## Configuration

Every setting is read from the environment or a local .env file, with defaults that run offline:
the pairing token (FM_TOKEN) and the key between the API and the model servers (FM_LLM_KEY), each
random when unset and refused when shorter than 32 characters; the laptop's address (FM_HOST_IP) and
the ports; the data folder; the speech model, the voice and the voice backend (local by default,
Gradium cloud only with GRADIUM_API_KEY); the rate limit (30 requests per 10 seconds by default), the
body read deadline (15 seconds) and the field entry cap (10,000). Settings that change what the app
flags (the safety terms, the problem threshold and the glossary) live in config/.

## Tools and libraries

| Name | Used for | When |
| --- | --- | --- |
| FastAPI, uvicorn, python-multipart | The HTTPS API, its server and the recording upload | Run time |
| httpx | Calls to the local model servers and the optional Gradium API | Run time |
| chdb | The ClickHouse chDB report store | Run time |
| pandas, pyarrow | Reading the Parquet reports and preparing data | Build and run time |
| scikit-learn | TF-IDF retrieval and the TF-IDF baseline | Build and run time |
| faster-whisper | Speech to text | Run time |
| ptts | Gradium Phonon text to speech | Run time |
| python-dotenv | Reading the .env file | Run time |
| qrcode | The pairing QR (quick response) code | Run time |
| huggingface_hub (the Hugging Face Hub client) | Downloading the dataset and models | Build time |
| torch (PyTorch), transformers, peft, Hugging Face accelerate | Merging the trained adapter into Qwen3-0.6B | Build time |
| Hugging Face datasets | Installed with the build tools; no FieldMind module imports it | Build time |
| tavily-python | Tavily search for the glossary | Build time |
| llama.cpp | llama-server on the laptop, the converter and llama-quantize for the GGUF files, and wllama on the phone | Build and run time |
| distil CLI (the distil labs command-line tool) | Training and downloading the models (distil slm download) | Build time |
| mkcert | The local HTTPS certificate | Setup |
| Homebrew | Installing llama.cpp, mkcert and Node | Setup |
| Node and ESLint | Linting the phone app | Development |
| ruff, mypy, pytest, pytest-cov, pip-tools, pip-audit, bandit, gitleaks | Lint, type checks, tests and coverage, locked installs, dependency and secret scans | Development and continuous integration |

## Trade-offs

- **A small model and a rule list, not one large model.** The 0.6 billion parameter classifiers run
  on a phone and label activity more accurately than the large cloud models we compared, but learned
  the crews' convention for problems. The safety terms fill the gap at the price of about one
  false-alarm event every two report-days; each alert says why it fired.
- **No match claimed, not a weak one.** Past incidents are offered as the nearest reports, quoted
  from the reports, with no claim that one fits; a gate that would claim a match held on training
  wells but not on the test wells.
- **8-bit files, not 4-bit.** The shipped 8-bit files keep the full-precision label on 97% of
  activity rows; 4-bit files are 38% smaller and score the same, but change more labels, so the
  smaller option is left for the phone as a decision ([roadmap](ROADMAP.md), item 8).
- **Ask Travis on the laptop only.** The answer model's file is about four times the size of a
  classifier's, too much for a phone tab, so Ask Travis and voice wait for the laptop.
- **One table, one process.** The store sits in the API process behind a lock, so there is no
  database server to secure or start, but requests to the store run one at a time.
- **Re-labelling on sync.** The laptop labels a synced entry again instead of trusting the phone's
  label, so every stored label comes from the same models, at the cost of a second model call.
