# FieldMind

**Drilling know-how that works without the cloud.**

Every rig writes a daily drilling report, hour by hour, in free text, by the crew. Those reports hold
a company's hardest-won safety knowledge (every stuck pipe, every lost circulation, every kick, and
what fixed it). But they are hard to search, problems hide in entries marked "OK", and the data is
too confidential to send to a cloud AI.

FieldMind runs small models trained with [distil labs](https://www.distillabs.ai) on a laptop and a
phone with no internet. A crew member speaks or types a log entry and instantly sees what kind of
operation it is and whether something went wrong. An engineer asks "when did we lose circulation
before, and what fixed it?" and hears a short answer that cites the exact past reports.

## How it works

```mermaid
flowchart LR
    P["Phone (PWA)<br/>airplane mode + Wi-Fi"] -- "HTTPS, local network only" --> API
    subgraph L["Laptop, no internet"]
        API["FastAPI"] --> STT["faster-whisper<br/>speech to text"]
        API --> C["2 distil-trained classifiers<br/>activity + problem"]
        API --> G["Qwen3-4B-Instruct<br/>cited answers"]
        API --> TTS["Gradium Phonon<br/>text to speech"]
        API <--> DB[("ClickHouse chDB<br/>reports + labels")]
    end
```

- **Trained on the crews' own labels.** distil labs fine-tunes Qwen3 students on 19,490 real report
  entries, each read together with the two entries before it. We convert them to GGUF and serve them
  with llama.cpp.
- **Small enough for a phone.** Each classifier is 610 MB at Q8_0 and labels an entry in about
  0.1 s on the laptop. With "On this phone" switched on, the problem check runs inside the phone app
  itself (llama.cpp compiled to WebAssembly), so it keeps working when the laptop is out of reach.
- **Answers only from the reports.** Retrieval picks the most similar past entries, and the answer
  model must cite them or say the reports do not cover the question.
- **Nothing leaves the rig.** The phone talks only to the laptop over a local network.

## Results

Scored on the same 400 entries from wells no model saw in training, against the crews' own labels.
Activity is accuracy and macro-F1 over 16 labels; problem is F1 of the problem class.

| Method | Activity | Problem F1 |
| --- | --- | --- |
| Keyword rules | n/a | 0.29 |
| TF-IDF + logistic regression | 0.56 / 0.53 | 0.40 |
| GLM-5.3 (the distil teacher), zero-shot | 0.505 / 0.43 | 0.40 |
| GPT-6.1 Terra, zero-shot | 0.52 / 0.50 | 0.41 |
| Kimi K3.1 Pro, zero-shot | 0.495 / 0.45 | 0.45 |
| **FieldMind, two Qwen3-0.6B students** | **0.64 / 0.66** | 0.39 (precision **0.62**) |
| Same student before training | 0.31 / n/a | accuracy 0.24 |

The 0.6B student beats every large model on activity. On problems every method lands near 0.39 to
0.45, because a crew flags a whole stretch of time, not one sentence; the student has the highest
precision (0.62, against 0.32 for the teacher). The full comparison, costs and the data-mix sweep
are in [docs/training-log.md](docs/training-log.md) and [docs/evaluation.md](docs/evaluation.md).
On the laptop the shipped Q8_0 files agree with distil's own predictions on 90% (activity) and
98.75% (problem) of the rows; distil samples its answers, the laptop takes the most likely label.

## Status

| Part | State |
| --- | --- |
| Data pipeline, held-out wells, baselines, CI | Done |
| distil-trained classifiers, GGUF build, laptop evaluation | Done ([M3](../../milestone/3)) |
| Offline app: speech in, classify, ask, speech out, dashboard | Working on the laptop, phone test next ([M4](../../milestone/4)) |
| Classifier on the phone | Works in the browser, offline included; iPhone test next ([#36](../../issues/36)) |
| Benchmark write-up and demo | Planned ([M5](../../milestone/5)) |

## Quick start

Requires macOS or Linux and Python 3.11.

```bash
python3.11 -m venv .venv
make install
make lint typecheck test
```

`make install-build` adds the data and training tools. Then build the datasets, the baselines and
the chDB store (only the download needs internet), and start everything with one command:

```bash
make raw-data data baselines db
make serve
```

`make serve` starts the three model servers, waits until they are ready and serves the app over
HTTPS with [mkcert](https://github.com/FiloSottile/mkcert) certificates in `certs/`. It prints a QR
code: scan it with a phone on the same network to pair. Ctrl+C stops everything.
`make gguf TASK=activity SLM=<id>` turns a trained distil model into a quantised GGUF file.

**Tested on** an Apple M5 Pro laptop with 24 GB RAM, and an iPhone 17 in Safari: the problem
model downloads once (610 MB), then loads from the phone in about 1 s and classifies an entry in
under 1 s, in airplane mode.

## Data

The 1,759 Volve daily reports hold 23,447 activity entries, each with an activity code and a problem
flag written by the crew (12% of entries are problems). The test set is whole wells the models never
see (the F-11 well with its sidetracks, and F-10), 3,038 entries. Sidetracks stay with their parent
well, and training entries that repeat a test comment are removed, so phrasing cannot leak across.

## Built with

| Partner or tool | Role in FieldMind | Network at run time |
| --- | --- | --- |
| **distil labs** | Trains the activity and problem classifiers | None (models run locally) |
| **Gradium** (Phonon) | Reads answers aloud | None (optional cloud voice when online) |
| **ClickHouse** (chDB) | Stores every entry and label, dashboard analytics | None (in-process) |
| **Aikido** | Security scanning of this repository | Build time only |
| **Tavily** | Builds the drilling glossary | Build time only |
| llama.cpp | Serves the models (GGUF) | None |
| wllama | Runs the problem classifier inside the phone browser (WebAssembly) | None |
| faster-whisper | Speech to text | None |
| FastAPI | API and static files | Local network only |

## Repository layout

```text
pipeline/   data preparation, baselines, distil export, GGUF build, evaluation
distil/     distil labs job descriptions and configs
server/     FastAPI app and glossary
web/        phone app (static files)
tests/      test suite
docs/       idea, architecture, training log, evaluation
```

## Licences

The code is [MIT licensed](LICENSE). Volve data © Equinor and the Volve licence partners, under the
Equinor Open Data Licence. The data is not included in this repository; scripts download it from
[bengsoon/volve_daily_drilling_report](https://huggingface.co/datasets/bengsoon/volve_daily_drilling_report).
Every model and its licence is listed in [NOTICE](NOTICE).

## Authors

- Rishabh Tiwari, rishtiwari98@gmail.com
- Vinayak Joshi, vinayakjoshi2001@gmail.com
