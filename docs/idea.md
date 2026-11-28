# FieldMind: drilling know-how that works without the cloud

**Big Berlin Hack (Tech: Europe), 28 to 29 Nov 2026 · Track: Going Offline (distil labs)**
**Team:** two people · **Submission deadline:** Sun 29 Nov, 14:00 CET
**Document status:** the idea and plan, written before the build, with facts updated since. External numbers link to the page they came from. Our own results are in `training-log.md` and `evaluation.md`.

---

## 1. The idea in one paragraph

Drilling crews write a **daily drilling report** (DDR) for every well, every day. Each report is a log of what the rig did, hour by hour, in free text written by the people on site. Those reports hold a company's most valuable safety knowledge: every stuck pipe, every lost circulation, every kick, and what was done about it. Today the reports are hard to search, problems are often hidden in entries marked "OK", and the cloud AI tools that could read them are either not allowed (confidential well data) or not reliable at the rig. **FieldMind** is a small AI model, trained with distil labs, that runs on an engineer's laptop with no internet. It reads every log entry, labels what the crew was doing and whether something went wrong, and lets an engineer ask "when did we have this problem before, and what fixed it?" by typing or speaking. The answer comes back with the source reports and is read aloud.

**Tagline:** *Critical engineering knowledge, anywhere, even offline.*

---

## 2. What we are trying to achieve

### Goal for the hackathon

1. **Win the Going Offline track.** Show a working app with Wi-Fi visibly off, and a measured improvement of our fine-tuned model over the base model on held-out data, which is the track's core requirement (40% of its score).
2. **Reach the finals.** The finals are judged on creativity and technical complexity, with a bonus for partner tech. Our angle: a real industrial dataset, a fair benchmark split by well, and a complete offline stack (speech in, model, database, speech out).
3. **Stack side prizes** where they fit: Aikido (Most Secure Build), and Gradium's voice challenge if on-device Phonon qualifies (ask on Discord).

### Goal for the product, beyond the weekend

Give the people who keep critical infrastructure running (drilling, then mining, power grids and remote maintenance) instant access to their own organisation's hard-won knowledge, on hardware they already have, without sending confidential data anywhere.

### What success looks like on Sunday

