# Dataset and models

FieldMind runs two small classifiers. One gives an entry of a daily drilling report its activity
code (16 labels); the other says whether the entry belongs to a problem (problem or OK). Both are
Qwen3-0.6B students (0.6 billion parameters) trained with distil labs. This page covers the data,
the split, how the models were trained and chosen, how they were scored, and what the scores do
not show.

Every measured number comes from the make evaluate command, which recomputes it from the raw data
and prediction files and writes [results/metrics.json](../results/metrics.json); the section name
of that file is given in brackets, for example [lift]. Settings come from the code and configs;
the training history comes from the distil labs run logs (distil/runs, kept on the build laptop,
not in git); costs come from the spend read on the distil labs platform.

**Terms.** Precision is the share of flagged entries that are crew problems; recall is the share of
crew problems that are flagged; F1 is their balance (harmonic mean). Macro-F1 averages the F1 of
each activity label over the 16 labels, so rare labels count as much as common ones. MCC, the
Matthews correlation coefficient, scores a yes or no detector from -1 to 1, with 0 for any constant
or random guess. An interval in square brackets is a 95% bootstrap interval. The exact McNemar test
compares two models on the same rows by counting the rows only one of them gets right; p is its
p-value. TF-IDF (term frequency times inverse document frequency) with logistic regression is a
word-weight classifier trained on the crews' labels, the strongest classic baseline. LoRA (low-rank
adaptation) is the small set of extra weights distil labs trains. GGUF is llama.cpp's model file
format; F16 stores the weights at 16 bits, Q8_0 (the shipped files) at 8 bits, and Q6_K, Q5_K_M and
Q4_K_M at about 6, 5 and 4 bits. MiB is a mebibyte (1,048,576 bytes); sha256 is a file fingerprint.

```mermaid
flowchart TD
    RAW["Volve daily drilling reports<br/>1,759 reports, 23,447 crew-labelled entries"] --> PREP["Clean and add context<br/>each entry with the 2 entries before it"]
    PREP --> SPLIT{"Split by whole well"}
    SPLIT -->|"F-10 and F-11 with sidetracks"| TEST["Test wells: 3,038 entries<br/>never trained on"]
    SPLIT -->|"every other well"| TRAIN["Training wells: 19,490 entries"]
    TEST --> S400["400 scored rows<br/>scored every method and guided choices"]
    TEST --> CLEAN["2,638 other entries<br/>informed no choice"]
    TRAIN --> TEACHER["Teacher GLM-5.3<br/>2 prompt rounds"]
    TRAIN --> SYN["Synthetic rows<br/>teacher writes, validator filters"]
    TRAIN --> STUDENT["distil labs training<br/>Qwen3-0.6B with LoRA"]
    SYN -->|"500 rows, activity only"| STUDENT
    TRAIN --> VAL["4 training wells<br/>problem threshold"]
    STUDENT --> GGUF["Merge, convert to GGUF, quantise to Q8_0<br/>610 MiB per classifier"]
    GGUF --> APP["Laptop and phone<br/>same files and rules"]
    VAL --> APP
    S400 -.->|"score"| EVAL["Evaluation"]
    CLEAN -.->|"score"| EVAL
```

## The dataset

**Source and licence.** The Volve daily drilling reports published by Equinor, through the Hugging
Face dataset bengsoon/volve_daily_drilling_report at a pinned revision (the make raw-data command).
Volve data © Equinor and the Volve licence partners, under the Equinor Open Data Licence; the
Hugging Face dataset card lists CC BY 4.0 (Creative Commons Attribution), and the data may not be
sold. The dataset is not in the repository; this page quotes a few short entries under that
attribution.

**Counts** [data.preparation]. 1,759 reports hold 23,447 entries, each written by the crew with an
activity code and a state. Cleaning drops 8 entries shorter than 8 characters. After the split, 188
training entries that repeat a test-well comment (ignoring case) are removed, and 723 repeated
comments inside a split (659 training, 64 test). 22,528 entries from 1,718 reports remain: 19,490
in training wells and 3,038 in test wells.

**Labels** [data]. The activity label is the crew's code for the 15 most frequent codes in the
training wells, and "other" for the rest: 16 labels. The problem label is the crew's own flag:
problem when the step failed or its detail is anything but success, OK otherwise. Problems are
12.0% of training entries, 12.8% of test-well entries and 14.0% of the 400 scored rows.

