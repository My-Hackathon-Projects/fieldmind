# Architecture

FieldMind is a laptop server and a phone web app on a local Wi-Fi network with no internet. The
laptop runs every model, the report store and an application programming interface (API) served
over HTTPS, the encrypted web protocol. The phone runs a progressive web app (a web page installed
on the home screen) that can also run both classifiers itself, so it keeps labelling entries when
the laptop is out of reach. The phone's classifiers run in wllama, which is llama.cpp compiled to
WebAssembly, a portable binary format browsers run at near-native speed. How each part is built:
[Technical design](TECHNICAL_DESIGN.md).

## System

```mermaid
flowchart LR
    subgraph PHONE["Phone: Safari or home-screen app"]
        UI["Log, Ask Travis, Hidden problems<br/>and Dashboard"]
        OD["Both classifiers on the phone<br/>wllama: llama.cpp in WebAssembly"]
        OB[("Outbox<br/>entries waiting for the laptop")]
        UI --> OD
        UI --> OB
    end
    subgraph LAPTOP["Laptop: no internet"]
        API["HTTPS API: FastAPI<br/>pairing token, limits, safety rules"]
        ACT["Activity classifier<br/>Qwen3-0.6B, llama-server"]
        PRB["Problem classifier<br/>Qwen3-0.6B, llama-server"]
        ANS["Answer model<br/>Qwen3-4B-Instruct-2507, llama-server"]
        VOICE["Speech: faster-whisper in,<br/>Gradium Phonon out"]
        DB[("Report store<br/>ClickHouse chDB")]
        IDX["Retrieval and incident index<br/>in memory"]
        API --> ACT
        API --> PRB
        API --> ANS
        API --> VOICE
        API <--> DB
        API --> IDX
    end
    PHONE <-- "HTTPS on the local Wi-Fi" --> API
```

## Data flow

**Log an entry.** The phone sends the entry, up to two earlier entries and an optional wellbore. The
laptop asks both classifiers and looks up three similar past entries at once, applies the problem
decision, and returns the label, the decision with its reasons, and the similar entries; with a
wellbore it also stores the entry. With "Run models on this phone" on, the phone labels the entry
itself with the same files, prompts, threshold and safety terms, and queues an entry logged with a
wellbore in its outbox.

**What fixed it last time.** For a problem entry the laptop returns up to three past crew-flagged
incidents from the training-well reports, each with the entries its report logged next, as the
nearest reports for reference; the app claims no match.

**Ask Travis.** The laptop reads what the question names (wellbore, section, depth, dates, kinds of
trouble), ranks past entries and sends the top five, each problem entry with the two entries that
followed it, to the answer model. The model must cite them or say the entries do not cover the
question; citations to sources it was not sent are dropped.

**Hidden problems.** Past entries the crew logged as OK that the problem decision flags, from a file
built ahead of time by make flags, grouped by wellbore and day.

**Sync.** The outbox sends each waiting entry, oldest first, with an identifier made on the phone.
The laptop labels it again with its own models and stores it once; a resent identifier is answered
from the store.

## What runs where, and the offline boundary

| Component | Where | Network at run time |
| --- | --- | --- |
| HTTPS API: pairing, limits and security headers before any work, then the routes | Laptop, in one process with the report store (ClickHouse chDB) and the in-memory retrieval index | Local Wi-Fi, only when the laptop's address is configured |
| Activity and problem classifiers (distil labs trained Qwen3-0.6B, 8-bit GGUF files, 610 MiB each) and the problem decision (threshold and safety terms from config/) | Laptop (llama-server) and phone (wllama), same files and rules | None |
| Answer model (Qwen3-4B-Instruct-2507, 4-bit), retrieval and incidents | Laptop | None |
| Speech to text (faster-whisper small.en) and text to speech (Gradium Phonon 31m-en, voice "Trevor") | Laptop | None by default; the Gradium cloud voice only when FM_VOICE_BACKEND is set to gradium and a Gradium key is given |
| Phone app: tabs, recording, on-device classifiers, the outbox and the service worker that keeps the app's files on the phone | Phone, in Safari | Local Wi-Fi to the laptop only |
| distil labs training, Tavily glossary search, Aikido scans, model downloads | Build laptop, before use | Build time only |

GGUF is llama.cpp's model file format and MiB a mebibyte (1,048,576 bytes); FM_VOICE_BACKEND is one
of the FM variables, the FM_ settings in server/settings.py.

The offline boundary is the local Wi-Fi. Only the laptop's HTTPS API listens on it, and only when the
laptop's address is configured; the three model servers listen on the laptop itself (127.0.0.1,
ports 8081, 8082 and 8083) with a key only the API knows. At run time nothing calls the internet: the
server starts Hugging Face in offline mode, and the app's pages may connect only to their own origin.
The make e2e command runs every feature with outbound network denied
([Security and privacy](SECURITY_AND_PRIVACY.md)).

## Build time

Everything that needs the internet happens before use. TF-IDF (term frequency times inverse document
frequency) is a word-weight baseline and similarity.

```mermaid
flowchart LR
    HF["Hugging Face dataset<br/>pinned revision"] --> PREP["Prepare data<br/>clean, label, context,<br/>split by whole well"]
    PREP --> BASE["Baselines<br/>keyword rules, TF-IDF"]
    PREP --> DL["distil labs<br/>teacher, synthetic data,<br/>training"]
    TAV["Tavily search"] --> GL["Drilling glossary<br/>config/glossary.json"]
    DL --> GG["Merge, convert to GGUF,<br/>quantise to 8 bits"]
    GG --> PROV["Provenance record<br/>distil/provenance.json"]
    PREP --> DB["Report store"]
    GG --> EV["Evaluation<br/>results/metrics.json"]
    EV --> REQ["Requirements check<br/>docs/REQUIREMENTS.md"]
```

The models and their scores: [Dataset and models](DATASET_AND_MODELS.md).
