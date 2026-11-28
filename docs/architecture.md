# FieldMind: architecture and build guide

**Big Berlin Hack, 28–29 Nov 2026 · Track: Going Offline (distil labs) · Submission: Sun 29 Nov, 14:00 CET**
**Companion to:** `idea.md` (the why). This file is the how. It is meant to be the only document you need open while building.
Every external fact links to its source in section 18.

**How to read the labels in this document**

| Label | Meaning |
| --- | --- |
| ✅ Verified | Checked against the official docs, model card or dataset page |
| ⚠️ Check | Could not be confirmed from a public page, or the vendor changes it often. The section says how to check it in one minute |
| 🧪 Test early | Works on paper; try it on your own devices first |

The data script below has **not** been run end to end yet. It was written against the verified column list and prints every distribution it relies on, so you will see at once if a field looks different.

---

## Contents

1. The decision in one page: phone in front, laptop as the offline edge box
2. System overview (diagrams)
3. Hardware, network and accounts
4. Repository layout
5. Step 1: get and prepare the data
6. Step 2: baselines (keyword rules and TF-IDF)
7. Step 3: train the classifiers with distil labs
8. Step 4: run the trained model offline on the laptop
9. Step 5: the other offline models (answers, speech in, speech out)
10. Step 6: the database (ClickHouse chDB)
11. Step 7: the backend API
12. Step 8: the phone app (PWA)
13. Step 9: the benchmark (how we prove it works)
14. Security build (Aikido Most Secure Build)
15. Rules and partner compliance
16. Build timeline, demo runbook and fallbacks
17. Risks and questions to ask on Discord
18. Sources

---

## 1. The decision in one page

### What runs where

| Part | Runs on | Why |
| --- | --- | --- |
| The app the user touches (record a question, see the answer, hear it, log an entry) | **Phone**, as a Progressive Web App in Safari or Chrome | Phones are what crews carry. A PWA works on iOS and Android with one codebase, installs to the home screen and needs no app store. |
| Speech to text, the two distil-trained classifiers, the answer model, text to speech, the database | **Laptop** ("FieldMind Edge"), macOS or Linux | See "why not everything on the phone" below. |
| The link between them | A **local Wi-Fi network with no internet** (a travel router with no WAN cable, or an Android hotspot with mobile data off) | Proves "offline" visibly: the phone is in airplane mode with Wi-Fi on, the laptop has no route to the internet. |
| Fallback | The same web app opened **on the laptop itself** at `https://localhost:8443` | Works even if the phone, router or certificates fail. |

This mirrors how rigs really work: an edge server on the rig's own network, with crews on handhelds. Say it this way on stage: "The rig's laptop is the brain, the phone is the walkie-talkie, and nothing leaves the rig."

### Why not everything on the phone (verified constraints)

1. **ClickHouse chDB has no iOS or Android build.** It ships for macOS and Linux on x86_64 and ARM64 only. ✅ If ClickHouse is one of our 4 partner technologies, it must run on the laptop.
2. **The answer model (Gemma 3 4B, 2.49 GB at Q4_K_M) plus Whisper plus two classifiers** is too heavy for a mid-range phone to run together, and too risky to build natively in 2 days.
3. **distil labs officially supports only vLLM for local serving** (GPU). ✅ We use a documented open-source conversion to run on a CPU laptop (section 8). Doing the same on a phone adds a third unknown.
4. **A 2-person team has about 30 hours.** A native iOS plus Android app is not realistic. A PWA is.

**Stretch (only if everything else is done by Sunday 10:00):** run the 0.6B classifier directly on the phone. llama.cpp has official iOS (XCFramework) and Android examples, and the GGUF we build in section 8 is the file it needs. Do not plan around this.

### The two rules this architecture is built to satisfy

- **Going Offline track:** train with distil labs, use the trained model in the demo, show results against the base model on held-out examples. ✅ Sections 7, 8 and 13.
- **At least 4 partner technologies:** distil labs, Gradium (Phonon), ClickHouse (chDB), Aikido, Tavily (build time). ✅ Section 15.

---

## 2. System overview

### 2.1 Context: who talks to what

```mermaid
flowchart LR
    subgraph RIG["Rig / site network, no internet"]
        P["Phone (PWA)<br/>Safari or Chrome<br/>airplane mode + Wi-Fi"]
        R["Wi-Fi router<br/>no WAN cable"]
        subgraph L["Laptop: FieldMind Edge"]
            API["FastAPI server<br/>HTTPS :8443<br/>pairing token"]
            STT["faster-whisper<br/>speech to text"]
            C1["llama-server :8081<br/>activity classifier<br/>(distil-trained Qwen3-0.6B)"]
            C2["llama-server :8082<br/>problem classifier<br/>(distil-trained Qwen3-0.6B)"]
            G["llama-server :8083<br/>Gemma 3 4B answers"]
            TTS["Gradium Phonon<br/>text to speech"]
            DB[("ClickHouse chDB<br/>reports + labels")]
        end
        P <-- "HTTPS, LAN only" --> R <--> API
        API --> STT
        API --> C1
        API --> C2
        API --> G
        API --> TTS
        API <--> DB
    end
    CLOUD["Internet"] -.-x RIG
```

Everything on the right binds to `127.0.0.1` except the FastAPI server. The phone can only reach the FastAPI server, and only with the pairing token.

### 2.2 Build time versus run time

```mermaid
flowchart TB
    subgraph BUILD["BUILD TIME (internet allowed)"]
        HF["Hugging Face:<br/>bengsoon/volve_daily_drilling_report"] --> PREP["scripts/01_prepare.py<br/>explode entries, clean, label,<br/>split by wellbore"]
        TAV["Tavily search:<br/>drilling glossary"] --> GLOS["data/glossary.json<br/>(hand-checked)"]
        PREP --> SEED["distil/activity/*.jsonl<br/>distil/problem/*.jsonl"]
        GLOS --> JD["job_description.json<br/>label definitions"]
        SEED --> DL["distil labs cloud:<br/>teacher eval, synthetic data,<br/>fine-tune Qwen3-0.6B"]
        JD --> DL
        DL --> TAR["model.tar<br/>LoRA adapter + model_client.py"]
        TAR --> MERGE["scripts/03_merge_lora.py<br/>PEFT merge"] --> GGUF["llama.cpp convert + quantize<br/>models/*.gguf"]
        PREP --> PARQ["data/activities.parquet"]
        AIK["Aikido scan of GitHub repo"]
    end
    subgraph RUN["RUN TIME (no internet)"]
        GGUF --> SRV["llama-server"]
        PARQ --> CH[("chDB")]
        SRV --> APP["FastAPI + PWA"]
        CH --> APP
    end
```

### 2.3 Flow A: a crew member logs an entry ("is this a problem?")

```mermaid
sequenceDiagram
    actor U as Driller (phone)
    participant W as PWA
    participant A as FastAPI
    participant S as faster-whisper
    participant C1 as Activity model
    participant C2 as Problem model
    participant D as chDB
    U->>W: speaks or types "Overpull 25 t at 2840 m, worked pipe free"
    W->>A: POST /api/stt (audio)  [Bearer token]
    A->>S: transcribe (int8, CPU)
    S-->>A: text
    A-->>W: text (user can correct it)
    W->>A: POST /api/classify {text}
    A->>C1: chat completion, grammar = label list
    A->>C2: chat completion, grammar = problem | ok
    C1-->>A: drilling_trip
    C2-->>A: problem
    A->>D: insert entry + labels (+ wellbore, depth)
    A-->>W: {label, problem, similar past entries}
    W-->>U: red "Problem" badge + 3 similar past cases
```

### 2.4 Flow B: an engineer asks a question ("what worked last time?")

```mermaid
sequenceDiagram
    actor U as Engineer (phone)
    participant W as PWA
    participant A as FastAPI
    participant S as faster-whisper
    participant I as TF-IDF index (in memory)
    participant D as chDB
    participant G as Gemma 3 4B
    participant T as Phonon
    U->>W: "When did we have lost circulation, and what fixed it?"
    W->>A: POST /api/stt → text
    W->>A: POST /api/ask {question, wellbore?}
    A->>D: rows allowed by filters (wellbore / problem only)
    A->>I: top 8 most similar entries
    A->>G: prompt = question + 8 numbered entries, "cite [n], answer only from these"
    G-->>A: 2–4 sentence answer with [n] citations
    A-->>W: answer + cited entries (date, wellbore, depth)
    W->>A: POST /api/tts {answer}
    A->>T: synthesise WAV (24 kHz)
    T-->>A: wav
    A-->>W: audio/wav
    W-->>U: plays the answer, shows sources
```

### 2.5 Flow C: the benchmark (what the judges score)

```mermaid
flowchart LR
    TEST["Held-out test set<br/>(wellbores first drilled in 2016,<br/>never seen in training)"] --> K["Keyword rules"]
    TEST --> TF["TF-IDF + logistic regression"]
    TEST --> B["Base Qwen3-0.6B<br/>same prompt, same grammar"]
    TEST --> F["FieldMind<br/>distil-trained Qwen3-0.6B"]
    TEST --> T["Teacher GPT-OSS-120B<br/>(distil teacher evaluation)"]
    K & TF & B & F & T --> M["scripts/04_eval.py<br/>accuracy, macro-F1, problem F1,<br/>latency on laptop CPU"]
    M --> CHART["results.md + one bar chart"]
```

---

## 3. Hardware, network and accounts

### 3.1 Hardware

| Item | Minimum | Recommended | Why |
| --- | --- | --- | --- |
| Laptop OS | macOS 12+ or Linux (x86_64 or ARM64) | Apple Silicon Mac | chDB does not support Windows. ✅ On Windows, use WSL2 (Ubuntu) and accept the extra network step. |
| Laptop RAM | 16 GB | 16–32 GB | Two Q8 classifiers (~0.6 GB each), Gemma 3 4B Q4_K_M (2.49 GB), Whisper small (~0.5 GB), plus Python |
| Free disk | 15 GB | 25 GB | Models, Python packages, llama.cpp build, HF cache for the merge step |
| Phones | Any iPhone (iOS 16+) or Android with Chrome | One of each | Test both early |
| Router | Any Wi-Fi router or travel router (e.g. a GL.iNet), **no WAN cable** | Same | A network with no internet that both devices join |

### 3.2 Network setup (🧪 Test early)

1. Power the router with **nothing in its WAN port**. Join the laptop and the phone to it.
2. Give the laptop a fixed IP. Either reserve it in the router's DHCP page or set it manually (e.g. `192.168.8.10`). The HTTPS certificate is issued for this IP, so it must not change.
3. Prove there is no internet: on the laptop run `ping -c 2 1.1.1.1` and show it fails. On the phone, turn on airplane mode, then turn Wi-Fi back on and join the router.
4. Laptop firewall: allow incoming connections only to the Python process (macOS asks the first time; on Linux `sudo ufw allow from 192.168.8.0/24 to any port 8443 proto tcp`).