**Context.** Each entry is classified with the two entries before it in the same report, because
crews flag a whole stretch of time as a problem and an activity code depends on the operation in
progress.

## The whole-well split, and how the test wells were used

**Why whole wells.** Entries of one well share phrasing, crews and equipment; a random split would
put near copies of a test entry into training. FieldMind holds out the newest well slots until 10%
of entries are reached: F-11 (with its sidetracks F-11 A and F-11 B and the re-entry F-11 T2) and
F-10. A sidetrack always stays with its parent well, and no well, wellbore or report is in both
splits. The test wells are used only to score: never for training, thresholds, keyword lists,
prompts or examples.

**The 400 scored rows.** distil labs scores on a test file of 400 rows, a simple random sample of
the 3,038 test-well entries drawn once with seed 7 before any training. Every method on this page
is scored on these same 400 rows. They were not used for scoring alone: distil labs scored every
teacher prompt round, every training iteration, the synthetic top-ups and the student sizes on
them, and the choices of prompt round 2, the 500-row activity top-up and the 0.6B student followed
those scores. No model trained on them, but because the choices did, **the 400-row figures are
optimistic**.

**The clean set: 2,638 entries that informed no choice** [clean_holdout]. The other test-well
entries were never seen by a model or a choice. They carry the headline figures below. The teacher
and the large cloud models were run on the 400 rows only, so any comparison with them exists only
there.

## Leakage controls

The leakage test (tests/pipeline/test_leakage.py) reads the prepared data and every training upload
and checks that:

- no test-well entry is repeated, exactly or ignoring case, in any training upload, and no full
  model input either;
- the seed rows and real training rows come from training wells only, and the 400 scored rows from
  test wells only;
- no well is in both splits, sidetracks and re-entries stay with their parent, and no report has
  entries in both splits;
- the problem threshold was chosen on training wells only, and its config names no test well;
- the glossary and the safety terms name no test well, and every term or quoted example in them that
  occurs in test-well text also occurs in training-well text.

Overlap that remains is pinned by fingerprint (a hash of the normalised text, so no Volve text is
committed), so any new overlap fails the test [leakage]: 19 test-well entries (0.6%) equal an
uploaded entry after removing case and punctuation, and 33 (1.1%) have one at 0.9 or more cosine
similarity over their words and word pairs, all generic rig-floor lines such as "Performed choke
drill."; 5 of these 33 are among the 400 scored rows, so they can move accuracy by at most 1.25
points. 58 test-well entries (1.9%) equal an earlier-entry line carried by 419 training rows. Their
removal needs a retrain ([roadmap](ROADMAP.md), item 1).

## The distil labs workflow

### Teacher rounds

GLM-5.3 (low thinking) is the teacher. Its prompt (the job description) was written in two rounds,
each scored twice on the 400 rows to measure run-to-run noise [methods]:

| Round | What changed | Activity accuracy (two runs) | Problem F1 (two runs) |
| --- | --- | --- | --- |
| 1 | Label definitions from the most distinctive words per label | 0.427, 0.425 | 0.390, 0.392 |
| 2 | Every boundary stated, the crew codes inside "other" listed, two crew conventions for problems | 0.505, 0.505 | 0.403, 0.373 |

Round 2 was kept: activity gained 8 points against a run spread under 1 point, and problem accuracy
rose from 0.71 to 0.77 while F1 stayed within the noise. The two round-2 runs agree on 80.25% of
activity rows and 94.25% of problem rows [teacher_runs_agreement].

### Training iterations

Each iteration changed one thing. Scores on the 400 rows, from the platform's predictions [methods]:

| Step | Change | Student | Activity accuracy / macro-F1 | Problem F1 (MCC) |
| --- | --- | --- | --- | --- |
| Iteration 1 | Real crew labels, capped per label | Qwen3-0.6B | 0.448 / 0.428 | 0.400 (0.292) |
| Iteration 1 | Same data | Qwen3.5-0.8B | 0.537 / 0.497 | 0.435 (0.340) |
| Iteration 2 | Remove the cap: every real training entry, 19,490 rows | Qwen3-0.6B | 0.640 / 0.602 | 0.390 (0.361), **shipped problem model** |
| Iteration 2 | Same data | Qwen3.5-0.8B | 0.603 / 0.573 | 0.439 (0.420) |
| Sweep | Every real row plus 500 synthetic rows (19,990 rows) | Qwen3-0.6B | 0.637 / 0.662, **shipped activity model** | not trained |

