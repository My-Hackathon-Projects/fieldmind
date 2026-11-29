# The FieldMind models: from crew reports to the phone

FieldMind runs two small classifiers: one gives an entry of a daily drilling report its activity
code (16 labels), the other says whether the entry belongs to a problem (problem or ok). Both are
Qwen3-0.6B students trained with distil labs. This page explains each step from the raw data to the
phone, why it was done, and what it scored. Every measured number below comes from one command,
`make evaluate` (`python -m pipeline.evaluation.report`), which recomputes it from the raw data
and prediction files and writes [results/metrics.json](../results/metrics.json); its section name
is given in brackets, for example [lift]. Settings (seeds, thresholds, row caps) come from the code
and configs named next to them, and the few figures from elsewhere name their source (the distil
labs run logs, the spend recorded from the platform in section 11, the verification run of 28
November 2026). Changes that would need a retrain or a decision are in
[changes-required.md](changes-required.md).

**Terms used below.** Precision is the share of flagged entries that are crew problems, recall the
share of crew problems that are flagged, and F1 the balance of the two (their harmonic mean).
Macro-F1 is the F1 of each activity label averaged over the 16 labels, so rare labels count as much
as common ones. MCC, the Matthews correlation coefficient, scores a yes or no detector from -1 to
1, with 0 for any constant or random guess (section 6). CI is a 95% confidence interval from the
bootstrap. F16 is a model file with 16-bit weights; Q8_0 stores them at 8 bits (the shipped
files); Q6_K, Q5_K_M and Q4_K_M are llama.cpp's smaller "K-quant" formats at about 6, 5 and 4 bits.

```mermaid
flowchart TD
    RAW["Volve daily drilling reports<br/>1,759 reports, 23,447 crew-labelled entries"] --> PREP["Clean and add context<br/>each entry with the 2 entries before it"]
    PREP --> SPLIT{"Split by whole well"}
    SPLIT -->|"F-10 and F-11 with sidetracks"| TEST["Test wells<br/>3,038 entries, never trained on"]
    SPLIT -->|"every other well"| TRAIN["Training wells<br/>19,490 entries"]
    TEST --> S400["400 scored entries<br/>random sample, seed 7"]
    TRAIN --> TEACHER["Teacher GLM-5.3<br/>2 prompt rounds, zero-shot score"]
    TRAIN --> SYN["Synthetic rows<br/>teacher writes, validator filters"]
    TRAIN --> STUDENT["distil labs training<br/>Qwen3-0.6B, LoRA, 3 epochs"]
    SYN -->|"500 rows, activity only"| STUDENT
    TRAIN --> VAL["4 training wells<br/>problem threshold and safety terms"]
    STUDENT --> GGUF["Merge, convert to GGUF, quantise to Q8_0<br/>610 MiB per classifier"]
    GGUF --> LAPTOP["Laptop: llama-server<br/>grammar allows only the labels"]
    VAL --> LAPTOP
    LAPTOP --> PHONE["Phone app<br/>same files and rules"]
    S400 -.->|"score"| EVAL["Evaluation: same rows for every method"]
    TEST -.->|"score events"| EVAL
```

## 1. Data

**Source and licence.** The Volve daily drilling reports published by Equinor, through the Hugging
Face dataset `bengsoon/volve_daily_drilling_report` (`make raw-data`). Volve data (c) Equinor and
the Volve licence partners, licensed under the Equinor Open Data Licence; the Hugging Face dataset
card lists CC BY 4.0, and the data may not be sold (as in NOTICE). The dataset is not committed to
the repository; this page quotes a few short entries as examples, under that attribution.

**Counts.** 1,759 reports hold 23,447 activity entries, each written by the crew with an activity
code and a state. Cleaning drops 8 entries shorter than 8 characters. After the split (below), 188
training entries whose comment repeats a test-well comment (ignoring case) are removed, and 723
repeated comments inside a split (659 training, 64 test). 22,528 entries remain: 19,490 in training
wells and 3,038 in test wells, from 1,718 reports [data.preparation]. `make evaluate` re-runs these
steps in memory with the pipeline's own functions (`pipeline.data` load, clean and split) and
writes nothing; the splits and the 400 scored rows are counted from the prepared data [data].

**Labels.** The activity label is the crew's code for the 15 most frequent codes in the training
wells, and `other` for the rest (`pipeline/data/labels.py`), 16 labels in all. The problem label is
the crew's own flag: problem when the step failed or its detail is anything but success, ok
otherwise. Problems are 12.0% of training entries, 12.8% of test-well entries and 14.0% of the 400
scored rows [data].

**Context.** Each entry is classified together with the two entries before it in the same report
(`pipeline/data/context.py`), because crews flag a whole stretch of time as a problem, and an
activity code depends on the operation in progress. The input reads "Earlier entries in this
report: 1. ... 2. ... Entry to classify: ...", or "none" when the entry opens the report.

## 2. Split and the scored rows

**Why whole wells.** Entries of one well share phrasing, crews and equipment; a random split would
put near copies of a test entry in training. FieldMind holds out the newest well slots until 10% of
entries are reached (`pipeline/data/split.py`): F-11 (with sidetracks F-11 A, F-11 B and the
re-entry F-11 T2) and F-10. A sidetrack always stays with its parent well. No well, wellbore or
report is in both splits (tested, see Leakage).

**The 400 scored rows.** distil labs scores on a test file of 400 rows: a simple random sample of
the 3,038 test-well entries with seed 7, drawn once before any training
(`distil/<task>/test.jsonl`, `problem_alerts.scored_400`). Every method below is scored on these
same 400 rows. They were not used for scoring alone: distil labs scored every teacher prompt round
(section 3), every training iteration, the synthetic top-ups and the student sizes (sections 4 and
6) on them, and the choices of prompt round 2, the 500-row top-up for activity and the 0.6B
student followed those scores. No model trained on them, but because the choices did, the 400-row
figures are optimistic. The other 2,638 test-well entries informed no choice; section 6
gives the lift on them [clean_holdout]. Three activity labels have a single scored row (waiting on weather, cut, rig up and
down) and one has four [fragile_labels]; that makes activity macro-F1 on 400 rows fragile, so the
activity headline is accuracy.

## 3. Teacher rounds

GLM-5.3 (low thinking) is the teacher. Its prompt (the job description) was written in two rounds,
each scored twice on the 400 rows to measure the run-to-run noise [methods]:

| Round | What changed | Activity accuracy (two runs) | Problem F1 (two runs) | Cost, both tasks (section 11) |
| --- | --- | --- | --- | --- |
| 1 | Label definitions from the most distinctive words per label | 0.427, 0.425 | 0.390, 0.392 | $6.56 |
| 2 | Every boundary stated, the crew codes inside `other` listed; two crew conventions for problems | 0.505, 0.505 | 0.403, 0.373 | $6.56 |

Round 2 was kept and frozen: activity gained 8 points against a run spread under 1 point; problem
F1 stayed within the noise while accuracy rose from 0.71 to 0.77. The two round-2 runs agree on
80.25% of activity rows and 94.25% of problem rows [teacher_runs_agreement].

## 4. Training iterations

Each iteration changed one thing against the one before. Scores on the 400 rows [methods]:

| Step | Change | Student | Activity accuracy / macro-F1 | Problem F1 (MCC) | Cost, both tasks (section 11) |
| --- | --- | --- | --- | --- | --- |
| Iteration 1 | Train on real crew labels, capped per label (6,338 activity and 5,341 problem rows, per the run logs) | Qwen3-0.6B | 0.448 / 0.428 | 0.400 (0.292) | $0.42 |
| Iteration 1 | Same data | Qwen3.5-0.8B | 0.537 / 0.497 | 0.435 (0.340) | $0.42 |
| Iteration 2 | Remove the cap: every real training entry, 19,490 rows | Qwen3-0.6B | 0.640 / 0.602 | 0.390 (0.361), **shipped problem model** | $1.35 |
| Iteration 2 | Same data | Qwen3.5-0.8B | 0.603 / 0.573 | 0.439 (0.420) | $1.35 |
| Sweep | Every real row plus 500 synthetic rows (19,990 rows) | Qwen3-0.6B | 0.637 / 0.662, **shipped activity model** | n/a | not recorded |

Removing the cap was the largest single gain (activity accuracy 0.448 to 0.640 for the 0.6B
student). The 0.6B student was kept for both tasks because no larger student beats it beyond the
training noise and it is the size that fits the phone (Ablation below). Training noise, measured
by training the same data twice: 3.3 points of activity accuracy (0.640 and 0.608), 7.1 points of
problem F1 (0.439 and 0.368, the 0.8B student) [methods].

**The data-mix sweep.** The question: how much teacher-written data should sit next to the crews'
labels? The same student was trained on a ladder of mixes, each scored on the 400 rows. The
synthetic rows come from one 3,000-row generation per task on the all-real dataset (3,009 activity
and 3,040 problem rows kept, per the run logs), so the mixes differ only in how many rows they use.
The rule, fixed before the results: a mix counts as better only if it beats every real row by more
than the training noise. These points are measurements, not steps of the shipped lineage, which
only ever added rows [methods]:

| Training data | Activity, Qwen3-0.6B: accuracy / macro-F1 | Problem, Qwen3.5-0.8B: F1 (precision), MCC |
| --- | --- | --- |
| 1,500 real rows | 0.450 / 0.468 | 0.239 (0.306), 0.150 |
| 5,000 real rows | 0.525 / 0.492 | 0.326 (0.467), 0.268 |
| Every real row, two runs | 0.640 / 0.602 and 0.608 / 0.576 | 0.439 (0.692), 0.420 and 0.368 (0.700), 0.370 |
| 1,500 synthetic rows | 0.368 / 0.291 | 0.314 (0.216), 0.168 |
| Every synthetic row | 0.398 / 0.300 | 0.278 (0.202), 0.119 |
| Every real row plus 500 synthetic, two runs for activity | 0.637 / 0.662 and 0.618 / 0.621 | 0.375 (0.625), 0.353 |
| Every real row plus 1,500 synthetic | 0.615 / 0.591 | 0.462 (0.818), 0.472 |
| Every real row plus every synthetic row | 0.593 / 0.560 | 0.390 (0.714), 0.390 |

What it settled: real labels stay the base. More real rows kept helping up to every row (activity
0.450, 0.525, 0.640), synthetic-only students score lowest on activity and flag problems with the
lowest precision (0.20 to 0.22), and 1,500 or more synthetic rows on top of every real row lower
activity accuracy. On problems no mix beats every real row by more than the 7-point noise. The
500-row top-up was kept for activity; section 10 shows its gain rests on three test rows.

## 5. Synthetic data and teacher bias

**What was generated.** The teacher wrote synthetic rows from seed rows of the training wells (40
per activity label, 100 per problem label), steered by mutators (which label or problem case, how much context)
and filtered by a validator (the same teacher re-labels each row and rejects disagreements,
non-labels and malformed inputs). Configs: `distil/<task>/config.yaml`; runs:
`distil/runs/*/synthetic-data-generation-train/`. Each mutator adds one line, "Generated examples
should be ...", to every generation prompt: for activity, the label (16 values, uniform) and the
context (two earlier entries, one, none, or all upper case, weighted 4 : 2 : 1 : 1); for problems,
the case (8 values weighted to equipment failure, stuck pipe, losses or a kick, a failed operation,
a routine-looking step inside a problem stretch, and three kinds of ok entry). A 128-row smoke run
came before the first 1,500-row generation of each task; the 3,000-row generations for the
data-mix sweep went straight to the full run (per the run logs).

**The controls that already exist.**

1. Real crew labels are the base. Both shipped students learn from all 19,490 real training rows;
   the shipped problem model was trained on real rows only (Dataset ea6bde64 in
   `distil/runs/problem/log.md`), so it never saw a teacher-written row.
2. The synthetic share is capped. The shipped activity model was trained on
   `data/mixes/activity/real-all-syn-500`: 19,490 real rows plus 500 generated rows, 2.5% of 19,990
   (`distil/runs/activity/log.md`, model 0fa3da26). A larger share lowered accuracy (every real row
   plus 1,500 synthetic: 0.615; plus 3,009: 0.593) [methods].
3. The validator. It is the teacher itself, so it cannot catch the teacher's own habits; it did let
   one malformed row into the shipped activity mix (1 of 19,990 rows,
   [changes-required.md](changes-required.md) item 2).

**Does the student repeat the teacher's mistakes?** A teacher mistake here is a row where both
round-2 teacher runs give the same wrong label: the kind of mistake its generated rows would carry.
On those rows we count how often a model gives the teacher's wrong label, the crew's label, or a
third label, and compare with models that never saw the teacher's output: TF-IDF (word-weight
features with logistic regression) trained on the crews' labels (the chance rate of sharing a mistake on a hard row) and, for activity, the same
Qwen3-0.6B trained on every real row and no generated row [teacher_errors]:

| Task | Model | Teacher mistakes | Repeats the teacher | Gives the crew label | Another label | Paired test against the student (exact McNemar) |
| --- | --- | --- | --- | --- | --- | --- |
| Activity | Shipped student (laptop) | 141 | 54 (38%) | 60 (43%) | 27 (19%) | |
| Activity | Same Qwen3-0.6B, every real row, no generated rows (laptop) | 141 | 50 (35%) | 58 (41%) | 33 (23%) | 15 against 11, p = 0.56 |
| Activity | TF-IDF trained on the crews' labels | 141 | 43 (30%) | 56 (40%) | 42 (30%) | 26 against 15, p = 0.12 |
| Activity | GPT-6.1 Terra, zero-shot, same prompt | 141 | 110 (78%) | 12 (9%) | 19 (13%) | 6 against 62, p = 8.2e-13 |
| Problem | Shipped student (laptop), trained on real rows only | 80 | 30 (38%) | 50 (62%) | 0 | |
| Problem | TF-IDF trained on the crews' labels | 80 | 31 (39%) | 49 (61%) | 0 | 4 against 5, p = 1.0 |
| Problem | GPT-6.1 Terra, zero-shot, same prompt | 80 | 70 (88%) | 10 (12%) | 0 | 0 against 40, p = 1.8e-12 |