Alternatives, in order: an Android phone's hotspot with mobile data switched off (Android allows a hotspot without data; iPhone Personal Hotspot needs cellular, so don't rely on it), or the laptop-only fallback at `https://localhost:8443`.

### 3.3 HTTPS on the phone (needed for the microphone)

Browsers only allow `getUserMedia` (microphone) and service workers in a **secure context**: HTTPS, or `localhost`. ✅ A phone reaching `http://192.168.8.10` is not a secure context, so the mic button would silently fail. We use **mkcert**, which creates a local certificate authority and a certificate trusted by your own devices.

```bash
# macOS (Linux: install from the mkcert GitHub releases, plus libnss3-tools)
brew install mkcert
mkcert -install                                    # trusts the local CA on the laptop
mkdir -p certs
mkcert -cert-file certs/cert.pem -key-file certs/key.pem \
       192.168.8.10 fieldmind.local localhost 127.0.0.1
mkcert -CAROOT                                     # folder that holds rootCA.pem
```

**iPhone** ✅: AirDrop or email `rootCA.pem` (never `rootCA-key.pem`) to the phone → Settings → "Profile Downloaded" → Install → then Settings → General → About → Certificate Trust Settings → turn on full trust for the mkcert root.

**Android** 🧪: copy `rootCA.pem` to the phone → Settings → Security → Encryption & credentials → Install a certificate → CA certificate. Menu names differ by maker. Chrome on Android trusts user-installed CAs for websites, but test it early. If it fails, demo on the iPhone and the laptop.

**Never commit anything in `certs/`, and never share `rootCA-key.pem`.** Anyone with that key can impersonate any website to your devices. After the hackathon run `mkcert -uninstall` and delete the profile from the phone.

### 3.4 Accounts (create today)

| Account | Needed for | Cost | Key goes in |
| --- | --- | --- | --- |
| distil labs (`distil signup`) | Training | Hackathon credits (ask on Discord) | CLI login, not a file |
| Hugging Face | Downloading the dataset and models (Qwen3 and the ggml-org GGUFs are not gated) | Free | not needed unless a model is gated |
| Tavily (app.tavily.com) | Build-time glossary search | Free, 1,000 credits a month | `.env` → `TAVILY_API_KEY` |
| Aikido (app.aikido.dev, sign in with GitHub) | Security scan | Free Developer plan, no card | Nothing in the repo |
| GitHub | Public repo | Free | — |

---

## 4. Repository layout

```text
fieldmind/
├── README.md                  # setup, run, results, every API/framework/tool used (rule)
├── LICENSE                    # MIT for our code
├── NOTICE                     # Volve / Equinor attribution, model licences
├── .gitignore                 # data/, models/, certs/, .env, *.gguf, *.tar
├── .env.example               # names of the env vars, no values
├── requirements.in            # runtime deps (unpinned list)
├── requirements.txt           # pinned with hashes (pip-compile)
├── requirements-build.in      # build-only deps (datasets, torch, peft, tavily)
├── requirements-build.txt
├── Makefile                   # make data | baselines | serve | eval | scan
├── scripts/
│   ├── 00_glossary_tavily.py  # build time, needs internet
│   ├── 01_prepare.py          # Volve → cleaned entries, splits, distil files
│   ├── 02_baselines.py        # keyword + TF-IDF
│   ├── 03_merge_lora.py       # distil LoRA → merged HF model
│   ├── 04_eval.py             # all contestants on the same test set
│   └── 05_load_chdb.py        # parquet → chDB
├── distil/
│   ├── activity/              # config.yaml, job_description.json, train.jsonl, test.jsonl
│   └── problem/
├── server/
│   ├── app.py                 # FastAPI routes, auth, static files
│   ├── settings.py            # env vars, paths, ports
│   ├── llm.py                 # calls to llama-server
│   ├── speech.py              # faster-whisper + Phonon
│   ├── store.py               # chDB + TF-IDF retrieval
│   └── prompts.py             # system prompts copied from model_client.py
├── web/
│   ├── index.html
│   ├── app.js
│   ├── style.css
│   ├── manifest.webmanifest
│   ├── sw.js                  # caches the app shell
│   └── icon-512.png
├── docs/
│   ├── architecture.md        # this file
│   └── results.md             # benchmark table + chart
├── data/                      # git-ignored, created by scripts
├── models/                    # git-ignored
└── certs/                     # git-ignored
```

`.gitignore` (copy as is):

```gitignore
.env
.venv/
__pycache__/
data/
models/
certs/
*.gguf
*.tar
*.safetensors
*.pem
*.wav
```

`.env.example`:

```bash
FM_TOKEN=                 # leave empty: the server generates one at start-up
FM_LLM_KEY=change-me      # shared secret between FastAPI and the local llama-servers
FM_WHISPER=small.en       # or base.en on a slow laptop
FM_VOICE=Easton           # a Phonon voice name
TAVILY_API_KEY=           # build time only
HF_HUB_OFFLINE=1          # set to 1 at run time so nothing tries to download
```

---

## 5. Step 1: get and prepare the data

### 5.1 The dataset (✅ verified on the dataset page)

| Item | Value |
| --- | --- |
| Hugging Face ID | `bengsoon/volve_daily_drilling_report` |
| Rows | 1.76k daily reports (one row = one report), one config `default`, one split `all`, stored as Parquet |
| Report columns | `docName`, `nameWell`, `nameWellbore`, `name`, `dTimStart`, `dTimEnd`, `versionKind`, `createDate`, `wellAlias`, `wellboreAlias`, `wellboreInfo`, `statusInfo`, `fluid`, `porePressure`, `surveyStation`, `activity`, `lithShowInfo` |
| Activity fields (a list per report) | `comments`, `dTimStart`, `dTimEnd`, `md`, `phase`, `proprietaryCode`, `state`, `stateDetailActivity` |
| Real example | `"MU BAKER WINDOWMASTER WHIPSTOCK + MILLING ASSEMBLY & ASSOCIATED BHA. CONTINUE TIH WITH DP."` → `proprietaryCode: "drilling -- trip"`, `state: "ok"`, `stateDetailActivity: "success"`, `md: "500"` (well 15/9-19 A, July 1997) |
| Expected volume | About 23,400 activity entries (the TADI paper counts 23,447 from 1,759 reports) |
| Numbers | Stored as strings. Volve uses sentinel values such as `-999.99` and `-999.25` for "missing", so convert and drop negatives |
| Licence | The card says CC BY 4.0. The source data is under the **Equinor Open Data Licence** (based on CC BY 4.0, forbids selling the data). Attribute Equinor and the Volve licence partners, don't sell it, and don't commit the data. |

**Why this dataset:** real reports written by real crews; labels already exist in every entry (activity code and state), so no hand-labelling; open licence; the 2016 campaign gives a natural held-out test set.

### 5.2 Install the build environment

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -U pip pip-tools
cat > requirements-build.in <<'EOF'
datasets
pandas
pyarrow
scikit-learn
torch
transformers
peft
tavily-python
python-dotenv
EOF
pip-compile --generate-hashes -o requirements-build.txt requirements-build.in
pip install --require-hashes -r requirements-build.txt
```

### 5.3 `scripts/01_prepare.py`

What it does, in order: download → one row per activity entry → clean → labels → split by wellbore → remove leaks → write files for chDB, baselines and distil.

```python
"""Build every dataset FieldMind needs from the public Volve daily drilling reports.

Run:  python scripts/01_prepare.py
Out:  data/activities.parquet, data/train.csv, data/test.csv, data/labels.json,
      distil/activity/{train,test}.jsonl, distil/problem/{train,test}.jsonl
"""
import json
import pathlib
import re

import pandas as pd
from datasets import load_dataset

DATA = pathlib.Path("data")
DISTIL = pathlib.Path("distil")
TOP_K = 15                 # most common activity codes kept; the rest become "other"
SEEDS_PER_LABEL = 40       # real examples per label given to distil as seeds
DISTIL_TEST_ROWS = 400     # locked test rows uploaded to distil
SEED = 7


def slug(code: str) -> str:
    """'drilling -- trip' -> 'drilling_trip' (single token-friendly label)."""
    return re.sub(r"[^a-z0-9]+", "_", str(code).lower()).strip("_") or "unknown"


def clean_text(t) -> str:
    return re.sub(r"\s+", " ", str(t or "")).strip()


# 1. Download and explode: one row per activity entry -----------------------
ds = load_dataset("bengsoon/volve_daily_drilling_report", split="all")
rows = []
for rep in ds:
    for a in rep["activity"] or []:
        rows.append({
            "doc": rep["docName"],
            "well": rep["nameWell"],
            "wellbore": rep["nameWellbore"],
            "t_start": a.get("dTimStart"),
            "t_end": a.get("dTimEnd"),
            "md_m": a.get("md"),
            "phase": a.get("phase"),
            "code_raw": a.get("proprietaryCode"),
            "state": a.get("state"),
            "state_detail": a.get("stateDetailActivity"),
            "comment": clean_text(a.get("comments")),
        })
df = pd.DataFrame(rows)
print(f"reports={len(ds)} entries={len(df)}  (expect about 23,000 entries)")
print(df["code_raw"].value_counts().head(40).to_string())
print(pd.crosstab(df["state"].fillna("NA"), df["state_detail"].fillna("NA")))

# 2. Clean ------------------------------------------------------------------
df = df[df["comment"].str.len() >= 8].copy()
df["md_m"] = pd.to_numeric(df["md_m"], errors="coerce")
df.loc[df["md_m"] < 0, "md_m"] = None                     # -999.25 style sentinels
ts = pd.to_datetime(df["t_start"], errors="coerce", utc=True)
te = pd.to_datetime(df["t_end"], errors="coerce", utc=True)
df["hours"] = ((te - ts).dt.total_seconds() / 3600).round(2)
df.loc[(df["hours"] < 0) | (df["hours"] > 24), "hours"] = None
df["date"] = df["doc"].str.extract(r"(\d{4})_(\d{2})_(\d{2})$").agg("-".join, axis=1)
df["year"] = pd.to_numeric(df["date"].str[:4], errors="coerce")
df["code_raw"] = df["code_raw"].fillna("unknown")

# Problem label: the crew marked the step as failed, or the detail is not "success".
# CHECK the crosstab printed above; adjust if other non-problem detail values exist.
fail = df["state"].fillna("").str.lower().eq("fail")
detail_bad = ~df["state_detail"].fillna("success").str.lower().isin(["success", ""])
df["problem"] = (fail | detail_bad).map({True: "problem", False: "ok"})
print(df["problem"].value_counts())

# 3. Split by wellbore: wellbores first drilled in 2016 are the test set ----
first_year = df.groupby("wellbore")["year"].min()
test_wb = sorted(first_year[first_year >= 2016].index)
if len(test_wb) < 2:   # safety net: newest ~20% of wellbores
    n = max(2, round(len(first_year) * 0.2))
    test_wb = sorted(first_year.sort_values().index[-n:])
df["split"] = df["wellbore"].isin(test_wb).map({True: "test", False: "train"})
print("test wellbores:", test_wb)