Removing the cap was the largest single gain (activity accuracy 0.448 to 0.640). Training the same
data twice moved activity accuracy by 3.3 points (0.640 and 0.608) and problem F1 by 7.1 points
(0.439 and 0.368, the 0.8B student): that is the noise any choice must beat.

### Synthetic data: mutators and validator

The teacher wrote synthetic rows from seed rows of the training wells (40 per activity label, 100
per problem label). Mutators steer the generation: each adds one line to the generation prompt, for
activity the label (16 values, uniform) and the context (two earlier entries, one, none, or all
upper case, weighted 4 : 2 : 1 : 1); for problems the case (8 values: equipment failure, stuck pipe,
losses or a kick, a failed operation, a routine-looking step inside a problem stretch, and three
kinds of OK entry). A validator filters the result: the same teacher re-labels each row and rejects
disagreements, answers that are not a label and malformed inputs. A 128-row smoke run, read by hand,
came before the first full generation of each task.

### The data-mix sweep

The question: how much teacher-written data should sit next to the crews' labels? The same student
was trained on a ladder of mixes, each scored on the 400 rows. The synthetic rows come from one
3,000-row generation per task (3,009 activity and 3,040 problem rows kept, per the run logs). The
rule, fixed before the results: a mix counts as better only if it beats every real row by more than
the training noise [methods].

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

Real labels stay the base. More real rows kept helping up to every row; synthetic-only students
score lowest and flag problems with the lowest precision; 1,500 or more synthetic rows on top of
every real row lower activity accuracy; on problems no mix beats every real row beyond the 7-point
noise. The 500-row top-up was kept for activity, but its two-run mean accuracy (0.628) equals that
of every real row (0.624), and its macro-F1 gain sits in three labels with one scored row each
[synthetic_top_up]. The shipped problem model never saw a teacher-written row.

### Student size

Every real row, platform predictions on the 400 rows [ablation]:

| Student | Activity accuracy / macro-F1 | Problem F1 (MCC) |
| --- | --- | --- |
| **Qwen3-0.6B (shipped)** | **0.640 / 0.602** | **0.390 (0.361)** |
| Qwen3.5-0.8B | 0.603 / 0.573 | 0.439 (0.420) |
| Qwen3-1.7B | 0.575 / 0.536 | 0.380 (0.365) |
| Qwen3.5-2B | 0.635 / 0.605 | 0.457 (0.402) |

No larger student wins beyond the training noise, and the 0.6B file is the smallest and fastest,
the size that fits the phone.

### The aimed top-up and the crews' convention

The problem model alone says OK to most plain kicks and overpull, because the crews flag mostly
equipment trouble. Counted with the same word rules as the safety terms, the crews in the training
wells labelled as OK **71% of the entries with an overpull of 20 tonnes or more** (54 of 76) and
**81% of the entries with a kick or another well control term** such as an influx, a pit gain or a
shut-in (88 of 108) [crew_convention].

The question: can teacher-written rows aimed at kicks, stuck pipe, losses and overpull teach the
model to flag them? One generation with new instructions, validator and an 11-value case mutator
added 1,201 rows; a local filter kept 1,187. Selection used training wells only: the four
validation well slots (F-5, F-7, F-9, F-14; 5,128 entries, 334 report-days, 181 crew events) were
left out of training, and each recipe was trained twice. The rule, written in the run log before
any training: an aimed recipe must beat the control's mean MCC by more than the largest gap between
two runs of one recipe [selection].

| Training data (two runs each) | Mean MCC | Mean false alarms per report-day |
| --- | --- | --- |
| Crew rows only | 0.441 | 0.192 |
| Crew rows plus 500 aimed rows | 0.422 | 0.225 |
| Crew rows plus 1,000 aimed rows | 0.447 | 0.207 |

The largest gap between two runs of the same recipe is 0.012 MCC, so no top-up beats crew rows alone
beyond the noise. The model learns the crews' convention, and the safety layer flags what that
convention leaves out. The aimed top-up was not shipped, the test wells were not scored for it, and
no serving file changed.

## How teacher bias is controlled

1. **Real crew labels are the base.** Both shipped students learn from all 19,490 real training
   rows; the problem model learns from nothing else.
2. **The synthetic share is capped** at 500 of 19,990 rows (2.5%) for activity; larger shares
   lowered accuracy.
