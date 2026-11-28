# FieldMind

**Drilling know-how that works without the cloud.**

Every rig writes a daily drilling report, hour by hour, in free text, by the crew. Those reports hold
a company's hardest-won safety knowledge (every stuck pipe, every lost circulation, every kick, and
what fixed it). But they are hard to search, and the data is too confidential to send to a cloud AI.

FieldMind runs small models trained with [distil labs](https://www.distillabs.ai) on a laptop and a
phone with no internet. A crew member speaks or types a log entry and sees what kind of operation it
is and whether something went wrong. An engineer asks "when did we lose circulation before, and what
fixed it?" and hears a short answer that cites the exact past reports.

## How it works

```mermaid
flowchart LR
    P["Phone (PWA)<br/>airplane mode + Wi-Fi"] -- "HTTPS, local network only" --> API
    subgraph L["Laptop, no internet"]
        API["FastAPI"] --> STT["faster-whisper<br/>speech to text"]
        API --> C["2 distil-trained classifiers<br/>activity + problem (+ safety terms)"]
        API --> G["Qwen3-4B-Instruct<br/>cited answers"]
        API --> TTS["Gradium Phonon<br/>text to speech"]
        API <--> DB[("ClickHouse chDB<br/>reports + labels")]
    end
```

- **Trained on the crews' own labels.** distil labs fine-tunes Qwen3-0.6B students on 19,490 real
  report entries, each read with the two entries before it (the activity model also gets 500
  teacher-written rows). We convert them to GGUF and serve them with llama.cpp.
- **Small and fast.** Each classifier has 0.6 billion parameters and is 610 MiB at Q8_0. On the
  laptop it labels an entry in 24 ms (problem) and 39 ms (activity), median, one request at a time.
  With "On this phone" switched on, the problem check runs inside the phone app itself (llama.cpp
  compiled to WebAssembly), so it keeps working when the laptop is out of reach.
- **A problem alert that does not depend on how crews log.** The alert fires when the problem
  model's probability is at least 0.25, or when the entry names a safety term such as a kick, stuck
  pipe, losses or overpull. The badge shows which reason fired.
- **Answers only from the reports.** Retrieval picks matching past entries, and the answer model
  must cite them or say the reports do not cover the question.

## Results

All scores are against the crews' own labels, on whole wells no model saw in training (F-11 with
its sidetracks, and F-10). Brackets are 95% bootstrap intervals. Every number is re-checked in
[docs/verification.md](docs/verification.md).

1. **Training doubles activity accuracy.** The base Qwen3-0.6B scores 0.32 on the laptop. After
   training it scores **0.655** (macro-F1 0.627) on the same 400 entries.
2. **The 0.6B student beats every large model on activity.** 0.655 [0.608, 0.700] against 0.520
   [0.470, 0.573] for GPT-6.1 Terra, the best large model: +13.5 points [+8.3, +18.8], exact
   McNemar p = 1.1e-6. It also beats its teacher GLM-5.3 (0.505), a model more than a thousand times
   larger.
3. **The problem alert catches 7 in 10 crew-flagged incidents.** On all 3,038 test-well entries (131
   crew problem events over 244 report-days), the shipped detector catches **93 events (71%
   [63%, 79%])**, 78 of them on their first entry. It raises **0.49 false-alarm events per
   report-day** [0.39, 0.59], about one every two days. That is a trade: the model alone catches 83
   events (63%) at 0.19 false alarms per report-day. The alert buys 10 more events with more false
   alarms. Many of the extra alerts describe real overpull, pack-offs or losses that the crews
   logged as ok.
4. **Per entry, problem F1 ties the large models.** Crews flag a whole stretch of time, not one
   sentence, so no method does well per entry (table below).
5. **Ask.** On 25 questions about past events, 17 answers are correct, 5 partly correct and 3
   wrong, with 67% of cited sources relevant. All 5 questions the reports cannot answer are
   declined.

Same 400 sampled test entries for every row:

| Method | Activity accuracy / macro-F1 | Problem F1 (precision) |
| --- | --- | --- |
| Keyword rules | n/a | 0.29 (0.29) |
| TF-IDF + logistic regression | 0.56 / 0.53 | 0.40 (0.53) |
| GLM-5.3 (the distil teacher), zero-shot, mean of 2 runs | 0.505 / 0.43 | 0.39 (0.31) |
| GPT-6.1 Terra, zero-shot | 0.52 / 0.50 | 0.41 (0.33) |
| Kimi K3.1 Pro, zero-shot | 0.495 / 0.45 | 0.45 (0.37) |
| **FieldMind, Qwen3-0.6B on the laptop** | **0.655 / 0.627** | model alone 0.39 (0.59); shipped detector 0.37 (0.43) |
| Same student before training (platform-reported) | 0.31 / n/a | n/a (accuracy 0.24 only) |

- The large models ran zero-shot with the same prompt; GLM-5.3 and Kimi at low reasoning effort,
  GPT-6.1 Terra at its default. Any answer that is not a label counts as wrong.
- The before-training row has no stored predictions. Our local re-check of the base Qwen3-0.6B
  gives activity accuracy 0.32 and problem accuracy 0.165: it calls almost every entry a problem.
- The laptop Q8_0 files agree with distil's own predictions on 90.0% (activity) and 98.75%
  (problem) of rows. distil samples its answers (temperature 0.7, top_p 0.8); the laptop takes the
  most likely label. distil scores the activity model 0.64 / 0.66; the difference is not
  significant.

Method, data mix and the problem detector: [docs/evaluation.md](docs/evaluation.md). Every training
step: [docs/training-log.md](docs/training-log.md). Demo script: [docs/demo.md](docs/demo.md).

## What runs offline