# 4. Remove leaks: identical comments may not appear in both splits ----------
key = df["comment"].str.lower()
test_keys = set(key[df["split"] == "test"])
df = df[(df["split"] == "test") | ~key.isin(test_keys)]
df = df.drop_duplicates(subset=["split", "comment"])

# 5. Activity labels: top K codes from TRAIN only, everything else "other" --
top = df[df["split"] == "train"]["code_raw"].value_counts().head(TOP_K).index
mapping = {c: slug(c) for c in top}
df["label"] = df["code_raw"].map(mapping).fillna("other")
labels = sorted(set(mapping.values())) + ["other"]
print(df.groupby(["split", "label"]).size().unstack(0).to_string())

# 6. Write files --------------------------------------------------------------
DATA.mkdir(exist_ok=True)
df.to_parquet(DATA / "activities.parquet", index=False)
cols = ["comment", "label", "problem", "wellbore", "date"]
df[df["split"] == "train"][cols].to_csv(DATA / "train.csv", index=False)
df[df["split"] == "test"][cols].to_csv(DATA / "test.csv", index=False)
(DATA / "labels.json").write_text(json.dumps(
    {"labels": labels, "code_to_label": mapping}, indent=2))


def to_jsonl(frame: pd.DataFrame, target: str, path: pathlib.Path) -> None:
    with path.open("w") as f:
        for text, ans in zip(frame["comment"], frame[target]):
            f.write(json.dumps({"messages": [
                {"role": "user", "content": text},
                {"role": "assistant", "content": ans}]}) + "\n")


def balanced(frame, target, per_label):
    return (frame.groupby(target, group_keys=False)
                 .apply(lambda g: g.sample(min(len(g), per_label), random_state=SEED)))


train, test = df[df["split"] == "train"], df[df["split"] == "test"]
for task, target, per in [("activity", "label", SEEDS_PER_LABEL), ("problem", "problem", 100)]:
    out = DISTIL / task
    out.mkdir(parents=True, exist_ok=True)
    to_jsonl(balanced(train, target, per), target, out / "train.jsonl")
    to_jsonl(test.sample(min(len(test), DISTIL_TEST_ROWS), random_state=SEED), target, out / "test.jsonl")
print("done")
```

**Why each choice:**

| Choice | Why |
| --- | --- |
| Split by wellbore, newest campaign as test | Entries from the same well repeat phrases. A random split would leak and inflate every score. Matches the 2016 test split already used by `bengsoon/volve_alpaca`. |
| Top 15 codes + `other` | Rare codes have too few examples to score fairly. Macro-F1 still weights each kept code equally. |
| Labels chosen from train only | Using test data to choose labels is a leak. |
| ~40 seeds per label, not all ~18,000 rows | distil labs is built to grow a small, clean seed set with a teacher model. Fewer seeds also make the "small data in, strong model out" story clearer. If the first run underperforms, raise `SEEDS_PER_LABEL` to 150. |
| 400 locked test rows to distil | The docs suggest "a few hundred" test rows. We score the full test set ourselves in section 13. |
| `problem` from `state` and `stateDetailActivity` | These are the crew's own flags. Check the printed crosstab before training. |

**Check after running:** entries ≈ 23k; at least 2 test wellbores; every label has at least ~20 test rows (otherwise lower `TOP_K`); `problem` is a minority class (if it's below ~3% of rows, also report precision and recall, not just F1).

### 5.4 `scripts/00_glossary_tavily.py` (build time, Tavily partner)

Daily reports are full of abbreviations (POOH, RIH, TIH, BHA, MU, LOT, FIT, WOW, BOP). The glossary is used in three places: the label definitions in `job_description.json`, the Whisper vocabulary hint, and the answer prompt so Gemma can expand them. Tavily finds the public definitions; a human checks them; the checked JSON is committed. **Tavily never runs at run time.**

```python
"""Build time only: collect public definitions of drilling abbreviations.
Output is reviewed by hand and saved as data/glossary.json (then copied to server/)."""
import json
import os

from dotenv import load_dotenv
from tavily import TavilyClient

load_dotenv()
client = TavilyClient(api_key=os.environ["TAVILY_API_KEY"])
TERMS = ["POOH", "RIH", "TIH", "BHA", "MU", "LD", "LOT", "FIT", "WOW", "BOP",
         "overpull", "lost circulation", "kick", "stuck pipe", "bottoms up"]
out = {}
for term in TERMS:
    res = client.search(f'"{term}" meaning drilling daily report abbreviation', max_results=3)
    out[term] = [{"title": r["title"], "url": r["url"], "snippet": r["content"][:400]}
                 for r in res["results"]]
json.dump(out, open("data/glossary_raw.json", "w"), indent=2)
print("Now write data/glossary.json as {term: short definition} by hand from glossary_raw.json")
```

About 15 searches, well inside the free 1,000 monthly credits.

---

## 6. Step 2: baselines (run these first)

Run the cheap baselines **before** training, because they decide the story. If TF-IDF already scores ~0.95 macro-F1 on activity codes, make problem detection the headline.

`scripts/02_baselines.py`:

```python
"""Keyword rules and TF-IDF + logistic regression on the wellbore-held-out test set."""
import json
import re

import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, f1_score
from sklearn.pipeline import make_pipeline

train = pd.read_csv("data/train.csv")
test = pd.read_csv("data/test.csv")
results = {}

# Keyword rules for problems (the heuristic approach used in prior Volve work)
PROBLEM_WORDS = re.compile(
    r"overpull|stuck|pack.?off|losses|lost circ|kick|influx|gain|fail|broke|leak|"
    r"repair|wait on|w\.o\.|fish|twist.?off|washout|tight", re.I)
kw = test["comment"].map(lambda t: "problem" if PROBLEM_WORDS.search(t) else "ok")
results["keyword_problem_f1"] = f1_score(test["problem"], kw, pos_label="problem")

# Majority class for activity (floor)
majority = train["label"].mode()[0]
results["majority_activity_macro_f1"] = f1_score(
    test["label"], [majority] * len(test), average="macro")

# TF-IDF + logistic regression, trained on ALL training entries
for target in ["label", "problem"]:
    clf = make_pipeline(
        TfidfVectorizer(ngram_range=(1, 2), min_df=2, sublinear_tf=True),
        LogisticRegression(max_iter=2000, class_weight="balanced"))
    clf.fit(train["comment"], train[target])
    pred = clf.predict(test["comment"])
    results[f"tfidf_{target}_acc"] = accuracy_score(test[target], pred)
    results[f"tfidf_{target}_macro_f1"] = f1_score(test[target], pred, average="macro")
    if target == "problem":
        results["tfidf_problem_f1"] = f1_score(test[target], pred, pos_label="problem")

print(json.dumps(results, indent=2))
json.dump(results, open("data/baselines.json", "w"), indent=2)
```

---

## 7. Step 3: train the classifiers with distil labs

> ⚠️ **The distil labs platform changed in 2026.** Older guides use `task: classification`, CSV files and `distil model ...` commands; **those are rejected now.** What follows is from the current docs. Also read the hackathon's own distil instructions (they may give credits or a shortcut) and run `distil update` first.

### 7.1 Install and log in ✅

```bash
curl -fsSL https://cli-assets.distillabs.ai/install.sh | sh
distil --version
distil signup        # new account (or: distil auth  for an existing one)
distil whoami
```

### 7.2 What distil needs (✅ current format)

Classification is a **question-answering** task whose answer is one label. Each training directory holds:

| File | Required | Content |
| --- | --- | --- |
| `config.yaml` | yes | task, student, teacher, generation settings |
| `job_description.json` | yes | `task_description`: what to do, **every label with a definition**, and "Answer with the label only." This is the only place the teacher and student read labels from. Optional: `synthetic_data_generation_instructions`, `llm_as_a_judge_instructions` |
| `train.jsonl` | optional (we give seeds) | one row per line: `{"messages":[{"role":"user","content":"<log entry>"},{"role":"assistant","content":"<label>"}]}` |
| `test.jsonl` | optional (we give 400) | same format, locked; no row may equal a train row |

Our script in 5.3 already writes the JSONL files in this format.

### 7.3 `distil/activity/job_description.json`

Write the definitions from the glossary and the code names. Keep one line per label. Template (replace the label names with the ones in `data/labels.json`):

```json
{
  "task_description": "You read one free-text activity entry from an offshore daily drilling report (North Sea, Equinor Volve field). Classify the operation it describes into exactly one label.\n\nLabels:\n- drilling_drill: making new hole with the bit (drilling ahead, rotating, sliding).\n- drilling_trip: running pipe or tools into the hole (RIH, TIH) or pulling out (POOH), making up or laying down the BHA.\n- drilling_circulating_conditioning: circulating, bottoms up, conditioning mud.\n- ... one line per label from data/labels.json ...\n- other: any operation that does not fit the labels above.\n\nCommon abbreviations: POOH = pull out of hole, RIH/TIH = run/trip in hole, BHA = bottom hole assembly, MU = make up, LD = lay down, DP = drill pipe, WOW = waiting on weather.\n\nAnswer with the label only.",
  "synthetic_data_generation_instructions": "Write realistic single activity entries as a North Sea drilling supervisor would type them: terse, abbreviations, depths in metres (e.g. 2840 m MD), tonnes for overpull, often upper case, one to three sentences.",
  "llm_as_a_judge_instructions": "Accept only the exact label string."
}
```

`distil/problem/job_description.json` is the same with two labels:

```json
{
  "task_description": "You read one free-text activity entry from an offshore daily drilling report. Decide whether the entry describes a problem: equipment failure, stuck or tight pipe, overpull, losses, kick or influx, leak, repair, fishing, unplanned waiting, or any step that did not succeed. Otherwise it is ok.\n\nLabels:\n- problem: something went wrong or caused unplanned time.\n- ok: normal planned operation.\n\nAnswer with the label only.",
  "synthetic_data_generation_instructions": "Write realistic single activity entries as a North Sea drilling supervisor would type them, including subtle problems mentioned in passing.",
  "llm_as_a_judge_instructions": "Accept only the exact label string."
}
```

### 7.4 `config.yaml` (✅ keys from the config reference)

```yaml
base:
  task: question-answering          # classification = QA with a label as the answer
  student_model_name: Qwen3-0.6B    # in the supported list; converts cleanly to GGUF
  teacher_model_name: openai.gpt-oss-120b
tuning:
  num_train_epochs: 4
  lora_r: 64
synthgen:
  train_generation_target: 10000
  mutators:
    - name: label
      description: which label the activity entry has
      values:
        - "an activity entry whose correct label is drilling_drill"
        - "an activity entry whose correct label is drilling_trip"
        # ... one line per label in data/labels.json, including other
evaluation:
  llm_as_a_judge_model_name: openai.gpt-oss-120b