3. **Teacher error copying is tested.** A teacher mistake is a row where both round-2 teacher runs
   give the same wrong label: the kind of mistake its generated rows would carry. On those rows we
   count how often each model repeats the teacher's wrong label, and compare with models that never
   saw the teacher's output [teacher_errors]:

| Task | Model | Teacher mistakes | Repeats the teacher | Gives the crew label | Exact McNemar test against the student |
| --- | --- | --- | --- | --- | --- |
| Activity | Shipped student | 141 | 54 (38%) | 60 (43%) | |
| Activity | Same Qwen3-0.6B, every real row, no generated rows | 141 | 50 (35%) | 58 (41%) | 15 against 11, p = 0.56 |
| Activity | TF-IDF trained on the crews' labels | 141 | 43 (30%) | 56 (40%) | 26 against 15, p = 0.12 |
| Activity | GPT-6.1 Terra, zero-shot, same prompt | 141 | 110 (78%) | 12 (9%) | 6 against 62, p = 8.2e-13 |
| Problem | Shipped student (real rows only) | 80 | 30 (38%) | 50 (62%) | |
| Problem | TF-IDF trained on the crews' labels | 80 | 31 (39%) | 49 (61%) | 4 against 5, p = 1.0 |
| Problem | GPT-6.1 Terra, zero-shot, same prompt | 80 | 70 (88%) | 10 (12%) | 0 against 40, p = 1.8e-12 |

The shipped activity student repeats 38% of the teacher's consistent mistakes; the same student
trained without a single teacher-written row repeats 35%, a difference that is not significant, so
the 500 generated rows did not teach it the teacher's mistakes. Zero-shot large models given the
same prompt share 78% to 88% of them: those mistakes come from reading the written definitions,
which training on the crews' labels avoids.

## Evaluation method

All scores are against the crews' own labels, with 95% percentile bootstrap intervals (1,000
resamples, seed 20261128) and exact McNemar tests on per-row correctness [bootstrap]. The base model
is the same Qwen3-0.6B before training, run on the laptop with the same prompt and a grammar that
allows only the labels. The large models ran zero-shot with the same prompt; an answer that is not
a label counts as wrong. For problems the headline metric is MCC, because accuracy rewards answering
OK everywhere (0.86 on the 400 rows) and F1 rewards answering problem everywhere.

## Results

### 1. Lift on the 2,638 entries that informed no choice

[clean_holdout], laptop Q8_0 files, same prompt and grammar for every model:

| 2,638 test-well entries | Activity accuracy | Activity macro-F1 | Problem MCC | Problem precision | Problem recall |
| --- | --- | --- | --- | --- | --- |
| Qwen3-0.6B before training | 0.331 [0.313, 0.349] | 0.092 [0.085, 0.098] | 0.014 [-0.024, 0.046] | 0.127 | 0.979 |
| TF-IDF and logistic regression | 0.562 [0.543, 0.580] | 0.527 [0.503, 0.550] | 0.347 [0.293, 0.401] | 0.498 | 0.345 |
| **FieldMind on the laptop** | **0.605 [0.588, 0.623]** | **0.578 [0.553, 0.601]** | **0.395 [0.339, 0.450]** | 0.660 | 0.297 |
| **Lift over the base model** | **+0.275 [+0.250, +0.300]**, McNemar p = 6.0e-96 | | **+0.381 [+0.319, +0.450]** | | |
| FieldMind minus TF-IDF | +0.044 [+0.024, +0.064], McNemar p = 8.5e-6 | +0.051 [+0.027, +0.076] | +0.048 [-0.016, +0.115] | +0.162 [+0.086, +0.238] | |

Training nearly doubles activity accuracy and turns a problem detector with no skill into a useful
one. The student beats TF-IDF on activity and ties it on problem MCC, with higher precision.

### 2. Student against teacher and large models on the 400 rows

These rows also guided the prompt round, the top-up and the size, so read them as optimistic; they
are the only rows the teacher and the cloud models were scored on. The table shown in the demo
[lift, teacher_mean, methods]:

| | Teacher GLM-5.3 | FieldMind |
| --- | --- | --- |
| Activity accuracy | 0.505 | **0.655** |
| Activity macro-F1 | 0.434 | **0.627** |
| Problem MCC | 0.271 | **0.351** |
| Problem precision | 0.310 | **0.593** |
| Problem F1 | 0.388 | 0.386 |
| Where it runs | Cloud service only | Offline on the laptop and the phone, 610 MiB per classifier |