The shipped activity student repeats 38% of the teacher's consistent mistakes. The same student
trained without a single teacher-written row repeats 35%, and the difference is not significant
(p = 0.56), so the 500 generated rows did not teach it the teacher's mistakes. Both repeat more
than TF-IDF (30%; p = 0.12 against the student, not significant), as a language model reads an
entry the way the teacher does. The problem student, which never saw a teacher-written row,
repeats the teacher as often as TF-IDF (38% against 39%). Zero-shot large models given the same
prompt share 78% to 88% of the teacher's mistakes: those mistakes come from reading the written
definitions, which is what training on the crews' labels avoids. Per teacher run: [teacher_errors.*.per_teacher_run].

## 6. Evaluation

All on the same 400 test-well rows, against the crews' labels, with 95% percentile bootstrap
intervals (1,000 resamples, seed 20261128) and exact McNemar tests on per-row correctness
[bootstrap].

**Lift over the base model (the headline).** The base is the same Qwen3-0.6B before training, run
on the laptop with the same prompt and grammar [lift]:

| Task | Metric | Base (before training) | Teacher GLM-5.3 (mean of 2 runs) | FieldMind on the laptop [95% CI] | Lift, student minus base [95% CI] | Exact McNemar p |
| --- | --- | --- | --- | --- | --- | --- |
| Activity | Accuracy | 0.325 | 0.505 | **0.655** [0.608, 0.700] | **+0.330** [+0.265, +0.390], +102% | 8.1e-22 |
| Problem | MCC | -0.028 | 0.271 | **0.351** [0.186, 0.488] | **+0.379** [+0.188, +0.569] | 1.6e-56 |

The base model answers `other` for 323 of the 400 activity entries and `problem` for 384 of the
400 problem entries (problem accuracy 0.165) [base_answers]. Training doubles activity accuracy and turns a
problem detector with no skill (MCC below zero) into one with the skill of the best large model.

For problems the headline metric is the Matthews correlation coefficient (MCC). It is 0 for any
constant or random detector whatever the problem rate; accuracy is not (answering "ok" everywhere
scores 0.86) and neither is F1 (answering "problem" everywhere scores 0.25 at a 14% problem rate,
and the base model scores 0.24 that way). The McNemar p-value for problems is dominated by the 344
ok rows, so read the MCC interval first.

**Clean holdout: the test-well entries that informed no choice** [clean_holdout]. The 2,638
test-well entries outside the 400 scored rows, scored with the same laptop files, prompt and
grammar (`rows_sha256`
`5076ef27432b3f392e5144e641d23370cdb07ef32c0799dab81255cae28b79f3`). Only FieldMind, the base model and TF-IDF
have predictions there; the teacher and the large models were scored on the 400 rows only.

| Method, 2,638 entries | Activity accuracy [95% CI] | Activity macro-F1 [95% CI] | Problem MCC [95% CI] | Problem F1 [95% CI] | Precision | Recall |
| --- | --- | --- | --- | --- | --- | --- |
| Qwen3-0.6B before training (laptop) | 0.331 [0.313, 0.349] | 0.092 [0.085, 0.098] | 0.014 [-0.024, 0.046] | 0.225 [0.207, 0.246] | 0.127 | 0.979 |
| TF-IDF + logistic regression | 0.562 [0.543, 0.580] | 0.527 [0.503, 0.550] | 0.347 [0.293, 0.401] | 0.408 [0.359, 0.459] | 0.498 | 0.345 |
| **FieldMind on the laptop (Q8_0)** | **0.605 [0.588, 0.623]** | **0.578 [0.553, 0.601]** | **0.395 [0.339, 0.450]** | **0.410 [0.354, 0.465]** | 0.660 | 0.297 |

| Comparison, 2,638 entries | Activity accuracy [95% CI] | Exact McNemar p | Problem MCC [95% CI] | Exact McNemar p |
| --- | --- | --- | --- | --- |
| **Lift: FieldMind minus base** | **+0.275 [+0.250, +0.300]**, +83% | 6.0e-96 | **+0.381 [+0.319, +0.450]** | below 1e-300 (stored as 0) |
| FieldMind minus TF-IDF | +0.044 [+0.024, +0.064] | 8.5e-6 | +0.048 [-0.016, +0.115] | 0.001 |

Against the 400 rows, the activity lift is smaller (+0.275 against +0.330) and the problem lift the
same (+0.381 against +0.379). The student still beats TF-IDF on activity (macro-F1 +0.051 [+0.027,
+0.076] as well) and ties it on problem MCC, with higher precision (+0.162 [+0.086, +0.238]). The
McNemar tests are on per-entry correctness, so for problems they are dominated by the ok entries.

**Every method on activity** [methods.activity, comparisons.activity]:

| Method | Accuracy [95% CI] | Macro-F1 [95% CI] | Answers outside the labels | FieldMind laptop minus method, accuracy [95% CI] | Exact McNemar p |
| --- | --- | --- | --- | --- | --- |
| Majority class | 0.268 [0.228, 0.312] | 0.026 [0.024, 0.034] | 0 | +0.388 [+0.325, +0.448] | 5.7e-27 |
| TF-IDF + logistic regression | 0.560 [0.507, 0.608] | 0.533 [0.492, 0.620] | 0 | +0.095 [+0.048, +0.145] | 1.8e-4 |
| Qwen3-0.6B before training (laptop) | 0.325 [0.280, 0.375] | 0.089 [0.077, 0.118] | 0 | +0.330 [+0.265, +0.390] | 8.1e-22 |
| Gemma 3 1B, no training (laptop) | 0.115 [0.085, 0.145] | 0.081 [0.061, 0.116] | 0 | | |
| Gemma 3 4B, no training (laptop) | 0.258 [0.217, 0.300] | 0.187 [0.158, 0.246] | 0 | | |
| GLM-5.3 teacher, run 1 | 0.505 [0.455, 0.555] | 0.427 [0.378, 0.519] | 0 | +0.150 [+0.100, +0.203] | 3.8e-8 |
| GLM-5.3 teacher, run 2 | 0.505 [0.455, 0.555] | 0.441 [0.383, 0.526] | 0 | +0.150 [+0.102, +0.205] | 2.1e-8 |
| GPT-6.1 Terra | 0.520 [0.470, 0.573] | 0.496 [0.416, 0.569] | 0 | +0.135 [+0.083, +0.188] | 1.1e-6 |
| Kimi K3.1 Pro | 0.495 [0.445, 0.545] | 0.449 [0.393, 0.539] | 0 | +0.160 [+0.110, +0.212] | 9.6e-9 |
| Claude Sonnet 5.5 | 0.412 [0.360, 0.463] | 0.456 [0.377, 0.515] | 111 | +0.242 [+0.188, +0.295] | 2.6e-17 |
| FieldMind on the platform | 0.637 [0.590, 0.685] | 0.662 [0.570, 0.704] | 0 | +0.018 [-0.007, +0.043] | 0.23 |
| **FieldMind on the laptop (Q8_0)** | **0.655 [0.608, 0.700]** | **0.627 [0.538, 0.688]** | 0 | | |

