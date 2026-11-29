# FieldMind

**Drilling know-how that works without the cloud.**

## The problem

Every drilling rig writes a daily report in free text. Those reports hold a company's hardest-won
safety knowledge: every stuck pipe, lost circulation and kick, and what fixed it. But it is written
in crew shorthand, scattered across years, too confidential for a cloud artificial intelligence
(AI) service, and a rig often has little or no internet ([Problem statement](docs/PROBLEM_STATEMENT.md)).

## The solution

FieldMind puts that knowledge on the rig, offline. A crew member speaks or types a log entry on a
phone and sees at once the kind of operation, whether something went wrong, and why. An engineer
asks "when did we lose circulation before, and what fixed it?" and hears a short answer citing past
reports. Two small classifiers trained with distil labs run on a laptop and on the phone. By default
nothing leaves the two devices; the optional Gradium cloud voice is off unless configured.

## Key features

- **Activity label and problem alert with its reason:** 16 activity labels, and Problem or OK naming
  why (the trained model, a safety term such as stuck pipe or an overpull of 20 tonnes or more, or
  both).
- **What fixed it last time:** the nearest past crew-flagged incidents with what each report logged
  next, cited; it claims no match.
- **Ask Travis:** Travis is the voice assistant. He answers questions about past reports only from
  the entries he retrieved, with citations, in the local Phonon voice "Trevor", or says they do not
  cover the question.
- **Hidden problems:** past entries the crews logged as OK that FieldMind flags.
- **Phone mode:** both classifiers run in the phone's browser as 4-bit copies that fit an iPhone 17;
  entries wait in an outbox while the laptop is away.
- **Shift brief:** a wellbore's last 12 report hours (flagged entries, hidden problems, hours by
  activity) in quoted, cited sentences, read aloud by Travis.
- **Voice in and out, and a dashboard** of problem hours.

<p>
  <img src="docs/images/after-log-laptop.png" width="620" alt="Log on the laptop: an entry flagged as a problem with its reason, and the nearest past reports offered for reference">
  <img src="docs/images/after-ask-orb-speaking-phone.png" width="200" alt="Ask Travis on the phone: a question asked by voice, answered with citations and read aloud">
</p>

Trained classifiers and their model card:
[Icon1c/fieldmind-classifiers](https://huggingface.co/Icon1c/fieldmind-classifiers) on Hugging Face.

## How it works

The phone talks to the laptop's application programming interface (API) over HTTPS (encrypted web
traffic) on the local Wi-Fi ([Architecture](docs/ARCHITECTURE.md)).

```mermaid
flowchart LR
    PH["Phone app<br/>both classifiers on the phone, outbox"] <-->|"HTTPS on the local Wi-Fi, pairing token"| API["Laptop API<br/>FastAPI"]
    API --> CL["Activity and problem classifiers<br/>Qwen3-0.6B trained with distil labs"]
    CL --> DEC["Problem decision<br/>probability or safety term"]
    API --> ASK["Ask Travis<br/>retrieval and Qwen3-4B answer model"]
    API --> V["Voice<br/>faster-whisper in, Phonon out"]
    API <--> DB[("Report store<br/>ClickHouse chDB")]
```

## Results

Scored against the crews' own labels on whole wells no model trained on (F-10, and F-11 with its
sidetracks), with 95% bootstrap intervals in brackets. MCC is the Matthews correlation coefficient:
0 for a constant or random guess, 1 for perfect.