The teacher's scores are the mean of its two zero-shot runs. The same Qwen3-0.6B before training
scores 0.325 activity accuracy and problem MCC -0.028, so the lift on these rows is +0.330 [+0.265,
+0.390] (exact McNemar p = 8.1e-22) and +0.379 [+0.188, +0.569].

**Every method on activity** [methods.activity, comparisons.activity]:

| Method | Accuracy | Macro-F1 | FieldMind minus method, accuracy | Exact McNemar p |
| --- | --- | --- | --- | --- |
| Majority class | 0.268 [0.228, 0.312] | 0.026 | +0.388 [+0.325, +0.448] | 5.7e-27 |
| TF-IDF and logistic regression | 0.560 [0.507, 0.608] | 0.533 | +0.095 [+0.048, +0.145] | 1.8e-4 |
| Qwen3-0.6B before training | 0.325 [0.280, 0.375] | 0.089 | +0.330 [+0.265, +0.390] | 8.1e-22 |
| Gemma 3 1B, no training, on the laptop | 0.115 [0.085, 0.145] | 0.081 | | |
| Gemma 3 4B, no training, on the laptop | 0.258 [0.217, 0.300] | 0.187 | | |
| GLM-5.3 teacher, run 1 | 0.505 [0.455, 0.555] | 0.427 | +0.150 [+0.100, +0.203] | 3.8e-8 |
| GLM-5.3 teacher, run 2 | 0.505 [0.455, 0.555] | 0.441 | +0.150 [+0.102, +0.205] | 2.1e-8 |
| GPT-6.1 Terra | 0.520 [0.470, 0.573] | 0.496 | +0.135 [+0.083, +0.188] | 1.1e-6 |
| Kimi K3.1 Pro | 0.495 [0.445, 0.545] | 0.449 | +0.160 [+0.110, +0.212] | 9.6e-9 |
| Claude Sonnet 5.5 (111 answers not a label) | 0.412 [0.360, 0.463] | 0.456 | +0.242 [+0.188, +0.295] | 2.6e-17 |
| FieldMind on the distil labs platform | 0.637 [0.590, 0.685] | 0.662 | +0.018 [-0.007, +0.043] | 0.23 |
| **FieldMind on the laptop** | **0.655 [0.608, 0.700]** | **0.627** | | |

**Every method on problems** [methods.problem, comparisons.problem]:

| Method | Precision | Recall | F1 | MCC | FieldMind minus method, MCC |
| --- | --- | --- | --- | --- | --- |
| Keyword rules (entry only) | 0.286 | 0.286 | 0.286 | 0.169 [0.056, 0.292] | +0.181 [+0.008, +0.337] |
| TF-IDF and logistic regression | 0.529 | 0.321 | 0.400 | 0.342 [0.196, 0.486] | +0.009 [-0.150, +0.154] |
| Qwen3-0.6B before training | 0.138 | 0.946 | 0.241 | -0.028 [-0.144, 0.072] | +0.379 [+0.188, +0.569] |
| GLM-5.3 teacher, run 1 | 0.323 | 0.536 | 0.403 | 0.290 [0.179, 0.396] | +0.061 [-0.088, +0.198] |
| GLM-5.3 teacher, run 2 | 0.298 | 0.500 | 0.373 | 0.252 [0.138, 0.363] | +0.099 [-0.053, +0.247] |
| GPT-6.1 Terra | 0.326 | 0.536 | 0.405 | 0.293 [0.184, 0.405] | +0.058 [-0.084, +0.189] |
| Kimi K3.1 Pro | 0.372 | 0.571 | 0.451 | 0.350 [0.231, 0.455] | +0.001 [-0.148, +0.138] |
| Claude Sonnet 5.5 | 0.286 | 0.607 | 0.389 | 0.273 [0.169, 0.373] | +0.078 [-0.063, +0.198] |
| FieldMind on the distil labs platform | 0.615 | 0.286 | 0.390 | 0.361 [0.211, 0.493] | -0.010 [-0.072, +0.050] |
| **FieldMind on the laptop, model alone** | **0.593** | 0.286 | 0.386 | **0.351 [0.186, 0.488]** | |

The 0.6B student beats every large model on activity, its teacher included, and the difference
against the best of them (GPT-6.1 Terra, +13.5 points) is significant. Per entry, the problem model
ties the best large model (Kimi K3.1 Pro) with higher precision and lower recall. Crews flag whole
stretches of time, so no method does well per entry; the event scores below describe real use
better. On the 400 rows the shipped alert has precision 0.419 and F1 0.364 [0.234, 0.476]
[events.rows_400].