The 0.6B student beats every large model on activity, its teacher included, and the difference
against the best of them (GPT-6.1 Terra, +13.5 points) is significant. Answers that are not a
label count as wrong; the large models ran zero-shot with the same prompt (GLM-5.3 and Kimi at low
reasoning effort, GPT-6.1 Terra and Claude at their default), and only Claude answered in prose.

**Every method on problems** [methods.problem, comparisons.problem]:

| Method | Precision | Recall | F1 [95% CI] | MCC [95% CI] | FieldMind laptop minus method, MCC [95% CI] |
| --- | --- | --- | --- | --- | --- |
| Majority class | 0.000 | 0.000 | 0.000 | 0.000 | +0.351 [+0.186, +0.488] |
| Keyword rules (entry only) | 0.286 | 0.286 | 0.286 [0.180, 0.392] | 0.169 [0.056, 0.292] | +0.181 [+0.008, +0.337] |
| TF-IDF + logistic regression | 0.529 | 0.321 | 0.400 [0.262, 0.530] | 0.342 [0.196, 0.486] | +0.009 [-0.150, +0.154] |
| Qwen3-0.6B before training (laptop) | 0.138 | 0.946 | 0.241 [0.191, 0.296] | -0.028 [-0.144, 0.072] | +0.379 [+0.188, +0.569] |
| Gemma 3 1B, no training (laptop) | 0.139 | 0.982 | 0.243 [0.191, 0.299] | -0.048 [-0.196, 0.041] | |
| Gemma 3 4B, no training (laptop) | 0.159 | 0.911 | 0.271 [0.214, 0.333] | 0.112 [0.037, 0.176] | |
| GLM-5.3 teacher, run 1 | 0.323 | 0.536 | 0.403 [0.305, 0.494] | 0.290 [0.179, 0.396] | +0.061 [-0.088, +0.198] |
| GLM-5.3 teacher, run 2 | 0.298 | 0.500 | 0.373 [0.271, 0.471] | 0.252 [0.138, 0.363] | +0.099 [-0.053, +0.247] |
| GPT-6.1 Terra | 0.326 | 0.536 | 0.405 [0.305, 0.503] | 0.293 [0.184, 0.405] | +0.058 [-0.084, +0.189] |
| Kimi K3.1 Pro | 0.372 | 0.571 | 0.451 [0.345, 0.544] | 0.350 [0.231, 0.455] | +0.001 [-0.148, +0.138] |
| Claude Sonnet 5.5 | 0.286 | 0.607 | 0.389 [0.297, 0.480] | 0.273 [0.169, 0.373] | +0.078 [-0.063, +0.198] |
| FieldMind on the platform | 0.615 | 0.286 | 0.390 [0.243, 0.519] | 0.361 [0.211, 0.493] | -0.010 [-0.072, +0.050] |
| **FieldMind on the laptop, model alone** | **0.593** | 0.286 | 0.386 [0.234, 0.511] | 0.351 [0.186, 0.488] | |

Per entry, the problem model ties the best large model (Kimi K3.1 Pro: MCC difference +0.001;
F1 0.386 against 0.451) with higher precision and lower recall. The crews flag whole stretches of
time, so no method does well per entry; the event scores in section 7 describe real use better.
On these 400 rows the shipped detector (model at 0.25 or a safety term) has precision 0.419,
recall 0.321 and F1 0.364 [0.234, 0.476] [events.rows_400].

**Contestants: score, speed, size, cost, offline** [contestants]. Laptop speed is median and 95th
percentile per entry, one request at a time, warm, with the file size. Cost per 1,000 entries for
the cloud models is the recorded evaluation spend divided by the rows scored (per model costs were
not recorded, so the teacher and the frontier group each get one average); local models have no
marginal cost.

| Contestant | Activity accuracy | Activity macro-F1 | Problem F1 | Precision | Recall | Laptop median / p95 per entry (activity; problem) | File | Cost per 1,000 entries | Offline |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Keyword rules | n/a | n/a | 0.286 | 0.286 | 0.286 | not timed | none | none | yes |
| Majority class | 0.268 | 0.026 | 0.000 | 0.000 | 0.000 | not timed | none | none | yes |
| TF-IDF + logistic regression | 0.560 | 0.533 | 0.400 | 0.529 | 0.321 | not timed | not stored | none | yes |
| Qwen3-0.6B before training | 0.325 | 0.089 | 0.241 | 0.138 | 0.946 | 32 / 67 ms; 29 / 44 ms | 767 MiB | none | yes |
| Gemma 3 1B, no training | 0.115 | 0.081 | 0.243 | 0.139 | 0.982 | 92 / 131 ms; 68 / 93 ms | 1,020 MiB | none | yes |
| Gemma 3 4B, no training | 0.258 | 0.187 | 0.271 | 0.159 | 0.911 | 284 / 393 ms; 244 / 329 ms | 2,374 MiB | none | yes |
| GLM-5.3, the teacher (2 runs) | 0.505, 0.505 | 0.427, 0.441 | 0.403, 0.373 | 0.323, 0.298 | 0.536, 0.500 | cloud | not public | $4.10 | no |
| GPT-6.1 Terra | 0.520 | 0.496 | 0.405 | 0.326 | 0.536 | cloud | not public | $8.12 (group average) | no |
| Kimi K3.1 Pro | 0.495 | 0.449 | 0.451 | 0.372 | 0.571 | cloud | not public | $8.12 (group average) | no |
| Claude Sonnet 5.5 | 0.412 | 0.456 | 0.389 | 0.286 | 0.607 | cloud | not public | $8.12 (group average) | no |
| FieldMind on the platform | 0.637 | 0.662 | 0.390 | 0.615 | 0.286 | not used | n/a | not measured | no |
| **FieldMind on the laptop** | **0.655** | **0.627** | **0.386** | **0.593** | 0.286 | **43 / 87 ms; 29 / 44 ms** | **610 MiB each** | **none** | **yes** |

Every row was scored on the same 400 rows (`rows_sha256` in [contestants] and [lift]). The cloud
costs come from the recorded spend (section 11): four 400-row GLM-5.3 runs cost $6.56, and six
400-row runs of GPT-6.1 Terra, Kimi K3.1 Pro and Claude Sonnet 5.5 together cost $19.48; they
include whatever the platform bills around an evaluation. Local models have no marginal cost on a
laptop the crew already has. Laptop timings: one request at a time, warm, load average 3.4 to 7.9
[laptop_load_average_1_min]
on a shared laptop (Gemma 3 4B ran at the highest load), so they are upper bounds.

![Activity macro-F1 and problem F1 per contestant](figures/contestants.png)

On all 3,038 test-well entries, where every entry has a prediction [contestants test_wells]:

| Method | Activity accuracy | Activity macro-F1 | Problem F1 | Problem precision | Problem recall |
| --- | --- | --- | --- | --- | --- |
| Majority class | 0.282 | 0.028 | 0.000 | 0.000 | 0.000 |
| Keyword rules | n/a | n/a | 0.244 | 0.241 | 0.247 |
| TF-IDF + logistic regression | 0.562 | 0.529 | 0.407 | 0.502 | 0.342 |
| **FieldMind on the laptop, model alone** | **0.612** | **0.581** | **0.406** | **0.650** | 0.296 |