| Component | Where it runs | Network at run time |
| --- | --- | --- |
| Activity classifier (distil-trained Qwen3-0.6B) | Laptop, llama-server on 127.0.0.1 | None |
| Problem classifier and safety terms | Laptop; also in the phone browser (wllama) with "On this phone" | None |
| Answer model (Qwen3-4B-Instruct-2507, Q4_K_M) | Laptop, llama-server on 127.0.0.1 | None |
| Speech to text (faster-whisper small.en) | Laptop | None |
| Text to speech (Gradium Phonon 31m-en) | Laptop | None (Gradium cloud voice only if `FM_VOICE_BACKEND=gradium` and a key are set) |
| Report store and dashboard (ClickHouse chDB) | Laptop, in-process | None |
| Phone app (PWA) | Phone, Safari or home-screen app | Local network to the laptop only |
| distil labs training, Tavily glossary, Aikido scans | Build time | Build time only |

During a full run of the app, socket sampling saw no connection outside 127.0.0.1 and the Python
audit hook saw no DNS lookup. The laptop's Wi-Fi stayed on during that check, so it shows that
nothing was attempted.

**Tested on** an Apple M5 Pro laptop with 24 GB RAM (the whole stack peaks at about 6.5 GB) and an
iPhone 17 in Safari, in airplane mode with Wi-Fi to the laptop. On the phone the problem check took
489 ms after the model loaded in about 1 s; that was measured before the phone path changed to one
request per label, and it has not been re-timed since.

## Run it yourself

Requires macOS (tested) or Linux, Python 3.11 and [Homebrew](https://brew.sh). Only the downloads
need internet; `make serve` runs offline.

```bash
python3.11 -m venv .venv
make install install-build
make lint typecheck test
make raw-data data baselines db

brew install llama.cpp mkcert

# Answer model, 2.50 GB
.venv/bin/hf download unsloth/Qwen3-4B-Instruct-2507-GGUF Qwen3-4B-Instruct-2507-Q4_K_M.gguf --local-dir models/

# Speech models, into the project cache that make serve reads
export HF_HOME=$PWD/.cache/huggingface
.venv/bin/hf download Systran/faster-whisper-small.en
.venv/bin/hf download gradium/phonon-31m-en --revision 92741c5b07d085ff840e26fea8ce43110b87852f
.venv/bin/hf download gradium/phonon-voices --local-dir models/hf/phonon-voices

# HTTPS certificate for the laptop's address on the router (the phone needs HTTPS for the mic)
mkcert -install
mkdir -p certs
mkcert -cert-file certs/cert.pem -key-file certs/key.pem <laptop IP> localhost 127.0.0.1
```

On the iPhone, install `rootCA.pem` from the folder `mkcert -CAROOT` prints (never
`rootCA-key.pem`): AirDrop it, install the profile, then turn on full trust in Settings, General,
About, Certificate Trust Settings.

**The trained classifiers are not public.** The two GGUF files are built from models in the team's
distil labs account. With access to that account (the distil CLI installed and logged in, plus the
llama.cpp convert script in `tools/llama.cpp-src` and its Python environment in
`tools/.venv-convert`):

```bash
make gguf TASK=activity SLM=0fa3da26-cde7-4a80-8df4-ba90bb5d6b80
make gguf TASK=problem SLM=2142df14-dfe8-44c9-baca-3550ce79518b
```

Without them, `make serve` stops and names each missing file.

Then put a fixed pairing token and the laptop's router address in `.env`, so a restart does not
unpair the phone and the server listens on that address. Without `FM_HOST_IP` (or
`make serve HOST=<address>`) it listens on 127.0.0.1 only and no phone can reach it. Make the
token with
`python3 -c "import secrets; print(secrets.token_urlsafe(32))"`.

```bash
FM_TOKEN=<the token you made>
FM_HOST_IP=<laptop IP, the same one as in the certificate>
```

```bash
make serve
```

`make serve` starts the three model servers, waits until they are ready and serves the app over
HTTPS. In a terminal it prints a pairing address and a QR code (never to a log file): scan it
with the phone on the same network.
Ctrl+C stops everything.

## Data

The 1,759 Volve daily reports hold 23,447 activity entries, each with an activity code and a problem
flag written by the crew. After dropping 8 near-empty entries and 911 repeated comments, 22,528
remain: 19,490 for training and 3,038 for testing (12% are problems). The test set is whole wells
the models never see (F-11 with its sidetracks, and F-10). Sidetracks stay with their parent well.
Training entries that exactly repeat a test comment are removed; about 1% of test entries still have
a near-identical generic line (such as "Performed choke drill.") in a training well.

## Known limits

- The alert raises about one false alarm every two report-days against the crews' labels.
- Ask answers are not always complete: 5 of 25 were partly correct and 3 wrong, and the answer
  model can overstate how a problem was fixed.
- Text to speech still runs wellbore names together ("NO 15/9-19 B").
- An instruction written into an entry can flip a label (2 of 10 tries); labels always stay in the
  label set.

## Repository layout

```text
pipeline/   data preparation, baselines, distil export, GGUF build, evaluation
distil/     distil labs job descriptions and configs
server/     FastAPI app, safety terms and glossary
web/        phone app (static files)
tests/      test suite
docs/       idea, architecture, training log, evaluation, demo
```

## Licences

The code is [MIT licensed](LICENSE). Volve data © Equinor and the Volve licence partners, under the
Equinor Open Data Licence. The data is not included in this repository; scripts download it from
[bengsoon/volve_daily_drilling_report](https://huggingface.co/datasets/bengsoon/volve_daily_drilling_report).
Every model and its licence is listed in [NOTICE](NOTICE).

## Authors

- Rishabh Tiwari, rishtiwari98@gmail.com
- Vinayak Joshi, vinayakjoshi2001@gmail.com