![Activity macro-F1 and problem F1 per contestant on the 400 scored rows](figures/contestants.png)

### 3. Problem events and false alarms

The app alerts when the model's problem probability is at least 0.25, or when the entry names a
safety term (kicks, stuck pipe, losses, overpull of 20 tonnes or more and similar, with drills,
other senses and negations ignored). The threshold was chosen on the four validation well slots, a
training-well set. A crew event is a run of consecutive crew-flagged entries in one report; it is
caught when any of its entries is flagged. A false-alarm event is a run of flagged entries with no
crew flag. All 3,038 test-well entries, 244 report-days, 131 crew events [events]:

| Detector | Events caught | False-alarm events per report-day | Entry precision | Entry recall |
| --- | --- | --- | --- | --- |
| Model alone at 0.5 | 83 (63%) [55%, 72%] | 0.193 [0.135, 0.258] | 0.650 | 0.296 |
| Model alone at 0.25 | 89 (68%) [60%, 76%] | 0.303 [0.234, 0.377] | 0.540 | 0.347 |
| Safety terms alone | 6 (5%) [2%, 8%] | 0.209 [0.139, 0.283] | 0.100 | 0.018 |
| **Shipped: model at 0.25 or a safety term** | **93 (71%) [63%, 79%]** | **0.488 [0.389, 0.586]** | 0.444 | 0.360 |
| TF-IDF and logistic regression | 63 (48%) [40%, 56%] | 0.189 [0.135, 0.246] | 0.502 | 0.342 |
| Keyword rules | 63 (48%) [40%, 57%] | 0.959 [0.828, 1.102] | 0.241 | 0.247 |

The shipped alert catches 10 more crew events than the model alone at 0.5 and loses none (exact
McNemar test on events, 10 against 0, p = 0.002), at about one false-alarm event every two
report-days. Events in one report are correlated, so the true intervals are somewhat wider.

**Hidden problems** [hidden_problems]. The shipped alert flags 175 test-well entries the crews logged
as OK. A seeded random sample of 50 was read, each with its two earlier entries: 28 describe a real
downhole or equipment problem, 18 do not and 4 are unclear. A language model made the judgement,
not a drilling engineer, so the count is indicative; each verdict is in
[results/hidden-problems.json](../results/hidden-problems.json). Two of the real ones, quoted from
the test wells: "Flow checked well, 400 l/hr static loss. Simultaneously, checked and greased PRS."
(F-10, 2009) and "Problem with tractor power supply. Had to change power supply on surface. OK."
(F-11 B, 2015). Volve data © Equinor and the Volve licence partners, Equinor Open Data Licence.

**Calibration** [calibration]. On the four validation wells the problem probability looks almost
perfectly calibrated (expected calibration error 0.008), but those are training wells, so this is
in-sample. On the test wells the error is 0.087: entries above 0.75 are crew problems 71% of the
time (91 of 128), and 211 crew problems sit below 0.05. The 0.25 threshold was picked by a
tie-break: event recall on the validation wells ties at 181 of 181 from 0.25 down.

### 4. What fixed it last time, and why it claims no match

For a problem entry the laptop finds the most similar past crew-flagged incidents from the
training-well reports. Each check below leaves out the entry's own report and every incident on the
same wellbore within three days of it, since that is the same ongoing event. Every verdict, with its
reason in the judge's words and no report text, is in
[results/incidents-eval.json](../results/incidents-eval.json).

**Before any gate.** On a seeded sample of 20 crew-flagged training-well entries, the top incident
was relevant for 8 of 20 (0.40 [0.22, 0.61], Wilson interval). Relevant means the same kind of
trouble the entry names, or the same fix; where the entry names no trouble, the same equipment with
a problem on it.

**Measuring how close a match is.** The sample was extended to 60 entries with the same seed and
the same population: the first 20 draws stay as they were judged, and 40 more come from the rest.
The 40 new top incidents were judged blind, each verdict written before any similarity was computed.
Without a gate, 22 of 60 top incidents are relevant (0.367 [0.256, 0.493]). The similarity is the
TF-IDF cosine over character n-grams between the entry and the incident's entry most like it. It
runs from 0 to 1 and means the same for every entry. The ranking score was not used because it is
scaled to the best incident found, so the top incident always scores the same. A raw keyword score
was not used either, because it has no upper bound.