On every test-well entry the activity student scores 0.612, lower than on the 400-row sample
(0.655) and still 5 points above TF-IDF; macro-F1 there (0.581) does not rest on single rows.

**Ablation: what each choice bought** [ablation]:

| Choice | Variant | Student | Activity accuracy / macro-F1 | Problem F1 (MCC) | Laptop median per entry | File |
| --- | --- | --- | --- | --- | --- | --- |
| Size | every real row | **Qwen3-0.6B** | **0.640 / 0.602** | 0.390 (0.361) | 43 ms activity, 29 ms problem | **610 MiB** |
| Size | every real row | Qwen3.5-0.8B | 0.603 / 0.573 | 0.439 (0.420) | 40 ms problem (iteration-1 file) | 774 MiB |
| Size | every real row | Qwen3-1.7B | 0.575 / 0.536 | 0.380 (0.365) | no local file | |
| Size | every real row | Qwen3.5-2B | 0.635 / 0.605 | 0.457 (0.402) | no local file | |
| Data | synthetic only (seeds plus 1,500 generated) | Qwen3.5-0.8B | 0.385 / 0.348 | 0.304 (0.158) | | |
| Data | real rows capped per label | Qwen3-0.6B | 0.448 / 0.428 | 0.400 (0.292) | | |
| Data | real rows capped per label | Qwen3.5-0.8B | 0.537 / 0.497 | 0.435 (0.340) | | |
| Data | capped real plus 1,500 synthetic | Qwen3.5-0.8B | 0.542 / 0.559 | 0.448 (0.355) | | |
| Data | **every real row** | **Qwen3-0.6B** | 0.640 / 0.602 | **0.390 (0.361), shipped** | | |
| Data | every real row | Qwen3.5-0.8B | 0.603 / 0.573 | 0.439 (0.420) | | |
| Data | **every real row plus 500 synthetic** | Qwen3-0.6B (activity), Qwen3.5-0.8B (problem) | **0.637 / 0.662, shipped** | 0.375 (0.353) | | |
| Quantisation | F16 | Qwen3-0.6B | 0.6575 / 0.650 | 0.386 (0.351) | 49 ms, 33 ms | 1,143 MiB |
| Quantisation | **Q8_0 (shipped)** | Qwen3-0.6B | 0.6525 / 0.624 | 0.386 (0.351) | 43 ms, 29 ms | **610 MiB** |
| Quantisation | Q6_K | Qwen3-0.6B | 0.645 / 0.652 | 0.415 (0.391) | 38 ms, 27 ms | 472 MiB |
| Quantisation | Q5_K_M | Qwen3-0.6B | 0.645 / 0.631 | 0.375 (0.353) | 39 ms, 28 ms | 424 MiB |
| Quantisation | Q4_K_M | Qwen3-0.6B | 0.6575 / 0.636 | 0.395 (0.372) | 37 ms, 26 ms | 378 MiB |

Size and data rows are the platform's predictions; quantisation rows are our laptop runs of the
shipped models (Q8_0 here is our re-run, 0.6525, against 0.655 for the stored laptop file; the two
agree on 399 of 400 rows). The 0.6B timing in the size rows is the shipped file, same
architecture.

What justifies the shipped choice:

- **Size.** No larger student wins beyond the training noise (3.3 points of activity accuracy, 7.1
  points of problem F1): the 0.8B and 2B students score higher problem F1 (0.439 and 0.457
  against 0.390) but inside that noise, and lower or equal activity accuracy. The 0.6B file is
  the smallest and fastest, the size that fits the phone.
- **Data.** Every real row is the largest gain (0.6B activity 0.448 to 0.640). Synthetic rows
  alone are worse than any real-row variant, and 1,500 or more synthetic rows on top of every
  real row lower activity accuracy (section 4). The 500-row top-up leaves accuracy unchanged
  (section 10).
- **Quantisation.** Q8_0 keeps the F16 label on 97% of activity rows and 100% of problem rows at
  half the size. Q4_K_M scores the same on these rows at 378 MiB but changes about one activity
  label in seven against F16, so it was not shipped; it is an option for the phone
  ([changes-required.md](changes-required.md) item 8).

## 7. The problem detector: threshold, safety terms and events

