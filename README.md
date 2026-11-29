# FieldMind

**Drilling know-how that works without the cloud.**

## The problem

Every drilling rig writes a daily report, hour by hour, in free text, and those reports hold a
company's hardest-won safety knowledge: every stuck pipe, lost circulation and kick, and what fixed
it. That knowledge is written in crew shorthand and scattered across years of reports, so it is
hard to find when a new problem starts. The reports are also too confidential to send to a cloud
artificial intelligence service, and a rig often has little or no internet.

## The solution

FieldMind puts that knowledge on the rig, offline. A crew member speaks or types a log entry on a
phone and sees at once what kind of operation it is and whether something went wrong, and why. An
engineer asks "when did we lose circulation before, and what fixed it?" and hears a short answer
that cites the past reports. Two small classifiers trained with distil labs run on a laptop and on
the phone itself; nothing leaves those two devices.

## Key features

- **Activity label and problem alert with its reason.** Each entry gets one of 16 activity labels
  and a Problem or OK decision that names why: the trained model, a safety term such as stuck pipe
  or an overpull of 20 tonnes or more, or both.
- **What fixed it last time.** For a problem entry, the three most similar past crew-flagged
  incidents, each with what its report logged next, cited, offered as the nearest reports for
  reference; FieldMind says no close past incident was found rather than claim a match.
- **Ask Travis, with citations and declines.** Ask the past reports by voice or text and get a cited
  answer, read aloud; it answers only from retrieved past entries, and when the reports do not cover
  a question, it says so.
- **Hidden problems.** Past entries the crews logged as OK that FieldMind flags, by wellbore and day.
- **Voice in and out.** Speech to text for entries and questions, text to speech for answers, all on
  the laptop.
- **Phone mode with an offline queue and sync.** Both classifiers run on the phone; entries logged
  while the laptop is away wait in an outbox and are sent, once each, when it is back.
- **Dashboard.** Problem hours by wellbore and activity.

<p>
  <img src="docs/images/after-log-laptop.png" width="620" alt="Log on the laptop: an entry flagged as a problem with its reason, and what fixed it last time, cited">
  <img src="docs/images/after-ask-orb-speaking-phone.png" width="200" alt="Ask Travis on the phone: a question asked by voice, answered with citations and read aloud">
</p>

Demo video: link to come.