**A gate chosen on training wells.** The rule was fixed before the sweep: the smallest threshold
whose precision on the 60 judged entries is at least 0.80, ties to higher coverage. A second
condition would be adopted only if it raised precision at equal or better coverage than the gate
without one. Precision is the share of shown top incidents judged relevant; coverage is the share
of the 60 entries whose top incident is shown. Two second conditions were tried: the incident's
crew problem type is one the entry's words point to, and the entry and the incident share an
equipment word from a fixed list written before the sweep.

| Threshold | Similarity alone: shown, precision | With the same problem type | With a shared equipment word |
| --- | --- | --- | --- |
| None (every top incident) | 60, 0.367 [0.256, 0.493] | 27, 0.481 [0.307, 0.660] | 23, 0.478 [0.292, 0.670] |
| 0.25 | 41, 0.488 [0.343, 0.635] | 18, 0.611 [0.386, 0.797] | 18, 0.611 [0.386, 0.797] |
| 0.30 | 29, 0.552 [0.375, 0.716] | 13, 0.615 [0.355, 0.823] | 14, 0.643 [0.388, 0.837] |
| 0.35 | 19, 0.632 [0.410, 0.809] | 8, 0.750 [0.409, 0.929] | 9, 0.778 [0.453, 0.937] |
| **0.38** | 14, 0.643 [0.388, 0.837] | 7, 0.714 [0.359, 0.918] | **6, 0.833 [0.436, 0.970]** |
| 0.43 | 8, 0.625 [0.306, 0.863] | 3, 1.000 [0.439, 1.000] | 4, 1.000 [0.510, 1.000] |
| 0.52 | 4, 0.750 [0.301, 0.954] | 3, 1.000 [0.439, 1.000] | 2, 1.000 [0.342, 1.000] |

Similarity alone never reached 0.80; its best was 3 of 4 at 0.52. So the clause comparing a second
condition with the gate without one could not apply, and the rule chose no gate. The user then chose
a gate from the table: a similarity of at least 0.38 and a shared equipment word, the smallest
threshold at which that condition reaches 0.80. On training wells it showed an incident for 6 of 60
alerts (10%), and 5 of those 6 were relevant (0.833 [0.436, 0.970]).

**Scored once on the test wells.** The gate was then scored once on the test wells. Every
crew-flagged test-well entry was a query, and incidents still came from the training wells only.
The 40 judged were a seeded sample of the 61 shown, judged blind.

| | Shown | Relevant among shown |
| --- | --- | --- |
| Training wells, no gate (the first 20) | 20 of 20 | 8 of 20, 0.40 [0.22, 0.61] |
| Training wells, no gate (all 60) | 60 of 60 | 22 of 60, 0.367 [0.256, 0.493] |
| Training wells, with the gate | 6 of 60, 0.10 | 5 of 6, 0.833 [0.436, 0.970] |
| **Test wells, with the gate** | **61 of 389, 0.157 [0.124, 0.196]** | **17 of 40 judged, 0.425 [0.285, 0.578]** |

**Conclusion.** The gate chosen on training wells did not hold on the test wells: 17 of 40 is far
below 5 of 6, and its interval overlaps the rate with no gate at all. So FieldMind claims no match.
For every alert the panel shows and speaks "No close past incident found. Here are the nearest
reports for reference." It lists the incidents found, collapsed, each marked as a partial match. The
gate was not adopted (user decision, 29 November 2026); the measurements stay as evidence.

