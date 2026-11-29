# Architecture

FieldMind is a laptop server and a phone web app on a local network with no internet. The laptop
runs every model, the report store and the HTTPS API. The phone is a progressive web app (PWA: a web
page installed on the home screen) that also runs both classifiers itself, so it keeps labelling
entries when the laptop is out of reach. This page describes the system as built; the models are in
[model.md](model.md) and the security controls in [security.md](security.md).

## System

```mermaid
flowchart LR
    subgraph PHONE["Phone (Safari or home-screen app)"]
        UI["Log, Ask and Dashboard tabs<br/>web/"]
        OD["Both classifiers on the phone<br/>wllama (llama.cpp in WebAssembly)"]
        OB[("Outbox<br/>entries waiting for the laptop")]
        UI --> OD
        UI --> OB
    end
    subgraph LAPTOP["Laptop, no internet"]
        API["HTTPS API (FastAPI)<br/>server/app.py, server/api.py<br/>port 8443"]
        ACT["llama-server 127.0.0.1:8081<br/>activity classifier, Qwen3-0.6B Q8_0"]
        PRB["llama-server 127.0.0.1:8082<br/>problem classifier, Qwen3-0.6B Q8_0"]
        ANS["llama-server 127.0.0.1:8083<br/>answer model, Qwen3-4B-Instruct-2507"]
        STT["faster-whisper small.en<br/>speech to text"]
        TTS["Gradium Phonon 31m-en<br/>text to speech"]
        DB[("ClickHouse chDB<br/>data/fieldmind.chdb")]
        IDX["Retrieval index in memory<br/>TF-IDF and BM25"]
        API --> ACT
        API --> PRB
        API --> ANS
        API --> STT
        API --> TTS
        API <--> DB
        API --> IDX
    end
    PHONE <-- "HTTPS on the local Wi-Fi<br/>pairing token" --> API
```