The model alone learned the Volve crews' convention, which flags mostly equipment trouble, so it
says ok to many plain kicks, stuck pipe and losses. The app alerts when P(problem) from the model's
first token is at least 0.25 (`server/problem_threshold.json`), or when the entry names a safety
term (`server/safety_terms.json`: kicks, stuck pipe, losses, overpull with a tonnage and similar,
with drills, other senses and negations ignored). Two ignore phrases ("kicking off", "loss of
power") were removed from that list on 29 November 2026 because each occurred only in a test-well
comment; this flags one more test-well entry and changes no event count.

**How the threshold was chosen.** On four training well slots (F-5, F-7, F-9 and F-14): the highest
event recall of the model alone with at most 0.5 false-alarm events per report-day, a tie going to
the higher threshold. Event recall ties from 0.25 down, so the tie-break, not the budget, chose
0.25 (see Calibration). Repeating the
choice on our own probabilities gives 0.25 again [calibration.threshold_reproduced]. These
wells are training wells, so the choice is in-sample for the model (see Calibration).

**Events.** A crew event is a run of consecutive crew-flagged entries in one report; it is caught
when any of its entries is flagged. A false-alarm event is a run of flagged entries with no crew
flag. All 3,038 test-well entries, 244 report-days, 131 crew events [events]:

| Detector | Events caught [95% CI] | On first entry | False-alarm events | per report-day [95% CI] | Entry precision | Entry recall | Entry F1 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Model alone at 0.5 | 83 (63%) [55%, 72%] | 72 | 47 | 0.19 [0.14, 0.26] | 0.650 | 0.296 | 0.406 |
| Model alone at 0.25 | 89 (68%) [60%, 76%] | 76 | 74 | 0.30 [0.23, 0.38] | 0.540 | 0.347 | 0.422 |
| Safety terms alone | 6 (5%) [2%, 8%] | 4 | 51 | 0.21 [0.14, 0.28] | 0.100 | 0.018 | 0.031 |
| **Shipped: model at 0.25 or a safety term** | **93 (71%) [63%, 79%]** | **78** | **119** | **0.49 [0.39, 0.59]** | 0.444 | 0.360 | 0.398 |
| TF-IDF + logistic regression | 63 (48%) [40%, 56%] | 54 | 46 | 0.19 [0.14, 0.25] | 0.502 | 0.342 | 0.407 |
| Keyword rules | 63 (48%) [40%, 57%] | 50 | 234 | 0.96 [0.83, 1.10] | 0.241 | 0.247 | 0.244 |

The shipped detector catches 10 more crew events than the model alone and loses none (exact
McNemar on events 10 against 0, p = 0.002). The price is false alarms: 119 events instead of 47.
The safety terms add 65 entries the model does not flag, of which 5 are crew problems. Single-entry
events are caught 60 of 85 times, events of four or more entries 22 of 27 times. Event intervals
resample events and report-days; events in one report are correlated, so the true intervals are
somewhat wider. The large models have predictions for the 400 sampled rows only, so they have no
event score ([changes-required.md](changes-required.md) item 5).

**Hidden problems.** The shipped detector flags 175 test-well entries that the crews logged as
ok. A seeded random sample of 50 (seed 20261129, `python -m pipeline.evaluation.hidden_problems`)
was read, each with its two earlier entries, and judged: 28 describe a real downhole or equipment
problem, 18 do not, and 4 are unclear [hidden_problems]. The judgement was made by a language model
reading the text, not by a drilling engineer, so the count is indicative. Each verdict and its
one-line reason are in [results/hidden-problems.json](../results/hidden-problems.json). Three of
the real problems, quoted from the test wells (Volve data (c) Equinor and the Volve licence
partners, Equinor Open Data Licence):

- "Flow checked well, 400 l/hr static loss. Simultaneously, checked and greased PRS." (F-10, 2009)
- "Troubleshoot leak on bleed off manifold", after a failed pressure test (F-11 B, 2016)
- "Problem with tractor power supply. Had to change power supply on surface. OK." (F-11 B, 2015)

Most of the real ones are losses, pack-offs, tight hole with overpull, and tool faults the crews
did not count as non-productive time; most of the rest are routine steps next to a problem or
planned maintenance, and two are wrong term matches ("kick stand", and mud pumped to clear
lost-circulation material from the tools).

## 8. Laptop, quantisation and latency

**The laptop path.** distil labs delivers a LoRA (low-rank adaptation) adapter of rank 64 on the
attention query and value projections. `make gguf TASK=<task> SLM=<id>` downloads it with the
distil CLI (`distil slm download`), unpacks it, merges it into Qwen3-0.6B with the PEFT
(parameter-efficient fine-tuning) library (`pipeline/inference/merge_lora.py`), converts the merged
weights to an F16 GGUF file (llama.cpp's model format) with `convert_hf_to_gguf.py` and quantises
that to Q8_0 (8-bit weights) with `llama-quantize`: 639,446,880 bytes (610 MiB) per classifier.
llama-server serves each file on 127.0.0.1 with the trained system prompt (read from
`distil/<task>/job_description.json`), thinking switched off as in training, and a grammar that
allows only the labels. Every file in that
chain, from the downloaded `model.tar` to the shipped Q8_0, is recorded by sha256 in
[distil/provenance.json](../distil/provenance.json); `make check-requirements` re-hashes them,
and a rebuild from `model.tar` reproduced both shipped files byte for byte. Against the base
Qwen3-0.6B, 56 of 310 tensors differ in each shipped file, exactly the adapter's targets
([requirements.md](requirements.md), PROOF-1 to PROOF-6).

**Laptop against platform** [parity]. distil labs samples its answers (temperature 0.7, top_p 0.8
for the Qwen3 students, as `SAMPLING` in the downloaded `models/<task>/model_client.py` says); the
laptop takes the most likely label under a grammar that only allows the labels.

| Task | Rows with the same label | Laptop only right / platform only right | Exact McNemar p |
| --- | --- | --- | --- |
| Activity | 360 of 400 (90.0%) | 16 / 9 | 0.23 |
| Problem | 395 of 400 (98.75%) | 2 / 3 | 1.0 |

Neither accuracy difference is significant (activity 0.655 on the laptop against 0.637 on the
platform).

**Quantisation** [quantisation]. Our own llama-server on the laptop, the repository's client
(`pipeline.evaluation.local_eval`), the 400 rows one request at a time. Q8_0 is what ships; the
K-quants were made from the shipped F16 files with llama-quantize. (The K-quant activity files in
`models/` are byte-identical to quantisations of the earlier all-real model, slm 667f08e2, not of
the shipped one; they are scored separately under [quantisation_iteration_2].)

| Task | File | Accuracy | Activity macro-F1 or problem MCC | Same label as F16 | Same label as the platform | McNemar p against F16 | Size |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Activity | F16 | 0.6575 | 0.650 | 100% | 91.0% | 1.0 | 1,143 MiB |
| Activity | **Q8_0** | 0.6525 | 0.624 | 97.0% | 89.75% | 0.73 | **610 MiB** |
| Activity | Q6_K | 0.645 | 0.652 | 95.5% | 88.5% | 0.23 | 472 MiB |
| Activity | Q5_K_M | 0.645 | 0.631 | 90.0% | 87.75% | 0.47 | 424 MiB |
| Activity | Q4_K_M | 0.6575 | 0.636 | 85.25% | 81.75% | 1.0 | 378 MiB |
| Problem | F16 | 0.873 | 0.351 | 100% | 98.75% | 1.0 | 1,143 MiB |
| Problem | **Q8_0** | 0.873 | 0.351 | 100% | 98.75% | 1.0 | **610 MiB** |
| Problem | Q6_K | 0.880 | 0.391 | 99.25% | 99.0% | 0.25 | 472 MiB |
| Problem | Q5_K_M | 0.875 | 0.353 | 99.25% | 99.0% | 1.0 | 424 MiB |
| Problem | Q4_K_M | 0.878 | 0.372 | 99.0% | 98.25% | 0.63 | 378 MiB |

No quantisation changes accuracy significantly against F16. The problem model barely moves; the
activity model's labels drift as bits drop (85% agreement with F16 at Q4_K_M) with no loss on
these rows. The earlier all-real activity model's K-quant files behave the same way (Q4_K_M 0.600
against F16 0.625, p = 0.14) [quantisation_iteration_2].

**Latency** [latency_ms]. Our Q8_0 runs, one request at a time after one warm-up request,
default Metal path: activity median 42.7 ms, p95 87.2 ms; problem median 29.5 ms, p95 44.0 ms
(load average 4.3 to 4.6). The laptop is shared, so these are upper bounds. Phone latency was not measured for this report: the phone
now sends one request per label, and its last timing (489 ms for the problem check) predates that
change.

## 9. Leakage checks

`tests/pipeline/test_leakage.py` reads the real prepared data and every training upload (the
`distil/<task>/train*.jsonl` files, the generation outputs under `distil/runs` and the mixes in
`data/mixes`) and is skipped where the data is absent, as in CI. The uploads behind both shipped
students are required by name: `data/mixes/activity/real-all-syn-500/train.jsonl` (activity, slm
0fa3da26) and `distil/problem/train_real.jsonl` (problem, slm 2142df14). Three uploads are not
on this machine and so are not checked: the iteration-1 uploads of real rows capped per label
(that file was later rebuilt with every real row), and the outputs of the two 1,500-row
generations (G2 on the seeds, G3 on the capped real rows); none of them is behind a shipped model.
It checks that:

- every upload row has an entry to classify that the parser finds (some generated rows garble the
  mark, for example "Entry to classiffy:");
- no test-well entry is repeated, exactly or ignoring case, in any training upload, and no full
  model input either;
- the seed rows and real training rows come from training wells only, and the 400 scored rows from
  test wells only;
- no well is in both splits, sidetracks and re-entries stay with their parent, and no report has
  entries in both splits;
- the problem threshold was chosen on training wells only (`problem_alerts.validation_entries`),
  and `server/problem_threshold.json` names those wells and no test well;
- `server/glossary.json` and `server/safety_terms.json` name no test well, and every term or quoted
  example in them that occurs in test-well text also occurs in training-well text.

Existing overlap is pinned by fingerprint (a hash of the normalised text, so no Volve text is
committed) in `tests/pipeline/fixtures/known_overlap.json`, so any new overlap fails:

- 19 test-well entries (0.6%) equal an uploaded entry after removing case and punctuation, and 33
  (1.1%) have one at 0.9 or more cosine similarity over their sets of words and word pairs, all
  generic rig-floor lines such as "Performed choke drill."; 5 of these 33 are among the 400 scored
  rows, so they can move accuracy by at most 1.25 points;
- 58 test-well entries (1.9%) equal, after removing case and punctuation, an earlier-entry line
  carried by 419 training rows (training-well text the duplicate filter removed as an entry but not
  as context); 70 (2.3%) have such a line at 0.9 or more similarity [leakage].

Their removal is item 1 of [changes-required.md](changes-required.md). No term or example may
occur only in test-well text: that check has no exceptions.

## 10. Critical review

**Calibration of the problem threshold.** Reliability of P(problem) [calibration]:

| Wells | P(problem) | Entries | Crew problems | Mean P(problem) | Observed problem rate |
| --- | --- | --- | --- | --- | --- |
| Validation (training wells) | 0 to 0.05 | 4,444 | 2 | 0.003 | 0.001 |
| Validation | 0.05 to 0.1 | 113 | 4 | 0.071 | 0.035 |
| Validation | 0.1 to 0.25 | 39 | 2 | 0.147 | 0.051 |
| Validation | 0.25 to 0.5 | 26 | 13 | 0.363 | 0.500 |
| Validation | 0.5 to 0.75 | 36 | 27 | 0.642 | 0.750 |
| Validation | 0.75 to 1 | 470 | 466 | 0.962 | 0.992 |
| Test wells | 0 to 0.05 | 2,599 | 211 | 0.004 | 0.081 |
| Test wells | 0.05 to 0.1 | 98 | 20 | 0.072 | 0.204 |
| Test wells | 0.1 to 0.25 | 91 | 23 | 0.158 | 0.253 |
| Test wells | 0.25 to 0.5 | 73 | 20 | 0.351 | 0.274 |
| Test wells | 0.5 to 0.75 | 49 | 24 | 0.615 | 0.490 |
| Test wells | 0.75 to 1 | 128 | 91 | 0.946 | 0.711 |

On the four validation wells the probability looks almost perfectly
calibrated (expected calibration error 0.008), but these are training wells: the model has seen
those entries, so this is in-sample. On the test wells the error is 0.087: confident alerts are
right 71% of the time, not 95%, and 211 crew problems sit below 0.05. On the validation wells
event recall ties at 181 of 181 at every threshold from 0.25 down, and the rule sends a tie to the
higher threshold, so it picked 0.25 by that tie-break, not by the false-alarm budget: 0.25 uses
0.045 false-alarm events per report-day (15 over 334) of the 0.5 allowed, and the budget would
first bind at 0.02 (0.569) [calibration.threshold_table]. The same threshold gives the model 74
false-alarm events over 244 report-days on the test wells (0.30 per report-day). A threshold
chosen on wells the model never trained on needs one more training
([changes-required.md](changes-required.md) item 4).

**False alarms.** The shipped detector raises 0.49 false-alarm events per
report-day [0.39, 0.59] on the test wells, about one every two days, against 0.19 for the model
alone. "False" means against the crews' convention: in the hidden-problem sample above, 28 of 50
flagged crew-ok entries describe a real problem. A crew still sees each one as an alert, so the
rate is a real cost of the safety terms.

**Fragile classes.** Three labels (waiting on weather, cut, rig up and down) have one scored
row each, and each can move 400-row macro-F1 by up to 6.25 points. On the 13 labels with at least
4 scored rows, macro-F1 is 0.619 for FieldMind on the laptop, 0.610 on the platform, 0.586 for
TF-IDF, 0.488 for GPT-6.1 Terra, 0.483 for Kimi, and 0.476 and 0.466 for the two teacher runs
[fragile_labels]. On all 3,038 test-well entries the laptop student's macro-F1 is 0.581
[contestants].

**Label noise.** The scores are against the crews' own labels, which are noisy. A one-reader review
in the verification run of 28 November 2026 found the crew's activity code plainly wrong on about
4% of 50 random test entries, with a systematic habit of coding trips as drilling, and about a
third of the shipped models' errors are entries whose label only follows from the surrounding
stretch of the report (not recomputed by `make evaluate`; notes in the git-ignored
`logs/verification/part1-data.md`). No test label was changed.

**Is the 500-row synthetic top-up justified?** Two training runs of each mix [synthetic_top_up]: every real row scores
0.640 and 0.608 accuracy (mean 0.624), every real row plus 500 synthetic rows 0.637 and 0.618
(mean 0.628). Macro-F1 rises from a mean of 0.589 to 0.642, but on the 13 labels with at least 4
scored rows the means are 0.604 and 0.611: the gain sits in the three single-row labels (cut,
waiting on weather, rig up and down). The top-up does not hurt and does not copy the teacher's
mistakes (section 5), but the evidence for keeping it is three test rows; dropping it is a free
option ([changes-required.md](changes-required.md) item 3).

## 11. Cost

The spend was read from the distil labs platform at 16:40 on 28 November 2026 and not updated after
that, so the later runs (the data-mix sweep and its 3,000-row generations among them) are not in it
and no total is given. It was not re-checked.

| Item | Spend |
| --- | --- |
| Teacher rounds: 2 rounds of 4 runs each (2 runs per task, 400 rows a run), $6.56 a round | $13.12 |
| Large-model comparisons: first prompt $10.66, frozen prompt with Kimi K3.1 Pro $19.48 | $30.14 |
| Synthetic data smoke runs | $0.61 |
| Synthetic data generations | $13.97 |
| Trainings (the four iteration 1 and 2 students in section 4) | $3.54 |

A retrain of one Qwen3-0.6B student on every real row costs about $1.35 for both tasks, the figure
the estimates in [changes-required.md](changes-required.md) use.

## 12. Iteration 3: an aimed top-up for the problem model (29 November 2026, not shipped)

**Why.** The problem model alone says ok to most plain kicks and overpull (section 7) because the
crews flag mostly equipment trouble [crew_convention]. Counted with the safety-term matcher of
`server/safety.py` (whole words, drills and other senses of a word left out, negations ignored,
overpull only at 20 tonnes or more and not when a tool is being set or tested), the crews in the
training wells labelled ok 71% of the entries with an overpull (54 of 76), 81% of those with a
well control term such as a kick, influx, gain or shut-in (88 of 108), 56% of those with a stuck
pipe term (69 of 124) and 77% of those with a loss term (214 of 277). The word "kick" itself
appears in only 3 such entries; counted as a plain word it appears in 50 entries, 47 of them ok,
but most of those are kick drills and kicked-off sidetracks, so that 94% says little. The safety
terms cover the gap today at the cost of false alarms. The question: can a few hundred teacher-written rows aimed at kicks, stuck
pipe, losses and overpull teach the model itself to flag them, without losing what it learned
from the crews?

**What changed.** One generation on the all-real Dataset (ea6bde64), with new generation
instructions, validator and mutator, and the trained system prompt unchanged
([distil/problem/aimed/](../distil/problem/aimed/); a test checks that its task description and
judge equal the shipped ones). The mutator `case` has 11 values written by hand from the task
description's categories: five problem cases (a kick or well control event; stuck pipe or
overpull given in tonnes; losses with a rate; a failed or repeated operation or test; a
routine-looking step while the two earlier entries show an unsolved problem) and six ok
look-alikes (kick, trip, BOP and choke drills; static flow checks; passed tests; planned pulls
such as confirming a packer is set; normal work; normal work after a solved problem), weighted
about 1 problem to 3 ok, adaptive. The instructions ask for the trained input format with two
earlier entries, sentence case and crew shorthand; the validator re-derives the label and rejects
rows with a non-label answer, another format, upper case, an entry that names its label, and
problem or ok rows the entries do not support. Two 128-row smoke runs were read row by row
against training-well rows; the second fixed polished prose and repeated kick wording. The full
run added 1,201 rows; a local filter (`pipeline/evaluation/aimed_mixes.py`) kept 1,187 (346
problem) after dropping rows with an upper-case line (9), another format (4) or a non-label answer
(1), and drops any row with a line that repeats a test-well or validation-slot entry (none did).
No test-well text was used for seeds, values, prompts, the validator or thresholds.