| Measure (entries scored) | Qwen3-0.6B before training (0.6 billion parameters) | Teacher GLM-5.3, mean of 2 runs (size not published) | FieldMind: the same Qwen3-0.6B trained with distil labs |
| --- | --- | --- | --- |
| Activity accuracy, 16 labels (2,638 clean) | 0.331 | not scored | **0.605**, lift +0.275 [+0.250, +0.300] |
| Problem MCC (2,638 clean) | 0.014 | not scored | **0.395**, lift +0.381 [+0.319, +0.450] |
| Activity accuracy (400 scored) | 0.325 | 0.505 | **0.655** [0.608, 0.700] |
| Problem MCC (400 scored) | -0.028 | 0.271 | **0.351** [0.186, 0.488] |
| Crew problem events caught by the alert (3,038, all test-well entries) | not scored | not scored | **93 of 131 (71.0%)** [63.4%, 79.4%] |
| False-alarm events per report-day (3,038) | not scored | not scored | **0.488** [0.389, 0.586] |
| Ask Travis answers right (20 training-well questions, judged blind) | not scored | not scored | **16 of 20** |
| Hidden problems that are real trouble (50 of the 175 crew-OK entries flagged) | not scored | not scored | **about half: 25 of 50** [36.6%, 63.4%], two blind reviews agreeing 84% |

The 2,638 clean entries informed no choice; the 400 scored entries guided the prompt, top-up and
size choices, so their figures are optimistic, and only they were scored for the teacher and the
cloud models (the best, GPT-6.1 Terra, reached 0.520 activity accuracy). Each classifier labels an
entry on the laptop in a median of 43 milliseconds (activity) or 29 (problem); method, baselines
and limits are in [Dataset and models](docs/DATASET_AND_MODELS.md).

## Tech stack and partners

Python 3.12 and FastAPI; llama.cpp (llama-server on the laptop, wllama in the phone's browser);
faster-whisper and Gradium Phonon for voice; ClickHouse chDB; a plain JavaScript progressive web app.
Every library and tool: [Technical design](docs/TECHNICAL_DESIGN.md).

| Partner | What it does in FieldMind | Where | When |
| --- | --- | --- | --- |
| distil labs | Trains both classifiers from teacher GLM-5.3 by LoRA (low-rank adaptation) fine-tuning of Qwen3-0.6B: activity on all real rows plus 500 teacher-generated rows, problem on real rows only, as teacher-generated problem rows did not help ([aimed top-up](docs/DATASET_AND_MODELS.md)). Trainings 0fa3da26-cde7-4a80-8df4-ba90bb5d6b80 (activity) and 2142df14-dfe8-44c9-baca-3550ce79518b (problem) | distil/, distil/provenance.json, pipeline/data/distil_export.py, pipeline/inference/merge_lora.py | Build time |
| Gradium | Phonon 31m-en speaks Travis's answers on the laptop; the Gradium cloud voice only when FM_VOICE_BACKEND is gradium and a key is set | server/voice/ | Run time |
| ClickHouse chDB | In-process store of every report and field entry, and the dashboard | server/store.py, pipeline/data/load_chdb.py | Run time |
| Aikido | Scans from its dashboard (code, secrets, dependencies, infrastructure as code, licences, malware, access control) plus a penetration test; 0 open issues on 29 November 2026. make scan is the local equivalent (pip-audit, bandit, gitleaks, npm audit), not Aikido | [Security and privacy](docs/SECURITY_AND_PRIVACY.md) | Build time |
| Tavily | Searched drilling sources to check and refine the 68 glossary definitions (config/glossary.json) the answer model reads; its raw results are not kept in git | pipeline/data/glossary.py | Build time |

![Aikido feed for the team's organisation on 29 November 2026: 0 grouped issues](docs/figures/aikido-feed.png)

## Hardware

Tested on an Apple M5 Pro laptop with 24 GB RAM (gigabytes of memory) and an iPhone 17 in Safari
in airplane mode. Serving is tested on macOS on Apple silicon only; the checks also run on Linux in
the Dockerfile, but Linux serving is untested.

## Run it yourself

Needs macOS on Apple silicon, Python 3.12 and Homebrew. Only the downloads need internet.

```bash
git clone https://github.com/My-Hackathon-Projects/fieldmind.git && cd fieldmind
python3.12 -m venv .venv
make install install-build lint typecheck test
make raw-data data baselines db
.venv/bin/hf download Icon1c/fieldmind-classifiers fm-activity-q8_0.gguf fm-problem-q8_0.gguf fm-activity-phone-q4_k_m.gguf fm-problem-phone-q4_k_m.gguf --local-dir models/
make serve
```

Before make serve, once:

1. Install llama.cpp and mkcert with Homebrew.
2. Download into models/ the answer model Qwen3-4B-Instruct-2507-Q4_K_M.gguf from the Hugging Face
   repository unsloth/Qwen3-4B-Instruct-2507-GGUF. With HF_HOME set to .cache/huggingface, download
   Systran/faster-whisper-small.en and gradium/phonon-31m-en (revision
   92741c5b07d085ff840e26fea8ce43110b87852f), and gradium/phonon-voices into models/hf/phonon-voices.
3. Check the classifiers, downloaded above from
   [Icon1c/fieldmind-classifiers](https://huggingface.co/Icon1c/fieldmind-classifiers), against their
   SHA-256 sums (file fingerprints): the laptop's 8-bit files (639 megabytes each, as in
   distil/provenance.json) and the phone's 4-bit copies (397 megabytes each, which make phone-gguf
   builds from the full-precision files; without them the phone gets the 8-bit files, which do not
   both fit an iPhone tab):

   | File | SHA-256 |
   | --- | --- |
   | models/fm-activity-q8_0.gguf | bb362a1634046cfbc28e9ca79f0b3d7a69692007ea720a309844159097054ad8 |
   | models/fm-problem-q8_0.gguf | 994f65799f742eea7227bcb3faee1c14bc9d0c978715c6ca10dd4543189efd39 |
   | models/fm-activity-phone-q4_k_m.gguf | 40d3e5c2d54e44438cf9e8fb108cf2689d024e602e64cd26177a64ab036e2369 |
   | models/fm-problem-phone-q4_k_m.gguf | 8760a8346cc6193b0f5e9eb0521b358467d7aa4b555784677df664c22665a7d7 |

   To rebuild them instead, run make gguf with TASK activity and SLM
   0fa3da26-cde7-4a80-8df4-ba90bb5d6b80, then TASK problem and SLM
   2142df14-dfe8-44c9-baca-3550ce79518b. This needs the distil CLI (command-line tool) logged in to
   the team's distil labs account, and the llama.cpp source and converter environment that the make
   variables LLAMA_SRC and CONVERT_PY point to ([Contributing](CONTRIBUTING.md)).
4. With mkcert, make a certificate for the laptop's address, localhost and 127.0.0.1 into certs/
   (cert.pem, key.pem); on the iPhone, fully trust only rootCA.pem (never rootCA-key.pem).
5. In .env, set FM_TOKEN to a random pairing token of 32 or more characters and FM_HOST_IP to the
   laptop's address, without which no phone can reach it. The other FM variables (settings named
   FM_) are in server/settings.py.