- A judge turns off the Wi-Fi, pastes or speaks a drilling log line, and gets the correct activity label and problem flag in under a second, first on the laptop, then on an iPhone 17 (the phone classifier is a P0 goal, GitHub issue #36).
- A judge asks "When did we lose circulation before, and what worked?" and gets a short answer citing specific report dates, read aloud.
- One chart shows our model against keyword rules, TF-IDF, the base model and large frontier models, on wells it never saw in training.

---

## 3. Why this matters: incidents and evidence

### Serious incidents where warning signs were missed or lessons were not shared

| Incident | What happened | Why it is relevant to FieldMind | Source |
| --- | --- | --- | --- |
| **Deepwater Horizon / Macondo**, Gulf of Mexico, 20 Apr 2010 | 11 workers killed, 17 seriously injured, rig sank, about 4 million barrels released. Crews misread the negative pressure test, and hydrocarbons flowed for **almost an hour** without being detected. | A **delayed kick response had already happened at Macondo on 8 Mar 2010**, but BP did not use its incident system to find system-level causes. Transocean had two riser-unloading events on other rigs in the two years before and did not act on them company-wide. In 2009 Transocean logged **121 well control events, 71 of them kicks**. The US Chemical Safety Board says obstacles still limit sharing lessons within companies, between operator and contractor, and across regions. | [CSB Macondo report, exec summary (2016)](https://csb.gov/assets/1/20/20160412_Macondo_Full_Exec_Summary.pdf) |
| **Montara blowout**, Timor Sea, 21 Aug 2009 | Oil and gas leaked for **75 days** until a relief well killed it on 3 Nov 2009. | The Commission of Inquiry found the primary well barrier (the cemented 9⅝-inch casing shoe) had failed. A barrier problem is exactly the kind of event buried in daily reports. | [Montara oil spill summary](https://en.wikipedia.org/wiki/Montara_oil_spill); [Montara Commission of Inquiry report](https://www.industry.gov.au/sites/default/files/2022-09/montara-commission-of-inquiry-report-june-2010.pdf) |

> Pitch line: "At Macondo, the warning had already happened six weeks earlier. It was in the reports. Nobody connected it."
> Keep the claim precise on stage: FieldMind is a knowledge tool, not a well-control system. It helps people find and learn from past events. It does not prevent blowouts on its own.

### The everyday cost: non-productive ("trouble") time

| Fact | Source |
| --- | --- |
| Trouble time consumed **24 to 27% of drilling budgets** on Gulf of Mexico gas wells drilled 1993 to 2002. Planners typically add a **25% allowance** for it. | [Offshore magazine, James K. Dodson Co. study (2004)](https://www.offshore-mag.com/drilling-completion/article/16756938/gulf-of-mexico-trouble-time-creates-major-drilling-expenses) |
| Main causes: rig equipment failure (~21%), weather (~13 to 14%), **lost circulation (~13%)**, **stuck pipe (~11%)**. | Same source |
| Industry stuck-pipe costs were estimated at **over $250 million per year**. BP alone exceeded $30 million per year, and a BP task force cut its cost per well by more than 70% by learning from past incidents. | [Oil & Gas Journal, "Task Force Reduces Stuck-Pipe Costs" (1991)](https://www.ogj.com/drilling-production/article/17238426/task-force-reduces-stuck-pipe-costs) |

The BP task force result is the core of our argument: **learning systematically from past incidents cuts their cost dramatically.** FieldMind makes that learning instant and available on the rig.

### Hidden problems in "OK" entries

SLB used AI to read DDR comments and found **"hidden" risks in entries labelled OK rather than as non-productive time**. On 342 validation remarks across 13 risk classes, predictions matched engineering labels 94% of the time, rising to about 96% after an engineer's second review. Their best model was a **fine-tuned on-premises 7B model, which beat larger cloud models**. ([SLB AI blog](https://ai.slb.com/blog/extract-drill-risk-genai)) This is strong outside evidence for our approach: small, fine-tuned, local models win on this kind of text.

### Connectivity: be honest about it

Connectivity offshore has improved a lot. Modern rigs use Starlink (20 to 40 ms latency, up to 350 Mbps, versus 600 ms or more on traditional VSAT) ([Seadrill, June 2025](https://www.seadrill.com/wp-content/uploads/2025/06/Seadrill-Starlink-Brochure.pdf)). North Sea fields often have fibre-backed 4G ([Offshore magazine, 2025](https://www.offshore-mag.com/equipment-engineering/article/55278112/tampnet-full-wireless-coverage-enables-offshore-digital-transformation)). Contractors run hybrid links with several backups ([Speedcast, Nov 2025](https://www.speedcast.com/newsroom/press-releases/2025/speedcast-integrates-new-global-high-throughput-service-from-starlink-as-part-of-cosl-drillings-hybrid-solution/)).

**So do not pitch "rigs have no internet."** Pitch the reasons that still hold:

1. **Confidentiality:** well data is commercially sensitive, so operators restrict sending it to public cloud AI.
2. **Reliability when it matters:** links fail in storms and emergencies, and a safety tool must not depend on them.
3. **Reach:** land rigs, mines, remote substations and older assets often still have poor connectivity.
4. **Cost and speed:** answers in under a second, at zero cost per question.

---

## 4. Who the end users are

| User | Where they are | What they need from FieldMind |
| --- | --- | --- |
| **Drilling supervisor / rig-site engineer** | On the rig, often on night shift, hands busy | "Has this happened before on this field, and what worked?" A spoken answer, fast, with no login |
| **Onshore drilling engineer (well planner)** | Office, planning the next well | Offset-well review: find every stuck pipe, loss or instability event in nearby wells by depth and section, without reading hundreds of reports by hand |
| **HSE and well-integrity teams** | Office or site | A searchable record of every problem event, including hidden ones in "OK" entries, to spot patterns across wells and contractors |
| **Drilling contractors** | Across a fleet | Lessons shared across rigs and regions, the gap the CSB called out after Macondo |
| **Later verticals** | Mines, power-grid field crews, remote maintenance | The same pattern: a local model trained on their own logs |

---

## 5. User requirements (what users need, not how we build it)

1. **Works with no connection.** Every feature in the demo works with Wi-Fi off.
2. **Keeps data on the device.** No report text, question or answer leaves the laptop.
3. **Shows its evidence.** Every answer cites the report date, well and depth it came from, and users can open the original text.
4. **Never invents numbers.** If the reports do not say it, the answer says "not in the reports".
5. **Fast.** Labelling a log line takes under 1 second; an answer to a question takes a few seconds.
6. **Hands-free option.** Ask by voice and hear the answer, for people wearing gloves or working on the rig floor.
7. **Plain language in, plain language out.** Questions in the engineer's own words; no query syntax.
8. **Runs on a normal work laptop.** No GPU server.
9. **Learns the company's own data.** A company can load its own reports, and the labels match its own activity codes.
10. **Finds hidden problems.** It flags entries that read like a problem even when the crew marked them OK.
11. **Supports a decision, never makes it.** It is a knowledge tool. Well-control decisions stay with qualified people.

---

## 6. The data

### Primary dataset: Volve daily drilling reports (Equinor)

| Item | Detail | Source |
| --- | --- | --- |
| What | Real daily drilling reports from the Volve field, North Sea, which produced 2008 to 2016. The full Volve release has ~40,000 files. | [Equinor Volve data sharing](https://www.equinor.com/en/energy/volve-data-sharing) |
| Reports | **1,759 DDRs** (WITSML XML), **26 wellbores, 11 wells** | [Volve drilling-complication project](https://github.com/Anatoly5ms/drilling_complication_prognostication) |
| Log entries | **23,447 activity entries**, each with a timestamp, a free-text comment, a two-level **activity code** (30+ codes, e.g. `drilling -- drill`, `cementing -- casing`, `interruption -- repair`, `well_control -- kick`) and a **state** field that marks problems | [TADI paper (2026)](https://arxiv.org/html/2605.00060v1) |
| Ready-made version | `bengsoon/volve_alpaca` on Hugging Face: 1,596 train / 163 test, **test = the 2016 drilling campaigns**. Built for summarisation, not classification. | [README](https://huggingface.co/datasets/bengsoon/volve_alpaca/raw/main/README.md) |
| Licence | **Equinor Open Data Licence**, a modified CC BY 4.0. Research and academic use is fine with attribution to Equinor and the Volve partners. It **bars selling the data**. The Hugging Face card says CC BY 2.0, but the source licence is what applies. | [Agile Scientific analysis](https://agilescientific.com/blog/2021/5/20/equinor-should-change-its-open-data-licence) |

**What this means for us:** credit Equinor in the README and the video. Ship a **download script**, not the data, in the public repo. Say on stage that a company would load its own reports.

### Why we classify instead of summarise

The labels already exist in every log entry: the activity code and the problem state, written by the crew. So nobody has to hand-label, the score is a clean F1, and classification is distil labs' strongest task type (it works with any student model). Summaries can only be scored with ROUGE, which judges rightly distrust.

### Datasets we checked and rejected

| Dataset | Why not |
| --- | --- |
| [Petrobras 3W](https://github.com/ricardovvargas/3w_dataset) (1,984 files, MIT licence) | Sensor time series (8 process variables) with no text, so a text model cannot use it |
| [PetroBench](https://arxiv.org/pdf/2605.28032) (1,200 exam-style questions) | Tests textbook knowledge, not report understanding; no dataset location or licence given |
| [FormationEval](https://arxiv.org/html/2601.02158v2) (505 multiple-choice questions) | Mostly petrophysics and geology, not drilling operations. Useful only as context (see below) |

---

## 7. The task and the benchmark

### Task A (headline): activity code

- **Input:** one log entry's free-text comment plus up to two earlier entries from the same report, for example "Observed overpull 25 t at 2,840 m. Worked pipe free, circulated bottoms up." (illustrative).
- **Output:** one activity code: the 15 most common codes plus `other` (16 labels).
- **Metric:** macro-F1 (every class counts equally, so rare problem codes matter).

### Task B: problem detection

- **Input:** the same input as Task A.
- **Output:** `problem` or `ok`.
- **Metric:** F1 on `problem`. Also report "hidden problems": entries marked OK that the model flags, with a hand-checked sample of about 50.

### The test set

- **Hold out whole wells, never split randomly.** The test set is the F-11 slot (with its sidetracks) and F-10: 3,038 entries. distil scores a locked 400-row sample per task. Entries from the same well are near-duplicates, so a random split would inflate scores.

### What we compare against

| Contestant | What it is | Why it is there |
| --- | --- | --- |
| Keyword rules | Regex on terms like "overpull", "losses", "kick" | The heuristic approach used in the [TADI paper](https://arxiv.org/html/2605.00060v1) |
| TF-IDF + logistic regression | Classic ML trained on all real training entries | The honest non-LLM baseline |
| Base students | Qwen3-0.6B and Qwen3.5-0.8B, same prompt, no fine-tune | The track's required comparison |
| **FieldMind** | Qwen3-0.6B (activity) and Qwen3.5-0.8B (problem) trained with distil labs | Ours, offline |
| Teacher and frontier models | GLM-5.3 (`zai.glm-5.3-low-thinking`, the teacher), GPT-6.1 Terra, Kimi K3.1 Pro, Claude Sonnet 5.5, zero-shot on the same 400 rows | The big models to beat |

The scores are in `training-log.md`.

### Published numbers for context (not like-for-like)

| Work | Data | Result | Use on stage |
| --- | --- | --- | --- |
| [SLB, DDR risk extraction](https://ai.slb.com/blog/extract-drill-risk-genai) | Private DDRs, 13 risk classes, 342 validation remarks | 94% match with engineers (~96% after review); a fine-tuned on-prem 7B beat cloud models | "Industry already found small local models win here. We do it with a 0.6B on a laptop." |
| [Sequence mining in drilling reports (2017)](https://arxiv.org/pdf/1712.01476) | 9,670 reports from 303 wells, one unnamed field | LSTM 82.7% accuracy on event / symptom / action | Shows the task is learnable; different labels |
| [FormationEval (2026)](https://arxiv.org/html/2601.02158v2) | 505 petroleum geoscience questions | Llama 3.2 3B only 57.6%, barely above chance (25%); Gemma 3 4B 71.3%; top models ~99% | "Off-the-shelf small models do not know this domain. That is why we fine-tune." |
| [PetroBench (2026)](https://arxiv.org/pdf/2605.28032) | 1,200 petroleum engineering questions | Frontier models score 61.9 to 73.8% overall; **drilling is the weakest discipline** | "Even the biggest models struggle with drilling." |
| [TADI (2026)](https://arxiv.org/html/2605.00060v1) | Volve DDRs, agentic GPT system | No accuracy reported for classifying DDR text | "We publish the first measured score for this on Volve." |

There is **no published baseline for activity-code classification on Volve**, so our result would be the first public number.

---

## 8. The models, component by component

| Component | Model / tool | Runs | Licence / notes |
| --- | --- | --- | --- |
| **Log-entry classifier** (core) | Students trained with **distil labs** (classification task): **Qwen3-0.6B**, the best activity model (accuracy 0.64, macro-F1 0.60), and **Qwen3.5-0.8B**, the best problem model so far (accuracy 0.885, F1 0.44). Qwen3-1.7B and Qwen3.5-2B are being tested; nothing above 2B, because the classifier must fit a phone. Teacher and judge: GLM-5.3 (`zai.glm-5.3-low-thinking`). Training data: iteration 1 used real crew labels capped per label (6,338 activity, 5,341 problem rows); iteration 2 trains on all 19,490 real labelled training entries; a data-mix sweep is measuring the best ratio. | Laptop, offline, Q8_0 GGUF (about 600 MB for 0.6B) served by llama-server, about 121 to 131 ms median per entry. iPhone 17 via llama.cpp (P0) | distil supports students from 135M to 8B and 5 task types ([model list](https://deepwiki.com/distil-labs/distil-cli-skill/3.3-model-selection), [task types](https://deepwiki.com/distil-labs/distil-cli-skill/4-task-types)). distil reports 3 to 4B students matching 70 to 120B teachers on 9 of 10 benchmarks ([paper](https://ceur-ws.org/Vol-4200/keynote2.pdf)) |
| **Answer writer** ("what happened and what worked?") | **Qwen3-4B-Instruct-2507**, stock, given the retrieved report text only | Laptop, offline, via llama.cpp | Replaced Gemma 3 4B: we measured it against Gemma 3 4B on 8 fixed questions with the same prompt: 3 against 11 unsupported claims, every date and number found in its sources, 2.4 s median per answer |
| **Speech to text** (spoken questions) | **whisper.cpp** (small.en, or large-v3-turbo on a strong laptop). Alternative: [Kyutai STT 1B](https://huggingface.co/kyutai/stt-1b-en_fr) (English/French, 0.5 s delay, CC-BY 4.0) | Laptop, offline | Gradium's own speech-to-text is cloud-only, so we do not use it |
| **Text to speech** (answers read aloud) | **Gradium Phonon**, `phonon:40m-en` or `phonon:31m-en` | Laptop, offline | Open weights, **Apache 2.0**, 31M parameters, 64.5 MB (q8), ~100 voices ([model card](https://huggingface.co/gradium/phonon-31m-en)). Runs with `pip install ptts` or Ollama (`ollama run phonon`, Apple Silicon) ([Ollama](https://ollama.com/library/phonon:31m-en)). German, French, Spanish and Portuguese variants exist |
| **Report database and search** | **ClickHouse chDB** (ClickHouse embedded in Python) | Laptop, offline, in-process | Holds reports, entries, labels and depths. SQL filters by well, depth, section and label; optional local embeddings for similarity |
| **Parsing** | Python `lxml` for WITSML XML | Laptop | |

**Partner technologies used: 5** (rule: at least 4)

| Partner | Role | When it touches the network |
| --- | --- | --- |
| distil labs | Trains the classifier | Build time only; the model runs offline |
| Gradium (Phonon) | Speaks answers | Never: on-device model |
| ClickHouse (chDB) | Database and search | Never: in-process |
| Aikido | Security scan of the repo; screenshot for Most Secure Build | Build time only |
| Tavily | Collects public drilling glossaries and IADC code definitions to write the class descriptions for distil | Build time only |

**Nothing in the app's runtime loop uses the internet.**

---

## 9. How it works for the user

1. **Load reports.** Point FieldMind at a folder of DDR files. It reads them into the local database.
2. **Label everything.** The distil model labels every entry and flags problems, including hidden ones in OK entries.
3. **Ask.** Type or say: "Show earlier stuck-pipe events in the 12¼-inch section and what freed the pipe." FieldMind filters the database by label, section and depth, and the local answer model writes a short summary citing the reports.
4. **Listen.** Phonon reads the answer aloud.
5. **Review.** A dashboard shows problem time per well and per phase, and the hidden-problem list.

### Demo for judges (at the table)

1. Turn off the Wi-Fi in front of them.
2. Hand them a card of real log lines. They paste or read one aloud, and the label and problem flag appear instantly. The laptop part takes about 2 minutes.
3. They ask: "When did we lose circulation before, and what worked?" The answer cites report dates and is read aloud.
4. Show the hero chart: keyword rules, TF-IDF, base model, FieldMind and the frontier models, on wells never seen in training.
5. Final pitch: the same classifier runs on the iPhone 17 with no connection.

### 5-minute stage outline

| Time | Beat |
| --- | --- |
| 0:00 to 0:40 | Macondo: 11 dead. A delayed kick response had happened at the same well six weeks earlier. It was on record. Nobody connected it. |
| 0:40 to 1:10 | Every rig writes reports like these every day. That knowledge is locked in text, the data is confidential, and a safety tool cannot depend on a satellite link. |
| 1:10 to 2:40 | Live demo with Wi-Fi off: paste a log line, ask a question, hear the answer. Then the classifier on the iPhone 17. |
| 2:40 to 3:40 | The chart: small models trained with distil labs, against rules, TF-IDF, the base model, the GLM-5.3 teacher and frontier models, on unseen wells. Plus the hidden-problem count. |
| 3:40 to 4:20 | How it works: distil labs, ClickHouse chDB, Gradium Phonon, whisper, all local. |
| 4:20 to 5:00 | Drilling first, then mines, power grids and remote maintenance. "Critical engineering knowledge, anywhere, even offline." |

---

## 10. Weekend plan, step by step

### First steps: data, baselines and setup

1. Ask on Discord: does distil labs count as one of the 4 partner technologies? Does on-device Phonon count for Gradium's challenge?
2. Get the Volve DDR XML files via Equinor's Databricks Marketplace listing (see the user guide on the [Volve page](https://www.equinor.com/en/energy/volve-data-sharing)), or a mirror. Save the licence and attribution text.
3. Parse all 1,759 reports into one table: wellbore, date, depth, comment, activity code, state. Check the count against the 23,447 entries reported by TADI.
4. Look at the code distribution. Keep the 15 most common codes and merge the rest into `other`. Hold out whole wells as the test set.
5. Run the keyword and TF-IDF baselines. Note the scores. If TF-IDF is near-perfect on codes, switch the headline to problem detection.
6. Use Tavily to collect public IADC code definitions and drilling glossaries. Write one plain description per class (distil needs `classes_description`).
7. Pick seed entries from **training** wells only (40 per activity label, 100 per problem class).
8. Create accounts: distil labs ($200 free credits), ClickHouse, Aikido, Tavily.
9. On the laptop (Apple M5 Pro, 24 GB RAM), install and time llama.cpp (Qwen3-0.6B, Qwen3-4B-Instruct-2507), whisper.cpp, Phonon and chDB. Targets: classifier under 1 second per entry; answer under 10 seconds.

### Saturday 28 Nov

10. **10:45 to 11:30:** launch distil training run 1 (Qwen3-0.6B and Qwen3.5-0.8B).
11. **11:30 to 15:00, Person B:** load everything into chDB; search screen with filters for well, depth, section, label and problem.
12. **11:30 to 15:00, Person A:** score the base models, the teacher and the frontier models on the test set; finish the eval script (macro-F1, problem F1, per-class table, speed).
13. **15:00 to 18:00, Person B:** the "ask" box (chDB retrieval, then Qwen3-4B-Instruct-2507 answer with citations); Phonon read-out; whisper for spoken questions.
14. **When the model is ready (~afternoon):** download the GGUF, run the eval, start run 2 on every real training entry.
15. **18:00 to 23:00:** label every entry with the model; problem-time dashboard; hidden-problem list; "paste a new log line" box.

### Sunday 29 Nov

16. **08:00 to 10:00:** swap in the run-2 model; final eval; the hero chart; hand-check ~50 hidden-problem flags; the classifier on the iPhone 17.
17. **10:00 to 11:00:** Aikido scan and fixes (screenshot for submission); README with setup, the eval table, the Volve attribution, the download script and a "what runs offline" table.
18. **11:00 to 13:30:** record the 2-minute video with Wi-Fi visibly off; rehearse the judge demo and the 5-minute pitch three times.
19. **Before 14:00:** submit the public repo, video and write-up; opt in to side challenges.
20. **15:30:** live demos. **16:30:** awards.

---

## 11. Risks and how we handle them

| Risk | What we do |
| --- | --- |
| TF-IDF already scores near-perfect on activity codes | Headline becomes problem detection and hidden problems; report all baselines honestly |
| Some activity codes are noisy (TADI notes codes can be unreliable) | Merge rare codes; report per-class scores; spot-check with Tavily-collected definitions |
| Licence questions about Volve | Attribution everywhere; no data in the repo; non-commercial demo |
| Judges outside oil and gas do not relate | Open with Macondo and the universal line about critical workers; mention mining and power grids |
| "Rigs have Starlink now" | Agree, then make the confidentiality, reliability-in-emergencies and remote-site argument |
| Answer model invents facts | It only sees retrieved report text; must cite dates; says "not in the reports" otherwise |
| Laptop too slow for the 4B answer model | Fall back to a 1 to 3B model, or show retrieved reports without generated summaries |
| Classifier does not run on the phone in time | Show it on the laptop, which is the first part of the demo anyway |
| Over-claiming safety impact | Say "helps engineers learn from past events", never "prevents blowouts" |

---

## 12. Submission checklist (from the hackathon rules)

- [ ] Team of at most 5; project created at the hackathon (boilerplate allowed)
- [ ] At least 4 partner technologies: distil labs, Gradium Phonon, ClickHouse chDB, Aikido (+ Tavily)
- [ ] Trained with distil labs and used in the demo; compared with the base model on held-out examples (track rule)
- [ ] 2-minute video demo (Loom or similar) with a live walkthrough
- [ ] Public GitHub repo with full source, README with setup steps, and documentation of every API, framework and tool used
- [ ] Volve attribution and data download script
- [ ] Aikido security report screenshot
- [ ] Submitted before Sun 29 Nov, 14:00 CET

---

## 13. Sources

**Incidents and industry evidence**
- US Chemical Safety Board, [Macondo investigation, executive summary (2016)](https://csb.gov/assets/1/20/20160412_Macondo_Full_Exec_Summary.pdf)
- [Montara oil spill](https://en.wikipedia.org/wiki/Montara_oil_spill); [Montara Commission of Inquiry report (2010)](https://www.industry.gov.au/sites/default/files/2022-09/montara-commission-of-inquiry-report-june-2010.pdf)
- Offshore magazine, [Gulf of Mexico trouble time (2004)](https://www.offshore-mag.com/drilling-completion/article/16756938/gulf-of-mexico-trouble-time-creates-major-drilling-expenses)
- Oil & Gas Journal, [Task Force Reduces Stuck-Pipe Costs (1991)](https://www.ogj.com/drilling-production/article/17238426/task-force-reduces-stuck-pipe-costs)
- SLB, [Extracting drilling risks from DDRs using generative AI](https://ai.slb.com/blog/extract-drill-risk-genai)
- Seadrill, [Starlink brochure (2025)](https://www.seadrill.com/wp-content/uploads/2025/06/Seadrill-Starlink-Brochure.pdf); Offshore magazine, [Tampnet offshore 4G (2025)](https://www.offshore-mag.com/equipment-engineering/article/55278112/tampnet-full-wireless-coverage-enables-offshore-digital-transformation); Speedcast, [COSL hybrid connectivity (2025)](https://www.speedcast.com/newsroom/press-releases/2025/speedcast-integrates-new-global-high-throughput-service-from-starlink-as-part-of-cosl-drillings-hybrid-solution/)

**Data and licence**
- Equinor, [Volve data sharing](https://www.equinor.com/en/energy/volve-data-sharing)
- Hugging Face, [bengsoon/volve_alpaca README](https://huggingface.co/datasets/bengsoon/volve_alpaca/raw/main/README.md)
- Agile Scientific, [Equinor should change its open data licence (2021)](https://agilescientific.com/blog/2021/5/20/equinor-should-change-its-open-data-licence)
- GitHub, [Volve drilling complication prognostication](https://github.com/Anatoly5ms/drilling_complication_prognostication)
- GitHub, [Petrobras 3W dataset](https://github.com/ricardovvargas/3w_dataset)

**Benchmarks and comparable work**
- [TADI: Tool-Augmented Drilling Intelligence (2026)](https://arxiv.org/html/2605.00060v1)
- [Sequence Mining and Pattern Analysis in Drilling Reports (2017)](https://arxiv.org/pdf/1712.01476)
- [FormationEval (2026)](https://arxiv.org/html/2601.02158v2)
- [PetroBench (2026)](https://arxiv.org/pdf/2605.28032)

**Models and tools**
- distil labs, [paper on small models vs teachers](https://ceur-ws.org/Vol-4200/keynote2.pdf); [task types](https://deepwiki.com/distil-labs/distil-cli-skill/4-task-types); [model selection](https://deepwiki.com/distil-labs/distil-cli-skill/3.3-model-selection)
- Gradium, [Phonon release](https://gradium.ai/blog/gradium-releases-phonon); [phonon-31m-en model card](https://huggingface.co/gradium/phonon-31m-en); [Phonon on Ollama](https://ollama.com/library/phonon:31m-en)
- Kyutai, [STT 1B](https://huggingface.co/kyutai/stt-1b-en_fr)
