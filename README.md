# FieldMind

**Drilling know-how that works without the cloud.**

Every rig writes a daily drilling report: hour by hour, in free text, by the crew. Those reports hold
a company's hardest-won safety knowledge (every stuck pipe, every lost circulation, every kick, and
what fixed it), but they are hard to search, problems hide in entries marked "OK", and the data is too
confidential to send to a cloud AI.

FieldMind is a small model trained with [distil labs](https://www.distillabs.ai) that runs on a laptop
with no internet. A crew member speaks or types a log entry and instantly sees what kind of operation
it is and whether something went wrong. An engineer asks "when did we lose circulation before, and what
fixed it?" and hears a short answer that cites the exact past reports.

## How it works

```mermaid
flowchart LR
    P["Phone (PWA)<br/>airplane mode + Wi-Fi"] -- "HTTPS, local network only" --> API
    subgraph L["Laptop, no internet"]
        API["FastAPI"] --> STT["faster-whisper<br/>speech to text"]
        API --> C["2 distil-trained classifiers<br/>activity + problem"]
        API --> G["Gemma 3 4B<br/>cited answers"]
        API --> TTS["Gradium Phonon<br/>text to speech"]
        API <--> DB[("ClickHouse chDB<br/>reports + labels")]
    end
```

- **Train once, run offline.** distil labs turns a few real examples per label into a fine-tuned
  Qwen3 student. We convert it to GGUF and serve it with llama.cpp on the laptop CPU.
- **Answers only from the reports.** Retrieval picks the most similar past entries; the answer model
  must cite them and says so when the reports do not cover a question.
- **Nothing leaves the rig.** The phone talks only to the laptop over a local network; every model and
  the database run on the laptop.

## Status

| Part | State |
| --- | --- |
| HTTPS web app skeleton with a phone mic test | Done |
| Hash-pinned dependencies, lint, type check, tests and CI | Done |
| Data pipeline, held-out wells, distil training files and baselines | Done |
| distil-trained activity and problem classifiers | Planned ([M3](../../milestone/3)) |
| Offline app: speech in, classify, ask, speech out, dashboard | Planned ([M4](../../milestone/4)) |
| Benchmark against keyword rules, TF-IDF, the base model and the teacher | Planned ([M5](../../milestone/5)) |

The full plan is in the [issues](../../issues) and [milestones](../../milestones).

## Quick start

Requires macOS or Linux and Python 3.11.

```bash
python3.11 -m venv .venv
make install                  # runtime and dev tools, hash-checked
make lint typecheck test      # the same checks CI runs
```

`make install-build` adds the training and data tools (torch, transformers, datasets). Dependencies
are listed in the `requirements*.in` files and locked with `make lock`.

Build the datasets (needs `make install-build`; only the download needs internet):

```bash
make raw-data     # download the Volve reports into data/raw/
make data         # entries, labels, held-out wells, distil files
make baselines    # keyword, majority and TF-IDF scores
```

Run the app over HTTPS (certificates from [mkcert](https://github.com/FiloSottile/mkcert) in `certs/`):

```bash
make run
```

Then open `https://localhost:8443`.

## Data and baselines

The 1,759 Volve daily reports hold 23,447 activity entries. Each gets two labels written by the
crew: an **activity code** (15 most common in training, plus `other`) and a **problem flag** (the
step failed, or its detail is anything but "success"; 12% of entries).

The test set is **whole wells the models never see**: the newest drilling (the F-11 well with its
sidetracks, and F-10), 3,038 entries. Sidetracks stay with their parent well, and a training entry
that repeats a test comment is removed, so phrasing cannot leak across.

| Baseline on the held-out wells | Activity (macro-F1) | Problem (F1) |
| --- | --- | --- |
| Majority class | 0.03 | 0.00 |
| Keyword rules | n/a | 0.24 |
| TF-IDF + logistic regression | 0.47 | 0.38 |

## Built with

| Partner / tool | Role in FieldMind | Network at run time |
| --- | --- | --- |
| **distil labs** | Trains the activity and problem classifiers | None (model runs locally) |
| **Gradium** (Phonon 31m) | Reads answers aloud on the laptop | None |
| **ClickHouse** (chDB) | Stores every entry and label; dashboard analytics | None (in-process) |
| **Aikido** | Security scanning of this repository | Build time only |
| **Tavily** | Builds the drilling glossary used in labels and answers | Build time only |
| llama.cpp | Serves the models (GGUF) | None |
| faster-whisper | Speech to text | None |
| FastAPI | API and static files | Local network only |

## Data and licences

The code is [MIT licensed](LICENSE). Volve data © Equinor and the Volve licence partners, under the
Equinor Open Data Licence. The data is not included in this repository and is not for sale; scripts
download it from
[bengsoon/volve_daily_drilling_report](https://huggingface.co/datasets/bengsoon/volve_daily_drilling_report).
Every model and its licence is listed in [NOTICE](NOTICE).

## Repository layout

```text
server/   FastAPI app
web/      phone app (static files)
tests/    test suite
docs/     idea, architecture and results
```