**Limits.** A language model judged relevance, not a drilling engineer, so every figure here is
indicative. The 80% on training wells rested on 6 shown cases, and the share of relevant top
incidents on the test wells without a gate was not judged. The demo overpull entry ("Pipe stuck at
2,750 m. Worked pipe with 40 tonnes overpull, no success.") would have fallen below the gate: its
top incident, on NO 15/9-19 BT2 on 22 January 1998, has a similarity of 0.27 and shares no
equipment word.

## Quantisation and laptop-platform parity

**From the platform to the laptop.** distil labs delivers a LoRA adapter of rank 64 on the attention
query and value projections. The make gguf command downloads it with the distil CLI (command-line
tool), merges it into Qwen3-0.6B with PEFT (parameter-efficient fine-tuning), converts the result to
an F16 GGUF file and quantises it to Q8_0: 639,446,880 bytes (610 MiB) per classifier. Every file in
that chain is recorded by sha256 in [distil/provenance.json](../distil/provenance.json); a rebuild
reproduced both shipped files byte for byte, and 56 of 310 tensors differ from the base model in
each, exactly the adapter's targets ([requirements](REQUIREMENTS.md), PROOF-2 to PROOF-6).

**Laptop against platform** [parity]. The platform samples its answers; the laptop takes the most
likely label under a grammar that allows only the labels.

| Task | Rows with the same label | Laptop only right / platform only right | Exact McNemar p |
| --- | --- | --- | --- |
| Activity | 360 of 400 (90.0%) | 16 / 9 | 0.23 |
| Problem | 395 of 400 (98.75%) | 2 / 3 | 1.0 |

Neither difference in accuracy is significant.

**Quantisation** [quantisation]. Our own llama-server on the laptop, the 400 rows one request at a
time (activity accuracy; problem MCC):

| File | Activity accuracy | Same activity label as F16 | Problem MCC | Same problem label as F16 | Size |
| --- | --- | --- | --- | --- | --- |
| F16 | 0.6575 | 100% | 0.351 | 100% | 1,143 MiB |
| **Q8_0 (shipped)** | 0.6525 | 97.0% | 0.351 | 100% | **610 MiB** |
| Q6_K | 0.645 | 95.5% | 0.391 | 99.25% | 472 MiB |
| Q5_K_M | 0.645 | 90.0% | 0.353 | 99.25% | 424 MiB |
| Q4_K_M | 0.6575 | 85.25% | 0.372 | 99.0% | 378 MiB |

No quantisation changes accuracy significantly against F16 (every exact McNemar p against F16 is 0.22 or more).
Q8_0 keeps the F16 label on 97% of activity rows and every problem row at half the size; Q4_K_M
changes about one activity label in seven, so it was not shipped. (The Q8_0 re-run here scores
0.6525; the stored laptop run scores 0.655; the two agree on 399 of 400 rows [reproducibility].)

**Speed** [latency_ms]. One request at a time, warm, on a shared laptop (so upper bounds): activity
median 43 ms (milliseconds), 95th percentile 87 ms; problem median 29 ms, 95th percentile 44 ms.
Phone speed has not been measured since the phone moved to one request per label [phone_latency].

## Cost

The spend was read from the distil labs platform at 16:40 on 28 November 2026; later runs are not
in it, so no total is given.

| Item | Spend |
| --- | --- |
| Teacher rounds: 2 rounds of 4 runs (2 per task, 400 rows a run), 6.56 US dollars a round | 13.12 US dollars |
| Large-model comparisons: first prompt 10.66 US dollars, frozen prompt 19.48 US dollars | 30.14 US dollars |
| Synthetic data smoke runs | 0.61 US dollars |
| Synthetic data generations | 13.97 US dollars |
| Trainings of iterations 1 and 2 (four students) | 3.54 US dollars |
| Aimed top-up of 29 November 2026 (two smoke runs, one generation, six trainings), quoted before each job | 6.33 US dollars |

Per 1,000 entries, the teacher cost about 4.10 US dollars and the cloud models about 8.12 US
dollars on average; the trained student costs nothing to run on a laptop the crew already has.

## Known limits

- **One field, one convention.** All data is from Volve; the problem model learned the Volve crews'
  convention, which the safety terms complement.
- **Optimistic 400-row figures.** They guided choices; the 2,638-entry figures are the clean ones.
- **Noisy labels.** A one-reader review in the verification run of 28 November 2026 found the crew's
  activity code plainly wrong on about 4% of 50 random test entries (not recomputed by the make
  evaluate command).
- **Fragile activity macro-F1 on 400 rows.** Three labels (waiting on weather, cut, rig up and down)
  have one scored row each [fragile_labels]; on all 3,038 test-well entries the laptop student's
  macro-F1 is 0.581 [contestants].
- **In-sample threshold.** The threshold was chosen on training wells the model had seen.
- **Judged checks.** The hidden-problem and incident checks were judged by a language model.
- **No incident match is claimed.** A match gate reached 5 of 6 relevant on training wells but 17
  of 40 on the test wells, so the app shows past incidents only as the nearest reports.

Each limit, with its fix and cost, is on the [roadmap](ROADMAP.md).

## Reproduce

Run the make data command (after make raw-data), then the make evaluate command: it prints every
table and rewrites results/metrics.json, which records the sha256 of every input. The distil labs
predictions and the laptop runs it reads are git-ignored downloads on the build laptop; the command
names every missing file and stops. The leakage test runs with the rest of the tests in the make
test command.