```

For the problem model, the mutator values are `"an activity entry whose correct label is problem"` and `"... ok"`.

**Why these choices:**

| Setting | Why |
| --- | --- |
| `Qwen3-0.6B` | Tiny (≈0.8 GB at Q8), fast on CPU, and llama.cpp supports Qwen3 conversion. Backup student: `Llama-3.2-1B-Instruct` (needs a Hugging Face token because Llama is gated). Newer `Qwen3.5-0.8B` is also listed, but llama.cpp support for converting it is unverified, so don't use it this weekend. |
| `openai.gpt-oss-120b` teacher | An open-weight teacher allowed for distillation. Its teacher evaluation also gives us the "big cloud model" score for the chart. Proprietary models (Claude, GPT-5, Gemini) are allowed for teacher evaluation only. |
| Label mutator | Spreads synthetic examples evenly over labels, so rare problem codes get enough data. ⚠️ To follow the real label mix instead, the docs say to set `target_distribution: match_seed`; check the "Classifying into labels" page for exactly where that key goes. Even spread is the better default for macro-F1. |
| Default 10,000 synthetic rows | Default. Use `--dry-run` (below) to see the price first; drop to 3,000 if credits are tight. |

### 7.5 Run it ✅

```bash
# For each of distil/activity and distil/problem:
distil dataset create --data distil/activity --output json          # → dataset id
distil teacher-evaluation create-from-dataset --dry-run <dataset-id> # price only
distil teacher-evaluation create-from-dataset <dataset-id>
distil teacher-evaluation status <teacher-eval-id>
distil teacher-evaluation metrics <teacher-eval-id>                  # teacher score on our 400 test rows

distil slm create-from-dataset --dry-run <dataset-id>
distil slm create-from-dataset <dataset-id> --output json           # → slm id; generates data + trains
distil slm status <slm-id>                                           # wait for JOB_SUCCESS
distil slm logs <slm-id>
distil slm metrics <slm-id>                                          # student vs base vs teacher
distil slm download-predictions <slm-id>                             # per-row predictions (keep for 8.5)
distil slm download --destination ./models/activity <slm-id>
cd models/activity && tar -xf model.tar && cd -
```

The distil onboarding guide also shows an explicit generation step (`distil dataset generate-synthetic-data-train --output json <dataset-id>`, then train on the new dataset id). By default `should_expand_dataset: auto` lets `slm create-from-dataset` do it; if the docs or the hackathon guide say otherwise on Saturday, use the explicit step.

**Gate:** the docs treat teacher accuracy above ~85% as a sign the task is well defined. If the teacher scores lower, the label definitions are unclear: merge confusing labels, sharpen definitions, and re-run the teacher evaluation before training.

Run status checks in a loop in a second terminal, not by hand: `watch -n 30 distil slm status <slm-id>`.

**What you get** (✅ local deployment page): `models/activity/config.yaml`, and from the tarball `model-adapter/` (the LoRA adapter, which is "the trained model"), `model_client.py` (the exact system prompt, sampling settings and thinking setting used in training) and `README.md`. Base weights are not included.

---

## 8. Step 4: run the trained model offline on the laptop

distil's documented local server is **vLLM**, which needs an NVIDIA GPU. ✅ "Ollama is not supported."

- **If a team laptop has an NVIDIA GPU:** use the documented route and skip to 8.4:
  `vllm serve Qwen/Qwen3-0.6B --served-model-name base --enable-lora --lora-modules model=./models/activity/model-adapter --max-lora-rank 64 --api-key EMPTY` (add the Qwen family flags from the local deployment page).
- **On a Mac or CPU laptop (the expected case):** merge the LoRA into the base model and run it with llama.cpp. This uses standard, documented open-source tools (PEFT and llama.cpp), but it is **our** route, not distil's, so section 8.5 proves it gives the same answers.

### 8.1 Install llama.cpp ✅

```bash
# macOS
brew install llama.cpp                      # gives llama-server, llama-quantize, llama-cli
# Linux
git clone https://github.com/ggml-org/llama.cpp && cd llama.cpp
cmake -B build && cmake --build build --config Release -j && cd ..
# (binaries are in llama.cpp/build/bin)

# Both: the converter script lives in the repo
git clone https://github.com/ggml-org/llama.cpp llama.cpp-src 2>/dev/null || true
pip install -r llama.cpp-src/requirements/requirements-convert_hf_to_gguf.txt
```

### 8.2 `scripts/03_merge_lora.py`

```python
"""Merge a distil LoRA adapter into its base model so llama.cpp can convert it.
Usage: python scripts/03_merge_lora.py models/activity/model-adapter models/activity/merged
"""
import sys

import torch
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer

BASE = "Qwen/Qwen3-0.6B"          # must match student_model_name
adapter, out = sys.argv[1], sys.argv[2]

base = AutoModelForCausalLM.from_pretrained(BASE, torch_dtype=torch.bfloat16)
merged = PeftModel.from_pretrained(base, adapter).merge_and_unload()
merged.save_pretrained(out, safe_serialization=True)
AutoTokenizer.from_pretrained(BASE).save_pretrained(out)
print("merged →", out)
```

⚠️ If `adapter_config.json` inside `model-adapter/` names a different `base_model_name_or_path`, use that value for `BASE`.

### 8.3 Convert and quantise

```bash
for T in activity problem; do
  python scripts/03_merge_lora.py models/$T/model-adapter models/$T/merged
  python llama.cpp-src/convert_hf_to_gguf.py models/$T/merged \
         --outfile models/fm-$T-f16.gguf --outtype f16
  llama-quantize models/fm-$T-f16.gguf models/fm-$T-q8_0.gguf Q8_0
done
```

**Why Q8_0 and not Q4:** a 0.6B model loses noticeably more accuracy at 4 bits than a big one does, and at ~0.8 GB it's already small. Measure both if you have time; ship whichever keeps parity in 8.5.

Also download the **base** model in the same format for the fair comparison (✅ `ggml-org/Qwen3-0.6B-GGUF` has Q8_0 at 805 MB):

```bash
pip install -U huggingface_hub
hf download ggml-org/Qwen3-0.6B-GGUF --include "*Q8_0*" --local-dir models/
```

### 8.4 Start the servers (all bound to localhost)

```bash
source .env
llama-server -m models/fm-activity-q8_0.gguf --host 127.0.0.1 --port 8081 -c 2048 --jinja --api-key "$FM_LLM_KEY"
llama-server -m models/fm-problem-q8_0.gguf  --host 127.0.0.1 --port 8082 -c 2048 --jinja --api-key "$FM_LLM_KEY"
llama-server -m models/gemma-3-4b-it-Q4_K_M.gguf --host 127.0.0.1 --port 8083 -c 8192 --jinja --api-key "$FM_LLM_KEY"
# eval only:
llama-server -m models/Qwen3-0.6B-Q8_0.gguf --host 127.0.0.1 --port 8084 -c 2048 --jinja --api-key "$FM_LLM_KEY"
```

`llama-server` exposes an OpenAI-style `/v1/chat/completions`, a `/health` endpoint, `--api-key`, and per-request `grammar` / `json_schema` constraints ✅. Exact model file names: check with `ls models/` after download.

**Constrained output:** each request to a classifier sends a GBNF grammar that only allows the label strings, so the model can never return anything else. Example for the problem model: `root ::= "problem" | "ok"`.

**The prompt must match training.** Open `models/activity/model_client.py`, find `DEFAULT_CONVERSATION` (the system prompt the model was trained with) and the sampling and thinking settings. Copy them into `server/prompts.py`:

```python
# server/prompts.py: copied verbatim from models/<task>/model_client.py
ACTIVITY_SYSTEM = """<paste the system message from DEFAULT_CONVERSATION>"""
PROBLEM_SYSTEM = """<paste>"""
THINKING = False      # set to whatever model_client.py uses
TEMPERATURE = 0.0     # classification: greedy, unless the client says otherwise
```

Qwen3 has a "thinking" mode. If `model_client.py` disables it, send `"chat_template_kwargs": {"enable_thinking": false}` (needs `--jinja`), which is what the code in section 11 does.

### 8.5 Parity check (do not skip)

Our GGUF must answer like distil's own evaluation. `distil slm download-predictions <slm-id>` gives distil's per-row predictions on the 400 test rows. Run the same rows through `llama-server` (the eval script in section 13 has a `--parity` flag) and require **at least 97% identical labels**. If it's lower: check the system prompt, the thinking flag, then try F16 instead of Q8_0. If it is still low and you have a GPU, use vLLM. Report the parity number in the README; it's a strong "technical execution" point.

---

## 9. Step 5: the other offline models

| Job | Model | Licence | Size | Install |
| --- | --- | --- | --- | --- |
| Answer writer | Gemma 3 4B instruct, `ggml-org/gemma-3-4b-it-GGUF`, Q4_K_M | Gemma terms of use | 2.49 GB ✅ | `hf download ggml-org/gemma-3-4b-it-GGUF --include "*Q4_K_M*" --local-dir models/` |
| Speech to text | faster-whisper `small.en` (CPU, int8) | MIT ✅ | ~0.5 GB | `pip install faster-whisper` (bundles FFmpeg through PyAV, so no system FFmpeg) ✅ |
| Text to speech | **Gradium Phonon** `gradium/phonon-31m-en`, q8 | Apache 2.0 ✅ | 64.5 MB ✅ | `pip install ptts` ✅ |

**Why these:**

- **Gemma 3 4B** answers only from retrieved entries, so it needs reading skill, not drilling knowledge. It scored 71.3% on FormationEval versus 57.6% for Llama 3.2 3B. If it's too slow on your laptop (measure: answer in under ~6 s), switch to Gemma 3 1B.
- **faster-whisper** runs well on CPU with int8 and decodes the phone's WebM/Opus (Chrome) and MP4/AAC (Safari) uploads directly. Use `base.en` on a slow laptop. Gradium's own speech-to-text is a cloud API, so it's not used.
- **Phonon 31m-en** is the English, Apache-licensed Phonon model (the 40m multilingual one is CC BY-NC). It starts speaking in ~28 ms and has ~100 voices.

### Pre-download everything, then go offline

```bash
python - <<'EOF'
from faster_whisper import WhisperModel
WhisperModel("small.en", device="cpu", compute_type="int8")   # caches the model
EOF
ptts --lang en --quant q8 --voice Easton "FieldMind is ready." -o /tmp/test.wav  # caches Phonon
# then set HF_HUB_OFFLINE=1 in .env and re-run both commands with Wi-Fi off to prove it
```

⚠️ The `ptts` command line above is from Gradium's docs (`uvx ptts ...`). The Python API (`ptts.TTS("hf://gradium/phonon-31m-en", lang="en", quant="q8")` then `tts.save(...)`) exists, but check its exact arguments with `python -c "import ptts, inspect; print(inspect.signature(ptts.TTS.save))"`. The server below calls the command line because that form is verified. Pick a voice from `gradium/phonon-voices` by listening to three; a calm, clear voice suits a safety tool.

---

## 10. Step 6: the database (ClickHouse chDB)

chDB is ClickHouse running inside the Python process: no server, no network port, data in a local folder. ✅ macOS and Linux only.

**Why chDB, not SQLite:** the dashboard questions are analytics ("hours lost per problem type per wellbore", "problems per 100 m drilled"), which is what ClickHouse is built for, and it reads our Parquet file directly.

### 10.1 Schema and load: `scripts/05_load_chdb.py`

```python
"""Load data/activities.parquet into a local chDB database (data/fieldmind.chdb)."""
import pathlib