Each classifier is one GGUF file (llama.cpp's model format) with its weights stored at 8 bits
(Q8_0), 610 MiB. `make serve` (`server/serve.py`) starts the three llama-servers on 127.0.0.1,
waits until each is healthy, then serves the API and the app over HTTPS. Ctrl+C stops all of them.

## Components

| Component | What it does | Files |
| --- | --- | --- |
| App and routes | Builds the app: request limits, security headers, error mapping, the API routes and the web app's files | `server/app.py`, `server/api.py`, `server/schemas.py` |
| Request limits and pairing | Rate limit, pairing token, slow-request count, body size and read deadline, before any body is read | `server/limits.py`, `server/ratelimit.py`, `server/auth.py`, `server/upload.py`, `server/pairing.py` |
| Settings | Every variable (`FM_TOKEN`, `FM_HOST_IP`, ports, limits), read from the environment or `.env` | `server/settings.py` |
| Model client | Asks the llama-servers for the activity label, the problem probability and the answer | `server/llm.py`, `server/prompts.py`, `pipeline/inference/chat.py` |
| Problem decision | Problem when the model's probability is at least the threshold or the entry names a safety term | `server/safety.py`, `server/problem_threshold.json`, `server/safety_terms.json` |
| Store | Every report entry and every field entry in chDB, with wellbores checked against an allow list | `server/store.py`, `pipeline/data/load_chdb.py` |
| Retrieval | Similar past entries for a new entry, and the sources for a question | `server/retrieval.py`, `server/ranking.py`, `server/drilltext.py`, `server/question.py` |
| Speech | faster-whisper hears, Phonon speaks, with drilling shorthand spoken as words; Gradium's cloud voice only when chosen | `server/voice/` |
| Model files for the phone | Serves exactly the two classifier files, checked against start-up | `server/modelfiles.py` |
| Model servers | Starts llama-server bound to 127.0.0.1 with a private key file and log | `server/serve.py`, `pipeline/inference/llama_server.py` |
| Phone app | Tabs, recording, Ask, Dashboard, the on-device classifiers, the outbox and the offline service worker | `web/index.html`, `web/js/`, `web/sw.js`, `web/vendor/wllama/` |

## Request flows

**Classify an entry (laptop path).** The phone posts `/api/classify` with the entry, up to two
earlier entries and an optional wellbore. The API asks the activity server for one label and the
problem server for its first-token probability of `problem`, both under a grammar that allows only
the labels, and looks up three similar past entries, all at once. The problem decision applies the
threshold (0.25) and the safety terms and returns the reasons. With a wellbore, the entry is stored
in chDB and added to the retrieval index.

```mermaid
sequenceDiagram
    participant P as Phone
    participant A as API
    participant C as Classifiers (8081, 8082)
    participant R as Retrieval and chDB
    P->>A: POST /api/classify {text, earlier, wellbore}
    par
        A->>C: activity label (grammar: 16 labels)
    and
        A->>C: P(problem) from the first token
    and
        A->>R: 3 similar past entries
    end
    A->>A: problem if P is at least 0.25 or a safety term matches
    A->>R: store the entry (when a wellbore is set)
    A-->>P: activity, problem, reasons, similar entries, time
```

**The phone's own path.** With **On this phone** switched on, the phone fetches the prompts, labels,
threshold and safety terms from `/api/ondevice` and the two Q8_0 files from `/models/`, and keeps
them, so the models also start without the laptop. Each entry is then labelled on the phone with
the laptop's logic (`web/js/ondevice.js`): the same prompts and labels, the problem probability
read from one request per label, and the same threshold and safety terms. An entry logged with a wellbore goes into the outbox in the browser's storage.

**Entries sync.** The outbox sends each entry to `/api/entries`, oldest first, with an id made on
the phone and the time it was logged. The laptop labels it again with its own models and stores it
once: a resent id is answered from the store. An entry the laptop cannot take now (laptop away,
too many requests) is retried later with a growing wait, up to a minute; one it refuses for good
(too large or invalid) is kept aside with the reason.

**Ask.** `/api/ask` reads the wellbore, section, depth, dates and problem words a question names,
ranks past entries (TF-IDF word-weight similarity over character pieces, BM25 keyword ranking over
drilling word tokens, a boost for problem entries when the question asks what went wrong) and
takes the top five. Each problem entry among them comes with the two entries that followed it in
its report, where what was done about the problem is logged. The answer model must answer only
from those numbered sources and cite them as [n], or say the entries do not cover the question;
the API drops any citation to a source it did not send.

**Speech.** `/api/stt` takes one recording of up to 5 MiB (the phone stops at 60 seconds) and
returns the faster-whisper transcript, which the user can edit. `/api/tts` rewrites drilling
shorthand as spoken words and returns Phonon's WAV audio. Both run on the laptop, so Ask and voice
wait for the laptop when the phone is on its own.

## Data store

`make db` loads `data/activities.parquet` (22,528 prepared entries from 1,718 reports) into the
chDB store `data/fieldmind.chdb`. The API opens it once, keeps it behind a lock, queries it with
fixed statements and bound parameters, and adds field entries from the laptop and the phone (at
most `FM_MAX_FIELD_ENTRIES`, 10,000 by default). The retrieval index is built in memory from the
store at start-up. The Dashboard tab shows problem hours by wellbore and activity from `/api/stats`.
`make db` again rebuilds the store without field entries.

## Build time

Everything that needs the internet happens before the demo:

```mermaid
flowchart LR
    HF["Hugging Face dataset<br/>make raw-data, pinned revision"] --> PREP["make data<br/>clean, label, context,<br/>split by whole well"]
    PREP --> BASE["make baselines<br/>keyword rules, TF-IDF"]
    PREP --> DL["distil labs<br/>teacher, synthetic data,<br/>training"]
    TAV["Tavily<br/>make glossary"] --> GL["server/glossary.json"]
    DL --> GG["make gguf<br/>merge, GGUF, Q8_0"]
    GG --> PROV["make provenance<br/>distil/provenance.json"]
    PREP --> DB["make db<br/>data/fieldmind.chdb"]
    GG --> EV["make evaluate<br/>results/metrics.json"]
    EV --> REQ["make check-requirements<br/>docs/requirements.md"]
```

The data steps are in `pipeline/data/`, the GGUF steps in `pipeline/inference/`, the evaluation in
`pipeline/evaluation/` and the requirement checks in `pipeline/requirements/`. The distil labs job
descriptions and configs are in `distil/activity/` and `distil/problem/`. The glossary of drilling
abbreviations, built with Tavily from public definitions, gives the answer model the meaning of
the shorthand a question or source uses. Aikido scans the repository from its dashboard.

## Security boundaries

Only the HTTPS API listens on the network, and only when `FM_HOST_IP` or `HOST` names the laptop's
address; the model servers listen on 127.0.0.1 with a key only the API knows. Every `/api` route
except health needs the pairing token, checked before the body is read. The app makes no network
call at run time, and its pages may connect only to their own origin. Details and tests:
[security.md](security.md).

## Hackathon requirements

The rules this system is built for: a team of at most 5 people, at least 4 partner technologies,
a public GitHub repository with the full source, a README with setup steps and every API,
framework and tool used, a 2-minute demo video, and, for the Going Offline track, a model trained
on distil labs that runs on the team's own hardware and is compared with its base model on
held-out data. Each requirement, its evidence and its status are in
[requirements.md](requirements.md), written by `make check-requirements`.
