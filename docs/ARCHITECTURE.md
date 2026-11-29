# Architecture

FieldMind is a laptop server and a phone web app on a local Wi-Fi network with no internet. The
laptop runs every model, the report store and an application programming interface (API) served
over HTTPS, the encrypted web protocol. The phone runs a progressive web app (a web page installed on the home
screen) that can also run both classifiers itself, so it keeps labelling entries when the laptop is
out of reach. How each part is built and why: [Technical design](TECHNICAL_DESIGN.md).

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

## Components and responsibilities

| Component | Responsibility | Where |
| --- | --- | --- |
| HTTPS API | Pairing check, request limits and security headers before any work; routes for classify, entries, ask, incidents, hidden problems, stats, speech and the phone's model files | Laptop, server/ |
| Activity and problem classifiers | One activity label (16 labels) and the probability that the entry is a problem, under a grammar that allows only the labels | Laptop (llama-server on 127.0.0.1) and phone (wllama) |
| Problem decision | Problem when the probability is at least the threshold or the entry names a safety term; returns the reasons | Laptop and phone, from the same files in config/ |
| Answer model | Writes a short answer to a question only from numbered past entries, citing them | Laptop only |
| Retrieval and incidents | Finds similar past entries, the sources for a question, and the most similar past crew-flagged incidents with what the report logged next | Laptop only |
| Report store | Every report entry and every field entry logged on the laptop or the phone; problem hours for the dashboard | Laptop only, in the API process |
| Speech | Speech to text for entries and questions; text to speech for answers and incident summaries | Laptop only |
| Phone app | Tabs, recording, on-device classifiers, the outbox and the offline service worker (the part of the app that keeps its files on the phone) | Phone |
| Build pipeline | Data preparation, distil labs training, model conversion, evaluation and the requirements check | Build laptop, before use |

## Data flow

**Log an entry.** The phone sends the entry, up to two earlier entries and an optional wellbore.
The laptop asks the activity and problem servers and looks up three similar past entries at the same
time, applies the problem decision, and returns the label, the decision with its reasons, and the
similar entries. With a wellbore, the entry is stored and added to the index. With "Run models on this
phone" switched on, the phone labels the entry itself with the same files, prompts, threshold and safety
terms, and puts an entry logged with a wellbore in its outbox.

**What fixed it last time.** For a problem entry the laptop returns up to three past crew-flagged
incidents from the training-well reports, each with the entries its report logged next, offered as
the nearest reports for reference: the app claims no match.

**Ask Travis.** The laptop reads what the question names (wellbore, section, depth, dates, kinds of
trouble), ranks past entries and sends the top five, each problem entry with the two entries that
followed it, to the answer model. The model must cite them or say the entries do not cover the
question; citations to sources it was not sent are dropped.

**Hidden problems.** The laptop lists past entries the crew logged as OK that the problem decision
flags, from a file built ahead of time with the make flags command, grouped by wellbore and day.

**Sync.** The outbox sends each waiting entry to the laptop, oldest first, with an identifier made on
the phone. The laptop labels it again with its own models and stores it once; a resent identifier is
answered from the store.

```mermaid
sequenceDiagram
    participant P as Phone
    participant A as Laptop API
    participant M as Classifiers
    participant S as Store and index
    P->>A: entry, earlier entries, wellbore
    par
        A->>M: activity label
    and
        A->>M: problem probability
    and
        A->>S: three similar past entries
    end
    A->>A: problem decision: threshold or safety term
    A->>S: store the entry when a wellbore is set
    A-->>P: label, decision, reasons, similar entries
```

## What runs where, and the offline boundary

| Component | Where | Network at run time |
| --- | --- | --- |
| Activity and problem classifiers (distil labs trained Qwen3-0.6B, 8-bit, 610 MiB (mebibytes) each) | Laptop and phone | None |
| Problem decision (threshold and safety terms) | Laptop and phone, same rules | None |
| Entries logged while the laptop is away | Phone outbox, sent when the laptop is back | Local Wi-Fi to the laptop, when reachable |
| Answer model (Qwen3-4B-Instruct-2507, 4-bit) | Laptop | None |
| Speech to text (faster-whisper small.en) | Laptop | None |
| Text to speech (Gradium Phonon 31m-en) | Laptop | None; Gradium's cloud voice only when switched on with a key |
| Report store and dashboard (ClickHouse chDB) | Laptop, in the API process | None |
| Phone app | Phone, in Safari | Local Wi-Fi to the laptop only |
| distil labs training, Tavily glossary search, Aikido scans, model downloads | Build time | Build time only |

The offline boundary is the local Wi-Fi. Only the laptop's HTTPS API listens on it, and only when
the laptop's address is configured; the three model servers listen on the laptop itself
(127.0.0.1, ports 8081, 8082 and 8083) with a key only the API knows. At run time nothing calls the
internet: the server starts Hugging Face in offline mode, and the app's pages may connect only to
their own origin. With the laptop out of reach, the phone still labels every entry and keeps the
ones logged with a wellbore; Ask Travis, What fixed it last time, Hidden problems and voice wait for the
laptop. The make e2e command runs every feature with outbound network denied, as recorded in
[Security and privacy](SECURITY_AND_PRIVACY.md).

## Build time

Everything that needs the internet happens before use. TF-IDF is a word-weight similarity (term
frequency times inverse document frequency); GGUF is llama.cpp's model file format.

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