6. Run make flags once to label every past entry for Hidden problems (about 10 minutes).

make serve starts the model servers and the app over HTTPS, names any missing file, and prints a
pairing QR (quick response) code for the phone. make e2e runs every feature with outbound network
denied; make check-requirements writes [Requirements](docs/REQUIREMENTS.md); make evaluate
recomputes the classifier metrics in results/metrics.json from prediction files kept on the build
laptop, not in git. The incident and hidden-problem figures come from their own scripts with a
language-model judge.

## Repository layout

server/ is the laptop's API; web/ the phone app with the vendored wllama; pipeline/ the build steps
(data, distil labs export, model conversion, evaluation, requirements check); config/ the safety
terms, problem threshold and glossary; distil/ the distil labs job descriptions and the provenance
of the shipped models; results/ every reported number; tests/ the unit, security, phone app and
end-to-end tests. Documents: [Problem statement](docs/PROBLEM_STATEMENT.md),
[Product overview](docs/PRODUCT_OVERVIEW.md), [Architecture](docs/ARCHITECTURE.md),
[Technical design](docs/TECHNICAL_DESIGN.md), [Dataset and models](docs/DATASET_AND_MODELS.md),
[Security and privacy](docs/SECURITY_AND_PRIVACY.md), [Roadmap](docs/ROADMAP.md),
[Requirements](docs/REQUIREMENTS.md).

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