from chdb import session

DB_PATH = "data/fieldmind.chdb"
PARQUET = pathlib.Path("data/activities.parquet").resolve()   # path we control

s = session.Session(DB_PATH)
s.query("CREATE DATABASE IF NOT EXISTS fm")
s.query("DROP TABLE IF EXISTS fm.activity")
s.query("""
CREATE TABLE fm.activity (
    id          UInt64,
    doc         String,
    well        String,
    wellbore    LowCardinality(String),
    date        Date32,
    md_m        Nullable(Float64),
    hours       Nullable(Float64),
    code_raw    LowCardinality(String),
    label       LowCardinality(String),
    problem     LowCardinality(String),
    split       LowCardinality(String),
    source      LowCardinality(String) DEFAULT 'volve',
    comment     String
) ENGINE = MergeTree ORDER BY (wellbore, date, id)
""")
s.query(f"""
INSERT INTO fm.activity
SELECT rowNumberInAllBlocks() + 1, doc, well, wellbore, toDate32OrNull(date), md_m, hours,
       code_raw, label, problem, split, 'volve', comment
FROM file('{PARQUET}', Parquet)
""")
print(s.query("SELECT split, count() FROM fm.activity GROUP BY split", "CSV"))
```

### 10.2 Queries the app uses

```sql
-- Dashboard: hours lost to problems, per wellbore and label
SELECT wellbore, label, round(sum(hours), 1) AS problem_hours, count() AS entries
FROM fm.activity WHERE problem = 'problem'
GROUP BY wellbore, label ORDER BY problem_hours DESC LIMIT 20;

