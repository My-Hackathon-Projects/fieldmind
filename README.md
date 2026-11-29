# FieldMind

**Drilling know-how that works without the cloud.**

Every rig writes a daily drilling report, hour by hour, in free text. Those reports hold a
company's hardest-won safety knowledge (every stuck pipe, lost circulation and kick, and what fixed
it), but they are hard to search and too confidential to send to a cloud AI. FieldMind is for the
crews and drilling engineers on the rig: a crew member speaks or types a log entry on a phone and
sees what kind of operation it is and whether something went wrong; an engineer asks "when did we
lose circulation before, and what fixed it?" and hears a short answer that cites the past reports.
Two small classifiers trained with [distil labs](https://www.distillabs.ai) run on a laptop and on
the phone itself, with no internet.

## Results

Training lifts the same Qwen3-0.6B from 0.325 to **0.655 activity accuracy** (+0.330, 95%
interval +0.265 to +0.390, exact McNemar p = 8.1e-22) and from -0.028 to **0.351 problem MCC**
(Matthews correlation coefficient: 0 for any constant or random guess, 1 for perfect). All scores
are on the same 400 entries from whole wells no model saw in training (F-10, and F-11 with its
sidetracks), against the crews' own labels, with 95% bootstrap intervals in brackets.

| | Activity accuracy (16 labels) | Problem MCC |
| --- | --- | --- |
| **Lift over the base model** | **+0.330 [+0.265, +0.390]** | **+0.379 [+0.188, +0.569]** |
| Base Qwen3-0.6B, before training | 0.325 [0.280, 0.375] | -0.028 [-0.144, 0.072] |
| Teacher GLM-5.3, zero-shot (mean of 2 runs) | 0.505 [0.455, 0.555] | 0.271 (runs 0.290 and 0.252) |
| Best frontier model, GPT-6.1 Terra, zero-shot | 0.520 [0.470, 0.573] | 0.293 [0.184, 0.405] |
| **FieldMind, Qwen3-0.6B on the laptop** | **0.655 [0.608, 0.700]** | **0.351 [0.186, 0.488]** |

**These 400-row figures are optimistic.** distil labs scored every teacher prompt round, the
500-row synthetic top-up and the student sizes on the same 400 test-well rows, and the team kept
what scored best. On the other 2,638 test-well entries, which informed no choice, the lift still
holds, and the student still beats TF-IDF (a word-weight classifier trained on the crews' labels)
on activity and ties it on problem MCC:

| 2,638 test-well entries that informed no choice | Activity accuracy | Problem MCC |
| --- | --- | --- |
| **Lift over the base model** | **+0.275 [+0.250, +0.300]**, McNemar p = 6e-96 | **+0.381 [+0.319, +0.450]** |
| Base Qwen3-0.6B, before training | 0.331 [0.313, 0.349] | 0.014 [-0.024, 0.046] |
| TF-IDF and logistic regression | 0.562 [0.543, 0.580] | 0.347 [0.293, 0.401] |
| **FieldMind, Qwen3-0.6B on the laptop** | **0.605 [0.588, 0.623]** | **0.395 [0.339, 0.450]** |
| FieldMind minus TF-IDF | +0.044 [+0.024, +0.064] | +0.048 [-0.016, +0.115] |

The teacher and the frontier models were scored only on the 400 rows, so the comparison with them
exists only there:

- The 0.6B student beats every large model on activity: +0.135 [+0.083, +0.188] over GPT-6.1
  Terra (exact McNemar p = 1.1e-6), and 15 points over its teacher.
- On problems per entry it ties the best large model (Kimi K3.1 Pro, MCC 0.350) with higher
  precision.
- **Problem events.** Crews flag a whole stretch of time, so the alert is scored per event too. On
  all 3,038 test-well entries (131 crew problem events over 244 report-days), the shipped detector
  (model probability at least 0.25, or a safety term such as a kick, stuck pipe or overpull)
  catches **93 of 131 events** (71% [63%, 79%]) at **0.488 false-alarm events per report-day**
  [0.389, 0.586], about one every two days. On the 400 scored entries it has F1 (the balance of
  precision and recall) 0.364 and precision 0.419, after the safety-term change of 29 November
  2026.
- The laptop files agree with distil labs' own predictions on 90.0% (activity) and 98.75%
  (problem) of the 400 entries. On the laptop each classifier labels an entry in a median 43 ms
  (activity) and 29 ms (problem).

Every number comes from `make evaluate`, which recomputes it from the raw predictions and writes
[results/metrics.json](results/metrics.json). Chart:
[docs/figures/contestants.png](docs/figures/contestants.png).

## What the crews' labels taught us

In the training wells the crews labelled as ok 71% of the entries with an overpull of 20 tonnes or
more (54 of 76) and 81% of the entries with a kick or another well control term such as an influx,
a pit gain or a shut-in (88 of 108), counted with the same word rules as the safety terms. We
tried to teach the model otherwise with 500 or 1,000 teacher-written rows aimed at kicks, stuck
pipe, losses and overpull, trained each recipe twice, and compared them on four training wells
the candidates never trained on (5,128 entries, 334 report-days):

| Training data (two runs each) | Mean MCC | Mean false alarms per report-day |
| --- | --- | --- |
| Crew rows only | 0.441 | 0.192 |
| Crew rows plus 500 aimed rows | 0.422 | 0.225 |
| Crew rows plus 1,000 aimed rows | 0.447 | 0.207 |

The largest gap between two runs of the same recipe is 0.012 MCC, so no top-up beats crew rows
alone beyond the noise. So the model learns the crews' convention, and the safety layer flags
what that convention leaves out; the aimed top-up was not shipped because it did not beat real
rows alone beyond the noise. Details: [docs/model.md](docs/model.md), section 12.

## Documentation

- [docs/model.md](docs/model.md): data, split, teacher rounds, every training iteration, synthetic
  data, evaluation, the problem detector, quantisation, leakage checks and costs.
- [docs/requirements.md](docs/requirements.md): every track and hackathon requirement with its
  evidence and status, written by `make check-requirements`.
- [docs/architecture.md](docs/architecture.md): components, request flows, data store and build
  pipeline.
- [docs/security.md](docs/security.md): threat model, each control with the test that proves it,
  the Aikido result and residual risks.
- [docs/demo.md](docs/demo.md): the 2-minute demo runbook.
- [docs/changes-required.md](docs/changes-required.md): changes that need a retrain or a decision.

## What runs offline

| Component | Where | Network at run time |
| --- | --- | --- |
| Activity and problem classifiers (distil-trained Qwen3-0.6B, 8-bit Q8_0, 610 MiB each) | Laptop (llama-server on 127.0.0.1) and the phone (in the browser, with "On this phone") | None |
| Problem alert (threshold and safety terms) | Laptop and phone, same rules | None |
| Entries logged with a wellbore while the laptop is away | Phone, queued and sent when the laptop is back | Local Wi-Fi to the laptop, when it is reachable |
| Answer model (Qwen3-4B-Instruct-2507, 4-bit Q4_K_M) | Laptop (llama-server on 127.0.0.1) | None |
| Speech to text (faster-whisper small.en) | Laptop | None |
| Text to speech (Gradium Phonon 31m-en) | Laptop | None (Gradium's cloud voice only with `FM_VOICE_BACKEND=gradium` and a key) |
| Report store and dashboard (ClickHouse chDB) | Laptop, in the API process | None |
| Phone app (progressive web app in Safari) | Phone | Local Wi-Fi to the laptop only |
| distil labs training, Tavily glossary, Aikido scans, model downloads | Build time | Build time only |

With the laptop out of reach, the phone still labels every entry with both classifiers, and keeps
the entries logged with a wellbore until the laptop can store them; Ask and voice wait for the
laptop. `make e2e` runs every feature under macOS `sandbox-exec`
with outbound network denied except loopback ([docs/requirements.md](docs/requirements.md),
OFFLINE-1).

## Hardware

Tested on an Apple M5 Pro laptop with 24 GB RAM and an iPhone 17 in Safari, in airplane mode with
Wi-Fi to the laptop. The whole laptop stack peaked at about 6.5 GB of memory in the verification
run of 28 November 2026.

## Run it yourself

Needs macOS (tested) or Linux, Python 3.12 and [Homebrew](https://brew.sh). Only the downloads need
internet; `make serve` runs offline.

1. Clone, make the virtual environment, install, and run the checks:

   ```bash
   git clone https://github.com/My-Hackathon-Projects/fieldmind.git && cd fieldmind
   python3.12 -m venv .venv
   make install install-build
   make lint typecheck test
   ```

2. Download and prepare the data, the baselines and the report store:

   ```bash
   make raw-data data baselines db
   ```

3. Install llama.cpp and mkcert, and download the answer and speech models:

   ```bash
   brew install llama.cpp mkcert

   # Answer model, 2,497,281,120 bytes (2.50 GB) on the test laptop
   .venv/bin/hf download unsloth/Qwen3-4B-Instruct-2507-GGUF Qwen3-4B-Instruct-2507-Q4_K_M.gguf --local-dir models/

   # Speech models, into the project cache that make serve reads
   export HF_HOME=$PWD/.cache/huggingface
   .venv/bin/hf download Systran/faster-whisper-small.en
   .venv/bin/hf download gradium/phonon-31m-en --revision 92741c5b07d085ff840e26fea8ce43110b87852f
   .venv/bin/hf download gradium/phonon-voices --local-dir models/hf/phonon-voices
   ```

4. Build the trained classifiers. They are not public: the two GGUF files (llama.cpp's model
   format) are built from models in the team's distil labs account, with the distil command-line
   tool (CLI) installed and logged in, the llama.cpp convert script in `tools/llama.cpp-src` and
   its Python environment in `tools/.venv-convert`.
   Without them, `make serve` stops and names each missing file.

   ```bash
   make gguf TASK=activity SLM=0fa3da26-cde7-4a80-8df4-ba90bb5d6b80
   make gguf TASK=problem SLM=2142df14-dfe8-44c9-baca-3550ce79518b
   ```

5. Make an HTTPS certificate for the laptop's address on the router (the phone needs HTTPS for the
   microphone):

   ```bash
   mkcert -install
   mkdir -p certs
   mkcert -cert-file certs/cert.pem -key-file certs/key.pem <laptop IP> localhost 127.0.0.1
   ```

   On the iPhone, install `rootCA.pem` from the folder `mkcert -CAROOT` prints (never
   `rootCA-key.pem`): AirDrop it, install the profile, then turn on full trust in Settings,
   General, About, Certificate Trust Settings.

6. Put a fixed pairing token of at least 32 characters and the laptop's router address in `.env`,
   so a restart does not unpair the phone and the server listens on that address. Without
   `FM_HOST_IP` (or `make serve HOST=<address>`) it listens on 127.0.0.1 only and no phone can
   reach it. Make the token with
   `python3 -c "import secrets; print(secrets.token_urlsafe(32))"`.

   ```bash
   FM_TOKEN=<the token you made>
   FM_HOST_IP=<laptop IP, the same one as in the certificate>
   ```

7. Start everything:

   ```bash
   make serve
   ```

   It starts the three model servers, waits until they are ready and serves the app over HTTPS.
   Ctrl+C stops everything.

8. Pair the phone: `make serve` prints a pairing address and a QR code in the terminal (never to a
   log file). Scan it with the phone on the same network. To use the phone without the laptop,
   switch on **On this phone** on the Log tab once while the laptop is reachable.

9. Verify:

   ```bash
   make evaluate            # recompute every reported number into results/metrics.json
   make check-requirements  # PASS, FAIL or MANUAL per requirement, writes docs/requirements.md
   make e2e                 # every feature with outbound network denied (macOS, models needed)
   make lint-web            # ESLint over the phone app (needs Node: brew install node)
   make coverage            # test coverage of server/ and pipeline/
   ```

   `make evaluate` reads the distil labs predictions and laptop runs in the git-ignored
   `distil/runs` and `logs/` folders, and names any file that is missing.

## Partner technologies

| Partner | What it does in FieldMind | Files | When |
| --- | --- | --- | --- |
| distil labs | Trains both classifiers: teacher GLM-5.3, synthetic data, LoRA (low-rank adaptation) fine-tuning of Qwen3-0.6B | `distil/activity/`, `distil/problem/`, `pipeline/data/distil_export.py`, `pipeline/inference/merge_lora.py`, `distil/provenance.json` | Build time; the trained models run offline at run time |
| Gradium | Phonon 31m-en reads answers aloud on the laptop; optional cloud voice | `server/voice/local.py`, `server/voice/gradium.py` | Run time |
| ClickHouse chDB | In-process store of every report and field entry, and the dashboard | `server/store.py`, `pipeline/data/load_chdb.py` | Run time (loaded by `make db`) |
| Aikido | Scans the code, secrets and dependencies and runs a penetration test from its dashboard | [docs/security.md](docs/security.md), `make scan` | Build time |
| Tavily | Searches public definitions for the drilling glossary | `pipeline/data/glossary.py`, `server/glossary.json` | Build time |

Aikido after the last scan on 29 November 2026: 0 open issues for the repository. All 15
penetration test findings were fixed in code and closed with their commits
([docs/security.md](docs/security.md)).

![Aikido repository page for fieldmind showing 0 issues](docs/figures/aikido-repository.png)

## Tools and libraries

| Name | Used for | When |
| --- | --- | --- |
| FastAPI, uvicorn | HTTPS API and its server | Run time |
| python-multipart | Reading the recording upload | Run time |
| httpx | Calls to the local model servers and the optional Gradium API | Run time |
| chdb | ClickHouse chDB report store | Run time |
| pandas, pyarrow | Reading the Parquet reports and preparing data | Build and run time |
| scikit-learn | TF-IDF (word-weight features) retrieval and the TF-IDF baseline | Build and run time |
| faster-whisper | Speech to text | Run time |
| ptts | Gradium Phonon text to speech | Run time |
| python-dotenv | Reading `.env` | Run time |
| qrcode | The pairing QR code | Run time |
| huggingface_hub (Hugging Face Hub and its `hf` CLI) | Downloading the dataset and models | Build time |
| torch, transformers, peft, Hugging Face `accelerate` | Merging the LoRA adapter into Qwen3-0.6B | Build time |
| Hugging Face `datasets` | Installed with the build tools; no FieldMind module imports it | Build time |
| tavily-python | Tavily search for the glossary | Build time |
| llama.cpp | `llama-server` on the laptop, `convert_hf_to_gguf.py` and `llama-quantize` for the GGUF files, and wllama (llama.cpp in WebAssembly) on the phone | Build and run time |
| distil CLI | Training and downloading the models (`distil slm download`) | Build time |
| mkcert | The local HTTPS certificate | Setup |
| Homebrew | Installing llama.cpp, mkcert and Node | Setup |
| Node and ESLint | `make lint-web` over the phone app | Development |
| ruff, mypy, pytest, pytest-cov, pip-tools, pip-audit, bandit, gitleaks | Lint, type checks, tests and coverage, locked installs, dependency and secret scans | Development and continuous integration (CI) |

## Licence and data

The code is [MIT licensed](LICENSE). Volve data (c) Equinor and the Volve licence partners, under
the Equinor Open Data Licence; the Hugging Face dataset card
([bengsoon/volve_daily_drilling_report](https://huggingface.co/datasets/bengsoon/volve_daily_drilling_report))
lists CC BY 4.0, and the data may not be sold. The dataset is not committed to this repository; the
documentation quotes a few short entries as examples, under the same attribution. Every model and
its licence is listed in [NOTICE](NOTICE).

## Authors

- Rishabh Tiwari, rishtiwari98@gmail.com
- Vinayak Joshi, vinayakjoshi2001@gmail.com