**How it was selected.** On training wells only, with the four validation slots of section 7
(F-5, F-7, F-9, F-14) left out of training, so every candidate is scored on 5,128 entries it never
saw. Three recipes, each trained twice with the shipped configuration (the second run with
`random_seed` 124): every other real training row (14,362, the control), plus the first 500 kept
aimed rows, plus the first 1,000. The rule, written in the run log before any training: an aimed
recipe must beat the control's mean entry MCC by more than the largest gap between two runs of
one recipe, with mean false alarms per report-day at most the control's plus 0.1; otherwise the
control wins and no new model is built. Each run was merged, converted and quantised to Q8_0 as
`make gguf` does and scored on the laptop, model alone at P(problem) 0.5
(`python -m pipeline.evaluation.candidates select`, copied into results/metrics.json by
`make evaluate` [selection]; 334 report-days, 181 crew events):

| Training data | Run | MCC | F1 | Precision | Recall | Events caught | False alarms per report-day |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Real rows (control) | 1 | 0.443 | 0.457 | 0.665 | 0.348 | 135 (75%) | 0.156 |
| Real rows (control) | 2 | 0.439 | 0.464 | 0.628 | 0.368 | 135 (75%) | 0.228 |
| Real plus 500 aimed | 1 | 0.416 | 0.440 | 0.610 | 0.344 | 140 (77%) | 0.228 |
| Real plus 500 aimed | 2 | 0.428 | 0.451 | 0.626 | 0.352 | 136 (75%) | 0.222 |
| Real plus 1,000 aimed | 1 | 0.443 | 0.462 | 0.650 | 0.358 | 139 (77%) | 0.192 |
| Real plus 1,000 aimed | 2 | 0.451 | 0.474 | 0.643 | 0.375 | 137 (76%) | 0.222 |