Trained classifiers and their model card:
[Icon1c/fieldmind-classifiers](https://huggingface.co/Icon1c/fieldmind-classifiers) on Hugging Face.

## Results

All scores are on whole wells no model trained on (F-10, and F-11 with its sidetracks), against the
crews' own labels, with 95% bootstrap intervals in brackets. MCC is the Matthews correlation
coefficient: 0 for any constant or random guess, 1 for perfect. TF-IDF (term frequency times inverse
document frequency) with logistic regression is a word-weight classifier trained on the crews'
labels.

**1. Lift on the 2,638 test-well entries that informed no choice.**

| 2,638 test-well entries | Activity accuracy (16 labels) | Problem MCC |
| --- | --- | --- |
| Qwen3-0.6B before training | 0.331 [0.313, 0.349] | 0.014 [-0.024, 0.046] |
| TF-IDF and logistic regression | 0.562 [0.543, 0.580] | 0.347 [0.293, 0.401] |
| **FieldMind, Qwen3-0.6B on the laptop** | **0.605 [0.588, 0.623]** | **0.395 [0.339, 0.450]** |
| **Lift over the base model** | **+0.275 [+0.250, +0.300]** | **+0.381 [+0.319, +0.450]** |

**2. Student against the teacher and large models, on the other 400 test-well entries.** distil
labs scores on a fixed random sample of 400 test-well entries, and the team used those scores to
choose the teacher prompt round, the synthetic top-up and the student size. No model trained on
these rows, but the choices followed them, so these figures are optimistic. They are the only rows
the teacher and the cloud models were scored on.

| 400 scored test-well entries | Activity accuracy | Problem MCC |
| --- | --- | --- |
| Qwen3-0.6B before training | 0.325 [0.280, 0.375] | -0.028 [-0.144, 0.072] |
| Teacher GLM-5.3, zero-shot (mean of 2 runs) | 0.505 | 0.271 |
| GPT-6.1 Terra, zero-shot | 0.520 [0.470, 0.573] | 0.293 [0.184, 0.405] |
| Kimi K3.1 Pro, zero-shot | 0.495 [0.445, 0.545] | 0.350 [0.231, 0.455] |
| **FieldMind, Qwen3-0.6B on the laptop** | **0.655 [0.608, 0.700]** | **0.351 [0.186, 0.488]** |

The 0.6 billion parameter student beats every large model on activity, by +0.135 [+0.083, +0.188]
over GPT-6.1 Terra (exact McNemar test p = 1.1e-6), and ties the best of them on problems.

**3. Problem events caught and false alarms.** Crews flag a whole stretch of time, so the alert is
also scored per event. On all 3,038 test-well entries (131 crew problem events over 244
report-days), the shipped alert (model probability at least 0.25, or a safety term) catches **93 of
131 events** (71% [63%, 79%]) at **0.488 false-alarm events per report-day** [0.389, 0.586], about
one every two days. The model alone at 0.5 catches 83 at 0.193.

**4. What the crews' labels taught us.** In the training wells the crews labelled as OK **71% of
the entries with an overpull of 20 tonnes or more** (54 of 76) and **81% of the entries with a kick
or another well control term** such as an influx, a pit gain or a shut-in (88 of 108). We tried to
teach the model otherwise with 500 or 1,000 teacher-written rows aimed at kicks, stuck pipe, losses
and overpull, trained each recipe twice, and compared them on four training wells the candidates
never trained on (5,128 entries, 334 report-days):

| Training data (two runs each) | Mean MCC | Mean false alarms per report-day |
| --- | --- | --- |
| Crew rows only | 0.441 | 0.192 |
| Crew rows plus 500 aimed rows | 0.422 | 0.225 |
| Crew rows plus 1,000 aimed rows | 0.447 | 0.207 |

The largest gap between two runs of the same recipe is 0.012 MCC, so no top-up beats crew rows alone
beyond the noise. The model learns the crews' convention, and the safety terms flag what that
convention leaves out; the aimed top-up was not shipped.

**5. What fixed it last time.** A gate for close past incidents reached 5 of 6 relevant on training
wells but 17 of 40 (43% [29%, 58%]) on the test wells, against 8 of 20 with no gate, so FieldMind
claims no match and shows the nearest reports for reference.

On the laptop each classifier labels an entry in a median of 43 milliseconds (activity) and 29
milliseconds (problem), and agrees with distil labs' own predictions on 90.0% and 98.75% of the 400
rows. Every number is recomputed from the raw predictions by the make evaluate command into
[results/metrics.json](results/metrics.json); method, intervals and every comparison are in
[Dataset and models](docs/DATASET_AND_MODELS.md).

## Tech stack and partners

Python 3.12 with FastAPI on the laptop; llama.cpp runs the models (llama-server on the laptop,
wllama in the phone's browser); faster-whisper and Gradium Phonon for voice; ClickHouse chDB for the
report store; a plain JavaScript progressive web app on the phone. Every library and tool:
[Technical design](docs/TECHNICAL_DESIGN.md).

| Partner | What it does in FieldMind | Where | When |
| --- | --- | --- | --- |
| distil labs | Trains both classifiers: teacher GLM-5.3, synthetic data with mutators and a validator, LoRA (low-rank adaptation) fine-tuning of Qwen3-0.6B. Trainings 0fa3da26-cde7-4a80-8df4-ba90bb5d6b80 (activity) and 2142df14-dfe8-44c9-baca-3550ce79518b (problem) | distil/, pipeline/data/distil_export.py, pipeline/inference/merge_lora.py, distil/provenance.json | Build time; the trained models run offline at run time |
| Gradium | Phonon 31m-en reads answers aloud on the laptop; optional cloud voice | server/voice/ | Run time |
| ClickHouse chDB | In-process store of every report and field entry, and the dashboard | server/store.py, pipeline/data/load_chdb.py | Run time (loaded at build time) |
| Aikido | Scans the code, secrets and dependencies and runs a penetration test from its dashboard | [Security and privacy](docs/SECURITY_AND_PRIVACY.md), the make scan command | Build time |
| Tavily | Searches public definitions for the drilling glossary the answer model reads | pipeline/data/glossary.py, config/glossary.json | Build time |

Aikido after the last scan on 29 November 2026: 0 open issues for the repository; all 15
penetration test findings were fixed in code and closed with their commits.

![Aikido repository page for fieldmind showing 0 issues](docs/figures/aikido-repository.png)

## Hardware

Tested on an Apple M5 Pro laptop with 24 GB RAM (memory) and an iPhone 17 in Safari, in airplane
mode with Wi-Fi to the laptop.

## Run it yourself

Needs macOS (tested) or Linux, Python 3.12 and Homebrew. Only the downloads need internet.

```bash
git clone https://github.com/My-Hackathon-Projects/fieldmind.git && cd fieldmind
python3.12 -m venv .venv
make install install-build lint typecheck test
make raw-data data baselines db
make serve
```

Before make serve, once:

1. Install llama.cpp and mkcert with Homebrew.
2. Download the answer model, Qwen3-4B-Instruct-2507-Q4_K_M.gguf from the Hugging Face repository
   unsloth/Qwen3-4B-Instruct-2507-GGUF, into models/. With HF_HOME set to the project's
   .cache/huggingface folder, download Systran/faster-whisper-small.en and gradium/phonon-31m-en
   (revision 92741c5b07d085ff840e26fea8ce43110b87852f), and gradium/phonon-voices into
   models/hf/phonon-voices.
3. Download the two classifiers, 639 MB each, from the Hugging Face repository
   [Icon1c/fieldmind-classifiers](https://huggingface.co/Icon1c/fieldmind-classifiers) into
   models/, and check them against their SHA-256 sums:

   ```bash
   .venv/bin/hf download Icon1c/fieldmind-classifiers fm-activity-q8_0.gguf fm-problem-q8_0.gguf --local-dir models/
   shasum -a 256 -c <<'EOF'
   bb362a1634046cfbc28e9ca79f0b3d7a69692007ea720a309844159097054ad8  models/fm-activity-q8_0.gguf
   994f65799f742eea7227bcb3faee1c14bc9d0c978715c6ca10dd4543189efd39  models/fm-problem-q8_0.gguf
   EOF
   ```

   To rebuild them instead, run the make gguf command, once with TASK set to activity and SLM to
   0fa3da26-cde7-4a80-8df4-ba90bb5d6b80, once with TASK set to problem and SLM to
   2142df14-dfe8-44c9-baca-3550ce79518b. This needs the distil CLI (command-line tool) logged in to
   the team's distil labs account, and llama.cpp's converter; without the files, make serve names
   each one that is missing.
4. Make a certificate for HTTPS (the encrypted web protocol) with mkcert for the laptop's address on the router, localhost and
   127.0.0.1, into certs/ (cert.pem and key.pem). On the iPhone, install only rootCA.pem from the
   folder mkcert names (never rootCA-key.pem) and turn on full trust for it.
5. In a .env file, set FM_TOKEN to a random pairing token of at least 32 characters and FM_HOST_IP to
   the laptop's address in the certificate. Without FM_HOST_IP the server listens on 127.0.0.1 only
   and no phone can reach it. Every other setting is listed in server/settings.py.
6. Once the classifiers are in models/, run make flags. It labels every past entry with the problem
   model for Hidden problems (about 10 minutes on the laptop above); until then that view says it is
   not ready.

make serve starts the three model servers, waits until they are ready, serves the app over HTTPS and
prints a pairing QR (quick response) code in the terminal; scan it with the phone on the same
network. To use the phone without the laptop, switch on "Run models on this phone" in Log once while the
laptop is reachable. Ctrl+C stops everything. The make e2e command runs every feature with outbound
network denied; make check-requirements writes [Requirements](docs/REQUIREMENTS.md). To run the
checks in Linux, build the Dockerfile (see [Contributing](CONTRIBUTING.md)).

## Repository layout

| Path | What it holds |
| --- | --- |
| server/ | The laptop's application programming interface (API): routes, limits, pairing, model client, problem decision, retrieval, incidents, store and voice |
| web/ | The phone app, its service worker and the vendored wllama |
| pipeline/ | Build steps: data preparation, distil labs export, model conversion, evaluation and the requirements check |
| config/ | Safety terms, problem threshold and drilling glossary |
| distil/ | distil labs job descriptions, configs and the provenance record of the shipped models |
| results/ | Every reported number: metrics, incident and hidden-problem checks |
| tests/ | Unit, security, phone app and end-to-end tests |
| docs/ | [Problem statement](docs/PROBLEM_STATEMENT.md), [Product overview](docs/PRODUCT_OVERVIEW.md), [Architecture](docs/ARCHITECTURE.md), [Technical design](docs/TECHNICAL_DESIGN.md), [Dataset and models](docs/DATASET_AND_MODELS.md), [Security and privacy](docs/SECURITY_AND_PRIVACY.md), [Roadmap](docs/ROADMAP.md), [Requirements](docs/REQUIREMENTS.md) |

## Team

- Rishabh Tiwari, rishtiwari98@gmail.com
- Vinayak Joshi, vinayakjoshi2001@gmail.com

## Licence and data

The code is [MIT licensed](LICENSE). Volve data © Equinor and the Volve licence partners, under the
Equinor Open Data Licence; the Hugging Face dataset card
([bengsoon/volve_daily_drilling_report](https://huggingface.co/datasets/bengsoon/volve_daily_drilling_report))
lists CC BY 4.0 (Creative Commons Attribution), and the data may not be sold. The dataset is not in
this repository; the documentation quotes a few short entries as examples, under the same
attribution. Every model and its licence is listed in [NOTICE](NOTICE).