-- Timeline for one wellbore (wellbore comes from an allow-list, never from free text)
SELECT date, md_m, label, problem, comment
FROM fm.activity WHERE wellbore = '{wb}' AND problem = 'problem' ORDER BY date;
```

**Injection rule (also an Aikido point):** user free text never goes into SQL. Filters such as `wellbore` and `label` are accepted only if they're in an allow-list read from the database at start-up. New entries are written to a temporary JSON file that the server creates, and inserted with `INSERT ... SELECT ... FROM file(<server path>, JSONEachRow)`. Text search happens in Python (section 11), not in SQL.

---

## 11. Step 7: the backend API

### 11.1 Runtime dependencies

```bash
cat > requirements.in <<'EOF'
fastapi
uvicorn[standard]
python-multipart
httpx
faster-whisper
ptts
chdb
pandas
pyarrow
scikit-learn
qrcode
python-dotenv
EOF
pip-compile --generate-hashes -o requirements.txt requirements.in
pip install --require-hashes -r requirements.txt
```

### 11.2 Endpoints

| Method | Path | Body | Returns | Notes |
| --- | --- | --- | --- | --- |
| GET | `/api/health` | — | status of each local model server | no token needed, no data |
| POST | `/api/stt` | multipart `audio` (≤ 5 MB) | `{text}` | faster-whisper |
| POST | `/api/classify` | `{text, wellbore?, md_m?, save?}` | `{label, problem, similar:[...], ms}` | both distil models in parallel |
| POST | `/api/ask` | `{question, wellbore?}` | `{answer, sources:[...], ms}` | retrieval + Gemma |
| POST | `/api/tts` | `{text}` (≤ 600 chars) | `audio/wav` | Phonon |
| GET | `/api/stats` | — | problem hours by wellbore and label | chDB |
| GET | `/api/wellbores` | — | allow-list | chDB |
| GET | `/` | — | the PWA | static files |

All `/api/*` routes except `/api/health` require `Authorization: Bearer <token>`.

### 11.3 `server/settings.py`

```python
import os
import pathlib
import secrets

from dotenv import load_dotenv

load_dotenv()
ROOT = pathlib.Path(__file__).resolve().parent.parent
TOKEN = os.environ.get("FM_TOKEN") or secrets.token_urlsafe(24)
LLM_KEY = os.environ.get("FM_LLM_KEY", "")
ACTIVITY_URL = "http://127.0.0.1:8081/v1/chat/completions"
PROBLEM_URL = "http://127.0.0.1:8082/v1/chat/completions"
ANSWER_URL = "http://127.0.0.1:8083/v1/chat/completions"
DB_PATH = str(ROOT / "data" / "fieldmind.chdb")
LABELS = __import__("json").loads((ROOT / "data" / "labels.json").read_text())["labels"]
WHISPER = os.environ.get("FM_WHISPER", "small.en")
VOICE = os.environ.get("FM_VOICE", "Easton")
GLOSSARY_FILE = ROOT / "server" / "glossary.json"
MAX_AUDIO_BYTES = 5 * 1024 * 1024
```

### 11.4 `server/llm.py`

```python
import httpx

from . import prompts, settings

_client = httpx.AsyncClient(timeout=60, headers={"Authorization": f"Bearer {settings.LLM_KEY}"})


def _grammar(labels):
    return "root ::= " + " | ".join(f'"{l}"' for l in labels)


async def _chat(url, messages, **extra):
    body = {"messages": messages, "temperature": prompts.TEMPERATURE,
            "chat_template_kwargs": {"enable_thinking": prompts.THINKING}, **extra}
    r = await _client.post(url, json=body)
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"].strip()


async def classify_activity(text: str) -> str:
    return await _chat(settings.ACTIVITY_URL,
                       [{"role": "system", "content": prompts.ACTIVITY_SYSTEM},
                        {"role": "user", "content": text}],
                       max_tokens=12, grammar=_grammar(settings.LABELS))


async def classify_problem(text: str) -> str:
    return await _chat(settings.PROBLEM_URL,
                       [{"role": "system", "content": prompts.PROBLEM_SYSTEM},
                        {"role": "user", "content": text}],
                       max_tokens=4, grammar=_grammar(["problem", "ok"]))


ANSWER_SYSTEM = (
    "You help drilling engineers learn from past daily drilling reports. "
    "Answer ONLY from the numbered report entries given. Cite entries like [2]. "
    "If the entries do not answer the question, say so. "
    "Answer in at most 4 short sentences that sound natural when read aloud. "
    "Expand abbreviations using this glossary: {glossary}")


async def answer(question: str, entries: list[dict], glossary: str) -> str:
    context = "\n".join(
        f"[{i}] {e['date']} {e['wellbore']} {e.get('md_m') or ''} m: {e['comment']}"
        for i, e in enumerate(entries, 1))
    return await _chat(settings.ANSWER_URL,
                       [{"role": "system", "content": ANSWER_SYSTEM.format(glossary=glossary)},
                        {"role": "user", "content": f"Entries:\n{context}\n\nQuestion: {question}"}],
                       max_tokens=220, temperature=0.2,
                       chat_template_kwargs={})   # Gemma has no thinking switch
```

### 11.5 `server/speech.py`

```python
import subprocess
import tempfile

from faster_whisper import WhisperModel

from . import settings

_whisper = WhisperModel(settings.WHISPER, device="cpu", compute_type="int8")
HOTWORDS = "POOH RIH TIH BHA overpull circulate bottoms up losses kick casing cement"


def transcribe(path: str) -> str:
    segments, _info = _whisper.transcribe(path, beam_size=1, vad_filter=True,
                                          language="en", initial_prompt=HOTWORDS)
    return " ".join(s.text.strip() for s in segments)   # segments is a generator


def speak(text: str) -> str:
    """Synthesise with Gradium Phonon on-device. Returns a temp WAV path."""
    out = tempfile.NamedTemporaryFile(suffix=".wav", delete=False).name
    subprocess.run(["ptts", "--lang", "en", "--quant", "q8", "--voice", settings.VOICE,
                    text, "-o", out],
                   check=True, timeout=60, capture_output=True)   # list args: no shell
    return out
```

If the Python API of `ptts` works on your machine (section 9), keep a `TTS` object loaded once instead of starting a process per answer; it saves model-loading time.

### 11.6 `server/store.py` (chDB + retrieval)

```python
import json
import tempfile
import threading

import pandas as pd
from chdb import session
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import linear_kernel

from . import settings

_lock = threading.Lock()                     # one chDB session, serialised access
_s = session.Session(settings.DB_PATH)


def q(sql: str) -> pd.DataFrame:
    with _lock:
        return _s.query(sql, "DataFrame")


_rows = q("SELECT id, date, wellbore, md_m, label, problem, comment FROM fm.activity")
_rows["date"] = _rows["date"].astype(str)
WELLBORES = set(_rows["wellbore"])
_vec = TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True, min_df=1)
_X = _vec.fit_transform(_rows["comment"])


def similar(text: str, k: int = 8, wellbore: str | None = None, problems_only=False) -> list[dict]:
    scores = linear_kernel(_vec.transform([text]), _X).ravel()
    df = _rows.assign(score=scores)
    if wellbore in WELLBORES:
        df = df[df["wellbore"] == wellbore]
    if problems_only:
        df = df[df["problem"] == "problem"]
    top = df.nlargest(k, "score")
    return top[top["score"] > 0].drop(columns="score").to_dict("records")


def stats() -> list[dict]:
    return q("""SELECT wellbore, label, round(sum(hours), 1) AS problem_hours, count() AS n
                FROM fm.activity WHERE problem = 'problem'
                GROUP BY wellbore, label ORDER BY problem_hours DESC LIMIT 20""").to_dict("records")


def insert(entry: dict) -> None:
    """Insert a new field entry without putting user text in SQL."""
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        f.write(json.dumps(entry) + "\n")
        path = f.name                       # server-generated path, safe to interpolate
    q(f"""INSERT INTO fm.activity (id, doc, well, wellbore, date, md_m, hours, code_raw,
                                   label, problem, split, source, comment)
          SELECT id, '', '', wellbore, today(), md_m, NULL, '', label, problem, 'live', 'field', comment
          FROM file('{path}', JSONEachRow)""")
```

The TF-IDF index covers all ~23k entries in memory (a few MB). New entries are searchable after a restart; that's fine for a demo. **Stretch:** swap TF-IDF for a small local embedding model.

### 11.7 `server/app.py`

```python
import asyncio
import json
import os
import socket
import tempfile
import time

import qrcode
from fastapi import Depends, FastAPI, File, Header, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

from . import llm, settings, speech, store

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)   # no public API docs
GLOSSARY = json.dumps(json.loads(settings.GLOSSARY_FILE.read_text()))[:1500]


def auth(authorization: str = Header(default="")):
    import secrets
    if not secrets.compare_digest(authorization, f"Bearer {settings.TOKEN}"):
        raise HTTPException(status_code=401)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers["Content-Security-Policy"] = (
        "default-src 'self'; media-src 'self' blob:; img-src 'self' data:; "
        "connect-src 'self'; frame-ancestors 'none'")
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["Permissions-Policy"] = "microphone=(self), camera=(), geolocation=()"
    return resp


class ClassifyIn(BaseModel):
    text: str = Field(min_length=3, max_length=1000)
    wellbore: str | None = Field(default=None, max_length=40)
    md_m: float | None = Field(default=None, ge=0, le=15000)
    save: bool = False


class AskIn(BaseModel):
    question: str = Field(min_length=3, max_length=500)
    wellbore: str | None = Field(default=None, max_length=40)


class TTSIn(BaseModel):
    text: str = Field(min_length=1, max_length=600)


@app.get("/api/health")
async def health():
    return {"ok": True}


@app.post("/api/stt", dependencies=[Depends(auth)])
async def stt(audio: UploadFile = File(...)):
    data = await audio.read(settings.MAX_AUDIO_BYTES + 1)
    if len(data) > settings.MAX_AUDIO_BYTES:
        raise HTTPException(413, "audio too large")
    with tempfile.NamedTemporaryFile(suffix=".audio", delete=False) as f:
        f.write(data)
    try:
        text = await asyncio.to_thread(speech.transcribe, f.name)
    finally:
        os.unlink(f.name)
    return {"text": text}


@app.post("/api/classify", dependencies=[Depends(auth)])
async def classify(body: ClassifyIn):
    t0 = time.perf_counter()
    label, problem = await asyncio.gather(llm.classify_activity(body.text),
                                          llm.classify_problem(body.text))
    ms = round((time.perf_counter() - t0) * 1000)
    similar = store.similar(body.text, k=3, problems_only=(problem == "problem"))
    if body.save and body.wellbore in store.WELLBORES:
        store.insert({"id": time.time_ns(), "wellbore": body.wellbore, "md_m": body.md_m,
                      "label": label, "problem": problem, "comment": body.text})
    return {"label": label, "problem": problem, "similar": similar, "ms": ms}


@app.post("/api/ask", dependencies=[Depends(auth)])
async def ask(body: AskIn):
    t0 = time.perf_counter()
    entries = store.similar(body.question, k=8, wellbore=body.wellbore)
    if not entries:
        return {"answer": "I found nothing in the reports about that.", "sources": [], "ms": 0}
    text = await llm.answer(body.question, entries, GLOSSARY)
    return {"answer": text, "sources": entries, "ms": round((time.perf_counter() - t0) * 1000)}


@app.post("/api/tts", dependencies=[Depends(auth)])
async def tts(body: TTSIn):
    path = await asyncio.to_thread(speech.speak, body.text)
    return FileResponse(path, media_type="audio/wav", background=BackgroundTask(os.unlink, path))


@app.get("/api/stats", dependencies=[Depends(auth)])
async def stats():
    return store.stats()


@app.get("/api/wellbores", dependencies=[Depends(auth)])
async def wellbores():
    return sorted(store.WELLBORES)


app.mount("/", StaticFiles(directory=str(settings.ROOT / "web"), html=True), name="web")


def pairing_banner(host_ip: str, port: int = 8443):
    url = f"https://{host_ip}:{port}/#t={settings.TOKEN}"
    qr = qrcode.QRCode()
    qr.add_data(url)
    qr.print_ascii(invert=True)
    print("Scan to pair:", url)


@app.on_event("startup")
async def _banner():
    ip = os.environ.get("FM_HOST_IP") or socket.gethostbyname(socket.gethostname())
    pairing_banner(ip)
```

### 11.8 Run the server

```bash
source .venv/bin/activate && set -a && source .env && set +a
export FM_HOST_IP=192.168.8.10
uvicorn server.app:app --host 0.0.0.0 --port 8443 \
        --ssl-keyfile certs/key.pem --ssl-certfile certs/cert.pem --workers 1
```

A QR code appears in the terminal. Scan it with the phone camera: it opens the app with the pairing token in the URL fragment (`#t=...`). The fragment is never sent over the network; the page saves it and removes it from the address bar. Only paired devices can call the API, and the token changes on every restart unless `FM_TOKEN` is set.

`--workers 1` matters: chDB and the models are loaded once in one process.

---

## 12. Step 8: the phone app (PWA)

Three tabs: **Log** (speak or type an entry → label, problem badge, similar past cases), **Ask** (speak a question → answer, sources, audio), **Dashboard** (problem hours by wellbore from chDB). Plain HTML and JavaScript, no build step, no external CDN (an external CDN would break offline use and the CSP).

### 12.1 `web/index.html`

```html
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
  <meta name="theme-color" content="#0f1a24">
  <link rel="manifest" href="/manifest.webmanifest">
  <link rel="apple-touch-icon" href="/icon-512.png">
  <link rel="stylesheet" href="/style.css">
  <title>FieldMind</title>
</head>
<body>
  <header><h1>FieldMind</h1><span id="net">offline edge</span></header>
  <nav><button data-tab="log" class="on">Log</button><button data-tab="ask">Ask</button><button data-tab="dash">Dashboard</button></nav>

  <section id="log">
    <select id="wellbore"></select>
    <textarea id="entry" rows="4" placeholder="e.g. Overpull 25 t at 2840 m, worked pipe free"></textarea>
    <div class="row"><button id="logMic">🎙 Hold to speak</button><button id="logGo">Classify</button></div>
    <div id="logOut"></div>
  </section>

  <section id="ask" hidden>
    <textarea id="question" rows="3" placeholder="When did we lose circulation, and what fixed it?"></textarea>
    <div class="row"><button id="askMic">🎙 Hold to speak</button><button id="askGo">Ask</button></div>
    <div id="askOut"></div>
    <audio id="player" controls hidden></audio>
  </section>

  <section id="dash" hidden><div id="dashOut"></div></section>
  <script src="/app.js"></script>
</body>
</html>
```

### 12.2 `web/app.js`

```javascript
// Pairing: token arrives once in the URL fragment, then lives in localStorage.
const frag = new URLSearchParams(location.hash.slice(1));
if (frag.get("t")) {
  localStorage.setItem("fm_token", frag.get("t"));
  history.replaceState(null, "", location.pathname);
}
const TOKEN = localStorage.getItem("fm_token");
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

async function api(path, opts = {}) {
  opts.headers = { ...(opts.headers || {}), Authorization: `Bearer ${TOKEN}` };
  const r = await fetch(path, opts);
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`);
  return r;
}
const postJSON = (p, body) => api(p, { method: "POST",
  headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

// Tabs
document.querySelectorAll("nav button").forEach((b) => b.onclick = () => {
  document.querySelectorAll("nav button").forEach((x) => x.classList.toggle("on", x === b));
  document.querySelectorAll("section").forEach((s) => s.hidden = s.id !== b.dataset.tab);
  if (b.dataset.tab === "dash") loadDash();
});

// Push-to-talk recording (needs HTTPS or localhost)
let rec, chunks = [];
async function startRec() {
  const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
  const type = MediaRecorder.isTypeSupported("audio/webm") ? "audio/webm" : "audio/mp4";
  rec = new MediaRecorder(stream, { mimeType: type });
  chunks = [];
  rec.ondataavailable = (e) => chunks.push(e.data);
  rec.start();
}
function stopRec() {
  return new Promise((resolve) => {
    rec.onstop = () => {
      rec.stream.getTracks().forEach((t) => t.stop());
      resolve(new Blob(chunks, { type: rec.mimeType }));
    };
    rec.stop();
  });
}
function bindMic(btn, target) {
  const down = async (e) => { e.preventDefault(); btn.textContent = "● Recording…"; await startRec(); };
  const up = async (e) => {
    e.preventDefault(); if (!rec) return;
    btn.textContent = "… Transcribing";
    const blob = await stopRec(); rec = null;
    const fd = new FormData();
    fd.append("audio", blob, blob.type.includes("mp4") ? "q.m4a" : "q.webm");
    const { text } = await (await api("/api/stt", { method: "POST", body: fd })).json();
    $(target).value = text;
    btn.textContent = "🎙 Hold to speak";
  };
  btn.addEventListener("pointerdown", down);
  btn.addEventListener("pointerup", up);
}
bindMic($("logMic"), "entry");
bindMic($("askMic"), "question");

// Log tab
$("logGo").onclick = async () => {
  $("logOut").textContent = "Classifying…";
  const r = await (await postJSON("/api/classify", {
    text: $("entry").value, wellbore: $("wellbore").value, save: true })).json();
  $("logOut").innerHTML = `
    <p><b>${esc(r.label)}</b> <span class="badge ${r.problem}">${esc(r.problem)}</span> · ${r.ms} ms</p>
    <h3>Similar past entries</h3>
    ${r.similar.map((s) => `<p class="src">${esc(s.date)} · ${esc(s.wellbore)} · ${esc(s.comment)}</p>`).join("")}`;
};

// Ask tab: show the answer, then fetch and play the audio
$("askGo").onclick = async () => {
  $("player").play().catch(() => {});   // unlocks audio on iOS while we still have the tap
  $("askOut").textContent = "Searching the reports…";
  const r = await (await postJSON("/api/ask", { question: $("question").value })).json();
  $("askOut").innerHTML = `<p class="answer">${esc(r.answer)}</p><p class="ms">${r.ms} ms</p>` +
    r.sources.map((s, i) => `<p class="src">[${i + 1}] ${esc(s.date)} · ${esc(s.wellbore)} · ${esc(s.comment)}</p>`).join("");
  const wav = await (await postJSON("/api/tts", { text: r.answer.replace(/\[\d+\]/g, "") })).blob();
  $("player").src = URL.createObjectURL(wav);
  $("player").hidden = false;
  $("player").play().catch(() => {});   // if blocked, the visible player has a play button
};

async function loadDash() {
  const rows = await (await api("/api/stats")).json();
  $("dashOut").innerHTML = "<table><tr><th>Wellbore</th><th>Problem type</th><th>Hours</th><th>Entries</th></tr>" +
    rows.map((r) => `<tr><td>${esc(r.wellbore)}</td><td>${esc(r.label)}</td><td>${r.problem_hours}</td><td>${r.n}</td></tr>`).join("") +
    "</table>";
}
(async () => {
  const wbs = await (await api("/api/wellbores")).json();
  $("wellbore").innerHTML = wbs.map((w) => `<option>${esc(w)}</option>`).join("");
})();
if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js");
```

All server text goes through `esc()` before it touches `innerHTML`, so a log entry can never inject script (an XSS point Aikido's SAST looks for).

### 12.3 `web/manifest.webmanifest` and `web/sw.js`

```json
{
  "name": "FieldMind",
  "short_name": "FieldMind",
  "start_url": "/",
  "display": "standalone",
  "background_color": "#0f1a24",
  "theme_color": "#0f1a24",
  "icons": [{ "src": "/icon-512.png", "sizes": "512x512", "type": "image/png" }]
}
```

```javascript
// sw.js: cache the app shell so the UI opens instantly; API calls always go to the edge box.
const SHELL = ["/", "/index.html", "/app.js", "/style.css", "/manifest.webmanifest", "/icon-512.png"];
self.addEventListener("install", (e) => e.waitUntil(caches.open("fm-v1").then((c) => c.addAll(SHELL))));
self.addEventListener("fetch", (e) => {
  if (new URL(e.request.url).pathname.startsWith("/api/")) return;   // never cache data
  e.respondWith(caches.match(e.request).then((r) => r || fetch(e.request)));
});
```

`style.css`: dark background, large tap targets (min 56 px), a red `.badge.problem` and a green `.badge.ok`. Rig crews wear gloves; big buttons matter.

On the phone: open the paired URL → Share → **Add to Home Screen**. It now opens full screen like an app.

---

## 13. Step 9: the benchmark (how we prove it works)

### 13.1 What we report

| Metric | For | Why |
| --- | --- | --- |
| Accuracy and **macro-F1** | Activity code | Macro-F1 weights rare codes equally, so a model can't win by guessing the common ones |
| **F1 on `problem`**, plus precision and recall | Problem detection | Problems are the minority class and the point of the product |
| Median and p95 **latency** per entry on the laptop CPU | Both | "Usable on a rig laptop" needs a number |
| **Parity** with distil's own predictions | Fine-tuned model | Proves our GGUF conversion didn't change the model |
| Hidden problems | Problem model | Entries labelled `ok` that the model flags; hand-check 50 and report how many are real |

### 13.2 Contestants (all on the same held-out wellbores)

| # | Contestant | How it's produced |
| --- | --- | --- |
| 1 | Majority class / keyword rules | `02_baselines.py` |
| 2 | TF-IDF + logistic regression (trained on all ~18k train entries) | `02_baselines.py` |
| 3 | Base Qwen3-0.6B, same system prompt, same grammar | `04_eval.py` against port 8084 |
| 4 | **FieldMind** (distil-trained Qwen3-0.6B, Q8_0 GGUF, laptop CPU) | `04_eval.py` against ports 8081/8082 |
| 5 | Teacher GPT-OSS-120B (cloud) | `distil teacher-evaluation metrics` (on the 400 locked rows) |

For a like-for-like table, also report rows 1–4 on the **same 400 rows** that distil used, next to the teacher score.

### 13.3 `scripts/04_eval.py`

```python
"""Score the base and fine-tuned models served by llama-server on the held-out test set.
Usage: python scripts/04_eval.py [--limit 400] [--parity predictions.jsonl]
"""
import argparse
import asyncio
import json
import os
import statistics
import time

import httpx
import pandas as pd
from sklearn.metrics import accuracy_score, classification_report, f1_score

import sys; sys.path.insert(0, ".")
from server import prompts  # noqa: E402

LABELS = json.load(open("data/labels.json"))["labels"]
KEY = os.environ.get("FM_LLM_KEY", "")
SERVERS = {"base": "http://127.0.0.1:8084", "act": "http://127.0.0.1:8081", "prob": "http://127.0.0.1:8082"}
p = argparse.ArgumentParser()
p.add_argument("--limit", type=int, default=0)
p.add_argument("--parity", help="distil predictions JSONL for the activity model")
args = p.parse_args()

test = pd.read_csv("data/test.csv")
if args.limit:
    test = test.sample(args.limit, random_state=7)


async def ask(client, base, system, text, labels):
    body = {"messages": [{"role": "system", "content": system}, {"role": "user", "content": text}],
            "temperature": 0, "max_tokens": 12,
            "grammar": "root ::= " + " | ".join(f'"{l}"' for l in labels),
            "chat_template_kwargs": {"enable_thinking": prompts.THINKING}}
    t0 = time.perf_counter()
    r = await client.post(f"{base}/v1/chat/completions", json=body)
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"].strip(), (time.perf_counter() - t0) * 1000


async def run(name, base, system, target, labels):
    sem = asyncio.Semaphore(2)
    async with httpx.AsyncClient(timeout=120, headers={"Authorization": f"Bearer {KEY}"}) as c:
        async def one(t):
            async with sem:
                return await ask(c, base, system, t, labels)
        out = await asyncio.gather(*(one(t) for t in test["comment"]))
    pred = [o[0] for o in out]
    lat = [o[1] for o in out]
    res = {"model": name, "task": target, "n": len(pred),
           "acc": accuracy_score(test[target], pred),
           "macro_f1": f1_score(test[target], pred, average="macro"),
           "p50_ms": statistics.median(lat), "p95_ms": sorted(lat)[int(0.95 * len(lat)) - 1]}
    if target == "problem":
        res["problem_f1"] = f1_score(test[target], pred, pos_label="problem")
    print(json.dumps(res))
    print(classification_report(test[target], pred, zero_division=0))
    return res, pred


async def main():
    results = []
    # Base model gets the SAME system prompts (they contain the label definitions).
    results.append((await run("base-qwen3-0.6b", SERVERS["base"], prompts.ACTIVITY_SYSTEM, "label", LABELS))[0])
    r, act_pred = await run("fieldmind", SERVERS["act"], prompts.ACTIVITY_SYSTEM, "label", LABELS)
    results.append(r)
    results.append((await run("base-qwen3-0.6b", SERVERS["base"], prompts.PROBLEM_SYSTEM, "problem", ["problem", "ok"]))[0])
    results.append((await run("fieldmind", SERVERS["prob"], prompts.PROBLEM_SYSTEM, "problem", ["problem", "ok"]))[0])
    json.dump(results, open("data/eval_results.json", "w"), indent=2)

    if args.parity:   # compare with distil's own predictions on identical inputs
        theirs = {}
        for line in open(args.parity):
            row = json.loads(line)
            # ⚠️ inspect one line of the file first; adjust these keys to its real field names
            theirs[row["input"]] = row["prediction"]
        mine = dict(zip(test["comment"], act_pred))
        common = [k for k in theirs if k in mine]
        same = sum(theirs[k] == mine[k] for k in common)
        print(f"parity: {same}/{len(common)} = {same / max(1, len(common)):.1%}")

asyncio.run(main())
```

For the parity check, run with `--limit 0` so every test row is included (the 400 distil rows are a subset of `data/test.csv`).

### 13.4 How to present it

One bar chart, macro-F1 for activity and F1 for problem, five bars each, with the laptop latency written under FieldMind. Put the table in `docs/results.md`. Say plainly what the test set is: "wellbores first drilled in 2016 that the model never saw". If TF-IDF is close to FieldMind on activity codes, say so and lead with problem detection, where context matters more. Honesty here earns the 40% technical score.

Context only (not comparable, different data): SLB reported 94% agreement on a private 13-class DDR task with a fine-tuned on-prem 7B; a 2017 LSTM reached 82.7% on event/symptom/action labels; there is no published classification score on Volve, so ours would be the first.

---

## 14. Security build (Aikido Most Secure Build)

### 14.1 Threat model, in one table

| Threat | What we do | Where |
| --- | --- | --- |
| Someone on the same Wi-Fi calls the API | Pairing token (random, 32 chars, constant-time compare); token only in URL fragment and localStorage | `app.py`, `app.js` |
| Eavesdropping on the LAN | HTTPS everywhere (mkcert); model servers bound to `127.0.0.1` with their own API key | 3.3, 8.4 |
| Data leaving the device | No runtime internet calls; `HF_HUB_OFFLINE=1`; CSP `connect-src 'self'`; no CDN or analytics | `.env`, `app.py` |
| SQL injection | No user text in SQL; allow-lists for filters; inserts from server-made files | 10.2, `store.py` |
| XSS | All output escaped; CSP without `unsafe-inline` scripts | `app.js`, `app.py` |
| Shell injection | `subprocess.run` with an argument list, never `shell=True` | `speech.py` |
| Oversized uploads / abuse | 5 MB audio cap, length limits on all text fields (Pydantic) | `app.py` |
| Leaked secrets | `.env` git-ignored, `.env.example` has names only; secret scanning (Aikido + gitleaks) | 4 |
| Vulnerable dependencies | Pinned with hashes (`pip-compile --generate-hashes`), `pip-audit`, Aikido SCA | 11.1 |
| Leaked certificate authority | `certs/` and `*.pem` git-ignored; never share `rootCA-key.pem`; `mkcert -uninstall` after the event | 3.3 |
| Licence problems | Data not committed; Equinor attribution in NOTICE; Phonon 31m (Apache 2.0) not the CC BY-NC 40m model; Aikido licence scan | NOTICE |
| Exposed API docs | FastAPI `/docs`, `/redoc`, `/openapi.json` turned off | `app.py` |

### 14.2 Aikido steps ✅

1. Go to app.aikido.dev → sign in with GitHub → free Developer plan (no card).
2. Give Aikido access to the FieldMind repo only.
3. It scans automatically: SAST (code), secrets, open-source dependencies (SCA), infrastructure as code, licences.
4. Fix or justify every finding. Re-scan.
5. **Take the screenshot the side challenge asks for: the security report showing the number and categories of issues.** Put it in the README too.
6. Turn on PR gating in the Aikido dashboard. (Aikido no longer recommends its GitHub Action for this; the dashboard way is preferred.)

### 14.3 Local checks before every push

```bash
pip install pip-audit bandit
pip-audit -r requirements.txt                 # known CVEs in pinned deps
bandit -r server scripts -ll                  # Python security lint
brew install gitleaks && gitleaks detect -v   # secrets in git history (Linux: GitHub releases)
```

Put them in `make scan`. Run before the final submission.

---

## 15. Rules and partner compliance

### 15.1 Hackathon rules

| Rule | How FieldMind meets it | Proof |
| --- | --- | --- |
| Team of at most 5 | 2 people | Submission form |
| Built at the hackathon (boilerplate allowed) | Repo created at the start; first commit after the start. Allowed prep: accounts, downloads, device tests, planning | Git history ⚠️ ask on Discord whether pre-built data scripts count |
| At least 4 partner technologies | distil labs, Gradium Phonon, ClickHouse chDB, Aikido, + Tavily | 15.2 |
| Public GitHub repo with full source | Everything except data, models and certs (git-ignored, re-created by scripts) | Repo |
| README with setup and documentation of every API, framework and tool | README sections: Setup, Run, Results, "Tools and APIs used" table (copy 15.2 + section 9 table) | README |
| 2-minute video demo | Recorded Sunday morning (16.3) | Loom link |
| Submit by Sun 14:00 | Freeze code at 12:00, submit by 13:30 | — |

### 15.2 Going Offline track

| Requirement | Where |
| --- | --- |
| Train with distil labs | Section 7: two models (activity, problem) |
| Use the trained model in the demo | `/api/classify` calls both on every log entry |
| Show results against the base model on held-out examples | Section 13: base Qwen3-0.6B vs FieldMind, same prompt, same grammar, held-out wellbores |
| Scoring: technical execution 40%, usefulness 30%, creativity 30% | Parity check + honest benchmark + full offline stack (40%); real crew data and a real user flow (30%); voice on a rig, offline proof on stage (30%) |

### 15.3 Partner technologies

| Partner | What it does in FieldMind | Network at run time | Side challenge |
| --- | --- | --- | --- |
| **distil labs** | Trains the activity and problem classifiers from ~40 seeds per label | None (model runs locally) | Track prize |
| **Gradium** (Phonon 31m-en) | Reads answers aloud on device | None | "Best use of voice": the brief mentions Gradium's realtime voice API ⚠️ ask on Discord whether on-device Phonon qualifies |
| **ClickHouse** (chDB) | Stores all entries and labels; dashboard analytics | None (in-process) | Best build with ClickHouse |
| **Aikido** | Security scanning of the repo, PR gating | Build time | Most Secure Build (€1,000), screenshot required |
| **Tavily** | Builds the drilling glossary used in labels, Whisper hints and answers | Build time only | Tavily challenge ⚠️ build-time-only use may be judged as minor |

If a judge asks "why is Tavily not used at run time?": "Because the whole point is that nothing leaves the rig. Tavily is how we built the domain knowledge; the product ships it offline."

---

## 16. Build timeline, demo runbook and fallbacks

### 16.1 Setup (no product code)

- [ ] All accounts (3.4). `distil signup`. Ask about hackathon credits.
- [ ] Install Python 3.11+, llama.cpp, mkcert. Download Gemma, base Qwen3-0.6B GGUF, Whisper `small.en`, Phonon (section 9).
- [ ] Router + fixed IP + mkcert on both phones. Test the mic on a 5-line test page over HTTPS. 🧪
- [ ] Post the Discord questions (17.2).

### 16.2 Saturday and Sunday (two people: **A** = data and models, **B** = app and infra)

| When | A | B |
| --- | --- | --- |
| Sat 0–2 h | Create repo; `01_prepare.py`; check the printed distributions | Repo skeleton, `.gitignore`, `.env.example`, FastAPI with `/api/health`, HTTPS on the phone |
| Sat 2–3 h | `02_baselines.py` → decide the headline | Tavily glossary → hand-check → `glossary.json` |
| Sat 3–4 h | Job descriptions + configs → `distil dataset create` → teacher evaluation for both tasks | `05_load_chdb.py`; `/api/stats`, `/api/wellbores`; Dashboard tab |
| Sat 4–5 h | If teacher ≥ 85%: start both `slm create-from-dataset`. If not: fix definitions, re-run | `/api/stt` + Log tab push-to-talk on the phone |
| Sat 5–10 h | While training: run `04_eval.py` for the **base** model; write `results.md` skeleton | `/api/ask` with Gemma + retrieval; `/api/tts` with Phonon; Ask tab |
| Sat 10–12 h | Download models → merge → GGUF → parity check | Connect Aikido, first scan, fix findings |
| Sat evening | Full eval on all contestants; chart | `/api/classify` end to end with the real models; PWA install on both phones |
| Sun 0–3 h | Hidden-problems hand check (50 entries); README results | Full offline rehearsal ×3; latency fixes; final Aikido scan + screenshot |
| Sun 3–4 h | Record the 2-minute video together | |
| Sun by 13:30 | Final push, check README links, submit | |

If distil training fails or is slow: keep going with the base model in the app, and fall back to the TF-IDF model for the live problem badge, but the track **requires** the distil model in the demo, so start training as early as possible and re-submit the job immediately if it fails.

### 16.3 Demo runbook (live and in the video)

1. Laptop: show `ping 1.1.1.1` failing. Phone: show airplane mode on, Wi-Fi joined to the router.
2. **Log tab.** Hold the mic and say: "Pulled out of hole, overpull 25 tonnes at 2,840 metres, worked pipe free, circulated bottoms up." → transcript → `drilling_trip` + red **problem** badge in well under a second → three similar past problem entries from other wells.
3. **Ask tab.** Say: "When did we have lost circulation before, and what fixed it?" → a 3-sentence answer citing real dates and wellbores → it's **spoken** by Phonon.
4. **Dashboard tab.** Hours lost to problems per wellbore, from chDB.
5. Show the chart: FieldMind vs base vs TF-IDF vs keywords vs the 120B teacher, on wells it never saw, plus laptop latency.
6. Close: "Small model, trained in an afternoon from 40 examples per label, running on a laptop with no internet. The knowledge stays on the rig."

### 16.4 Fallbacks

| Failure | Fallback |
| --- | --- |
| Phone can't connect or the mic is blocked | Open `https://localhost:8443` on the laptop (localhost is a secure context) |
| Speech-to-text mishears | The transcript is editable; type the entry |
| Gemma too slow | `gemma-3-1b-it` GGUF, or show retrieved entries without a generated answer |
| Phonon fails | Play the answer through the laptop's `say` command (macOS) and say so honestly; keep a pre-recorded Phonon WAV of the demo answer |
| GGUF parity is low | Serve with vLLM on any GPU machine on the same router, or show distil's own metrics for the score and keep the GGUF for speed |
| Live demo dies | The 2-minute video is the backup; play it |

---

## 17. Risks and questions to ask on Discord

### 17.1 Risks

| Risk | Likelihood | What we do |
| --- | --- | --- |
| TF-IDF already near-perfect on activity codes | Medium | Lead with problem detection and hidden problems; report it honestly |
| distil credits or queue time | Medium | Start teacher evaluation by Sat +3 h; use `--dry-run` to see cost; lower `train_generation_target` |
| distil CLI or format changed again | Medium | `distil update`; follow the hackathon guide; the rule of thumb is "QA task, messages JSONL, labels in task_description" |
| Our GGUF route differs from distil's vLLM route | Low–medium | Parity check (8.5) |
| Problem class very rare | Medium | Balanced seeds (100 per class), report precision and recall |
| Phone certificate trouble | Medium | Test early; laptop fallback |
| Laptop too slow for Gemma 4B + Whisper | Medium | Gemma 1B, Whisper `base.en`, keep answers short |
| Licence question from judges | Low | NOTICE file, no data in repo, non-commercial demo, credit Equinor on a slide |

### 17.2 Ask on Discord

1. Does **distil labs** itself count as one of the 4 partner technologies?
2. Does **on-device Gradium Phonon** qualify for Gradium's voice challenge, or must it use the realtime API?
3. Are there **distil credits** for teams, and is there a recommended local deployment path (vLLM only, or is llama.cpp/GGUF fine)?
4. Is Tavily at build time only acceptable for the Tavily challenge?

---

## 18. Sources

**Hackathon**
- Big Berlin Hack page (pasted by the team): tracks, rules, side challenges, deadline. Re-read it at the start for changes.

**Data**
- Hugging Face, [bengsoon/volve_daily_drilling_report](https://huggingface.co/datasets/bengsoon/volve_daily_drilling_report) (columns, activity fields, example entry, 1.76k rows, Parquet)
- Hugging Face, [bengsoon/volve_alpaca README](https://huggingface.co/datasets/bengsoon/volve_alpaca/raw/main/README.md) (2016 campaigns as test split)
- Equinor, [Volve data sharing](https://www.equinor.com/en/energy/volve-data-sharing)
- Agile Scientific, [Equinor Open Data Licence analysis](https://agilescientific.com/blog/2021/5/20/equinor-should-change-its-open-data-licence)
- [TADI: Tool-Augmented Drilling Intelligence (2026)](https://arxiv.org/html/2605.00060v1) (23,447 activities, 1,759 DDRs)

**distil labs** (current docs)
- [Getting started](https://www.distillabs.ai/docs/getting-started/overview/) · [Onboarding guide](https://www.distillabs.ai/onboarding.md) (install command, workflow)
- [Task selection: classifying into labels](https://www.distillabs.ai/docs/build/task-selection/)
- [Dataset overview](https://www.distillabs.ai/docs/build/dataset/overview/) · [Question-answering format](https://www.distillabs.ai/docs/build/dataset/question-answering/) · [Train set](https://www.distillabs.ai/docs/build/train-set/)
- [Config reference](https://www.distillabs.ai/docs/reference/config/) · [Supported models](https://www.distillabs.ai/docs/reference/supported-models/) · [CLI reference](https://www.distillabs.ai/docs/reference/cli/)
- [Local deployment](https://www.distillabs.ai/docs/deployment/local-deployment/) (vLLM only, model.tar contents, model_client.py)

**Runtime**
- llama.cpp: [GitHub](https://github.com/ggml-org/llama.cpp) (llama-server, convert_hf_to_gguf.py, llama-quantize, grammars, iOS/Android examples)
- Models: [ggml-org/Qwen3-0.6B-GGUF](https://huggingface.co/ggml-org/Qwen3-0.6B-GGUF) · [ggml-org/gemma-3-4b-it-GGUF](https://huggingface.co/ggml-org/gemma-3-4b-it-GGUF) · [Qwen/Qwen3-0.6B](https://huggingface.co/Qwen/Qwen3-0.6B)
- PEFT: [merge_and_unload](https://huggingface.co/docs/peft/main/en/developer_guides/lora#merge-lora-weights-into-the-base-model)
- faster-whisper: [GitHub](https://github.com/SYSTRAN/faster-whisper)
- Gradium: [Phonon release](https://gradium.ai/blog/gradium-releases-phonon) · [phonon-31m-en model card](https://huggingface.co/gradium/phonon-31m-en) · [Phonon on Ollama](https://ollama.com/library/phonon:31m-en)
- ClickHouse chDB: [GitHub](https://github.com/chdb-io/chdb) · [docs](https://clickhouse.com/docs/chdb)
- FastAPI: [docs](https://fastapi.tiangolo.com/) · Uvicorn [HTTPS settings](https://www.uvicorn.org/settings/#https)

**Phone and web**
- MDN, [getUserMedia requires a secure context](https://developer.mozilla.org/en-US/docs/Web/API/MediaDevices/getUserMedia) · [MediaRecorder](https://developer.mozilla.org/en-US/docs/Web/API/MediaRecorder) · [Progressive web apps](https://developer.mozilla.org/en-US/docs/Web/Progressive_web_apps)
- mkcert: [GitHub](https://github.com/FiloSottile/mkcert)

**Security and partners**
- Aikido: [app.aikido.dev](https://app.aikido.dev) · [pricing (free Developer plan)](https://www.aikido.dev/pricing)
- Tavily: [Python SDK docs](https://docs.tavily.com/sdk/python/quick-start)
- pip-tools: [pip-compile](https://pip-tools.readthedocs.io/) · [pip-audit](https://github.com/pypa/pip-audit) · [Bandit](https://bandit.readthedocs.io/) · [gitleaks](https://github.com/gitleaks/gitleaks)

**Benchmarks quoted for context** (full list in `idea.md` section 13)
- SLB, [DDR risk extraction](https://ai.slb.com/blog/extract-drill-risk-genai) · [Sequence mining in drilling reports (2017)](https://arxiv.org/pdf/1712.01476) · [FormationEval (2026)](https://arxiv.org/html/2601.02158v2) · [PetroBench (2026)](https://arxiv.org/pdf/2605.28032)