Mean MCC: control 0.441, plus 500 0.422, plus 1,000 0.447; the largest run-to-run gap is 0.012.
The 1,000-row top-up is 0.006 above the control, inside that noise, and the 500-row top-up is
below it, so neither qualifies and the control wins. Events caught rise by about 3 of 181 with
either top-up, also within the spread of the runs.

**The demo lines.** P(problem) of the model alone, each line sent with no earlier entries
(shipped model; then the two runs of each recipe):

| Line | Shipped | Control | Plus 500 | Plus 1,000 |
| --- | --- | --- | --- | --- |
| Overpull 25 tonnes, worked pipe free (docs/demo.md) | 0.001 | 0.001, 0.002 | 0.139, 0.198 | 0.973, 0.007 |
| Top drive failure, repaired | 0.996 | 0.993, 0.982 | 0.983, 0.963 | 0.939, 0.996 |
| Drilled 8 1/2 in hole | 0.000 | 0.000, 0.000 | 0.000, 0.000 | 0.000, 0.000 |
| Flow checked well, 400 l/hr static loss | 0.007 | 0.003, 0.011 | 0.046, 0.003 | 0.003, 0.018 |
| Took 2 m3 gain, shut in well (written for this check) | 0.000 | 0.000, 0.000 | 0.014, 0.005 | 0.011, 0.226 |
| Flow check positive, closed BOP (written for this check) | 0.003 | 0.001, 0.005 | 0.002, 0.001 | 0.079, 0.475 |
| Pipe stuck, jarred, no movement (written for this check) | 0.473 | 0.956, 0.874 | 0.986, 0.902 | 0.981, 0.985 |
| Lost total returns, losses 15 m3/hr (written for this check) | 0.952 | 0.795, 0.995 | 0.993, 0.992 | 0.998, 0.997 |
| Held kick drill (ok look-alike) | 0.002 | 0.000, 0.001 | 0.001, 0.004 | 0.002, 0.001 |
| Flow checked well, static (ok look-alike) | 0.004 | 0.001, 0.001 | 0.001, 0.000 | 0.001, 0.001 |
| BOP pressure test ok (ok look-alike) | 0.001 | 0.004, 0.004 | 0.001, 0.005 | 0.001, 0.000 |

The top-up moves kicks and overpull in single runs only (overpull 0.973 in one run of the
1,000-row recipe and 0.007 in the other): the 291 aimed problem rows in that recipe do not
outweigh the crew rows that call the same wording ok (54 of the 76 training-well entries with an
overpull of 20 tonnes or more). The look-alikes stay ok in every run.

**Result.** Not shipped, by the rule fixed in advance. No model was trained on every well, the
test wells were not scored, and no serving file changed; the shipped problem model and the safety
terms stay as in section 7. A side result: on the control runs, which never trained on the
validation slots, the existing threshold rule picks 0.15 rather than the shipped 0.25, and at 0.25
the model alone raises 0.30 and 0.37 false alarms per report-day there, close to the 0.30 the
shipped model raises on the test wells ([changes-required.md](changes-required.md) item 4).

**Cost.** Quoted by `--dry-run` before each job: two smoke runs $0.30 each, the generation $2.73,
the six trainings $0.49 to $0.51 each ($3.00), $6.33 in all. The balance fell from $229.38 to
$226.41 by the end of the work; the platform may still bill the rest. Run log:
`distil/runs/problem/log.md`, section "Memorable workstream 1".

## Reproduce

```bash
make data                                   # prepared data (needs make raw-data)
python -m pipeline.evaluation.local_runs --port <free port> --out logs/evaluation
make evaluate                               # tables to the terminal, results/metrics.json
python -m pytest -q tests/pipeline/test_leakage.py
<python with matplotlib> -m pipeline.evaluation.chart   # docs/figures/contestants.png
```

The distil labs predictions (`distil/runs`) and the verification's base-model runs
(`logs/verification/work/metrics`) are git-ignored downloads; `make evaluate` names every missing
file and stops. `results/metrics.json` also records the sha256 of every input [inputs].
