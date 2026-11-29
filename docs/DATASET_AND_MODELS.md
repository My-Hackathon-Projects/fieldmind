# Dataset and models

FieldMind runs two small classifiers: one gives a daily drilling report entry its activity code (16
labels), the other says whether it belongs to a problem. Both are Qwen3-0.6B students (0.6 billion
parameters) trained with distil labs. This page is the one home of every measured number.

**Sources.** make evaluate recomputes the classifier figures from prediction files kept on the build
laptop (not in git) into [results/metrics.json](../results/metrics.json), whose section is given in
brackets, such as [lift]. Incident and hidden-problem figures come from their own scripts with a
language-model judge ([incidents](../results/incidents-eval.json),
[hidden problems](../results/hidden-problems.json)); training history from the distil labs run logs
([activity](../distil/runs/activity/log.md), [problem](../distil/runs/problem/log.md)).

**Terms.** Precision is the share of flagged entries that are crew problems; recall the share of
crew problems flagged; F1 their harmonic mean; macro-F1 the mean F1 over the 16 activity labels.
MCC, the Matthews correlation coefficient, scores a yes or no detector from -1 to 1, with 0 for any
constant or random guess. Square brackets hold a 95% bootstrap interval, or a Wilson interval (the
standard 95% interval for a share of a small sample) where marked. The exact McNemar test compares
two models on the same rows by counting the rows only one gets right; p is its p-value. TF-IDF (term
frequency times inverse document frequency) with logistic regression is a word-weight classifier
trained on the crews' labels. LoRA (low-rank adaptation) is the small set of extra weights distil
labs trains. GGUF is llama.cpp's model file format; F16 stores weights at 16 bits, Q8_0 (shipped) at
8, and Q6_K, Q5_K_M and Q4_K_M at about 6, 5 and 4. MiB is a mebibyte; sha256 a file fingerprint.

## The dataset and the split

**Source.** Equinor's Volve daily drilling reports, through the Hugging Face dataset
bengsoon/volve_daily_drilling_report at a pinned revision. Volve data © Equinor and the Volve
licence partners, Equinor Open Data Licence; this page quotes a few short entries under that
attribution ([licence](../README.md#licence-and-data)).

**Counts and labels** [data]. 1,759 reports hold 23,447 crew-labelled entries. After cleaning and
removing repeated comments, 22,528 entries from 1,718 reports remain: 19,490 in training wells and
3,038 in test wells. The activity label is the crew's code for the 15 most frequent codes, "other"
for the rest; the problem label is the crew's own flag. Problems are 12.0% of training entries,
12.8% of test-well entries and 14.0% of the 400 scored rows. Each entry is classified with the two
entries before it in its report, because crews flag a whole stretch of time.

**The split.** Entries of one well share phrasing, crews and equipment, so FieldMind holds out whole
wells, the newest well slots until 10% of entries was reached: F-11 (with its sidetracks and
re-entry) and F-10. No model ever trained
on a test-well entry, and no threshold, keyword list or example came from them. Their scores did
guide choices in one place:

- **The 400 scored rows**, a random sample drawn once with seed 7 before any training. distil labs
  scored every teacher prompt round, iteration, top-up and student size on them, and the choices of
  prompt round 2, the 500-row activity top-up and the 0.6B student followed those scores, so **their
  figures are optimistic**. They are the only rows the teacher and the cloud models were scored on.
- **The other 2,638 test-well entries informed no choice** [clean_holdout] and carry the clean lift.

**Leakage** [leakage]. tests/pipeline/test_leakage.py checks that no test-well entry or model input
is in any training upload, no well or report is in both splits, and the threshold, glossary and
safety terms come from training wells. Remaining overlap is pinned by fingerprint: 33 test-well
entries (1.1%) are near copies of a training entry, all generic rig-floor lines such as "Performed
choke drill.", 5 of them among the 400 scored rows (at most 1.25 points of accuracy); 58 (1.9%) equal
an earlier-entry line carried by 419 training rows. Removing them needs a retrain
([roadmap](ROADMAP.md)).

## The distil labs workflow

**Teacher rounds** [methods]. GLM-5.3 (low thinking) is the teacher; its size is not published. Its
prompt had two rounds, each scored twice on the 400 rows: round 1 (label definitions) scored 0.427
and 0.425 activity accuracy and 0.390 and 0.392 problem F1; round 2 (every boundary stated, crew
conventions added) scored 0.505 twice and 0.403 and 0.373, and was kept.

**Training iterations and student size** [methods, ablation]. One change per iteration; platform
scores on the 400 rows:

| Step | Training data | Student | Activity accuracy / macro-F1 | Problem F1 (MCC) |
| --- | --- | --- | --- | --- |
| Iteration 1 | Real crew labels, capped per label | Qwen3-0.6B | 0.448 / 0.428 | 0.400 (0.292) |
| Iteration 1 | Same | Qwen3.5-0.8B | 0.537 / 0.497 | 0.435 (0.340) |
| Iteration 2 | Every real training entry, 19,490 rows | Qwen3-0.6B | 0.640 / 0.602 | 0.390 (0.361), **shipped problem model** |
| Iteration 2 | Same | Qwen3.5-0.8B | 0.603 / 0.573 | 0.439 (0.420) |
| Size check | Same | Qwen3-1.7B | 0.575 / 0.536 | 0.380 (0.365) |
| Size check | Same | Qwen3.5-2B | 0.635 / 0.605 | 0.457 (0.402) |
| Sweep | Every real row plus 500 synthetic rows | Qwen3-0.6B | 0.637 / 0.662, **shipped activity model** | not trained |

Training the same data twice moved activity accuracy by 3.3 points and problem F1 by 7.1: the noise
any choice must beat. No larger student wins beyond it, and 0.6B is the size that fits the phone.

**Synthetic data.** The teacher wrote rows from training-well seed rows, steered by mutators (label
and context shape for activity, 8 kinds of case for problems); a validator, the same teacher,
rejected rows it labelled differently. A 128-row smoke run, read by hand, came first.

**The data-mix sweep** [methods]. The same student on a ladder of mixes; a mix counts as better only
if it beats every real row by more than the training noise, a rule fixed before the results:

| Training data | Activity, Qwen3-0.6B: accuracy / macro-F1 | Problem, Qwen3.5-0.8B: MCC |
| --- | --- | --- |
| 1,500 real rows | 0.450 / 0.468 | 0.150 |
| 5,000 real rows | 0.525 / 0.492 | 0.268 |
| Every real row, two runs | 0.640 / 0.602 and 0.608 / 0.576 | 0.420 and 0.370 |
| 1,500 synthetic rows | 0.368 / 0.291 | 0.168 |
| Every synthetic row | 0.398 / 0.300 | 0.119 |
| Every real row plus 500 synthetic, two runs for activity | 0.637 / 0.662 and 0.618 / 0.621 | 0.353 |
| Every real row plus 1,500 synthetic | 0.615 / 0.591 | 0.472 |
| Every real row plus every synthetic row | 0.593 / 0.560 | 0.390 |

Real rows are the base; synthetic-only students score lowest. The 500-row activity top-up was kept,
but its two-run mean accuracy (0.628) is within noise of every real row's (0.624), and its macro-F1
gain sits in three labels with one scored row each [synthetic_top_up].

**The aimed top-up and the crews' convention** [crew_convention, selection]. The crews flag mostly
equipment trouble: in the training wells they labelled as OK 54 of 76 entries (71.1%) with an
overpull of 20 tonnes or more and 88 of 108 (81.5%) with a kick or another well control term. Could
1,201 teacher-written rows aimed at kicks, stuck pipe, losses and overpull teach the model to flag
them? Selection used training wells only: four validation well slots (F-5, F-7, F-9, F-14; 5,128
entries, 334 report-days, 181 crew events) were left out of training, each recipe was trained twice,
and an aimed recipe had to beat the control's mean MCC by more than the largest gap between two runs.

| Training data (two runs each) | Mean MCC | Mean false alarms per report-day |
| --- | --- | --- |
| Crew rows only | 0.441 | 0.192 |
| Crew rows plus 500 aimed rows | 0.422 | 0.225 |
| Crew rows plus 1,000 aimed rows | 0.447 | 0.207 |

The largest gap between two runs is 0.012 MCC, so no top-up wins. The aimed top-up was not shipped
or scored on the test wells; the shipped problem model saw no teacher-written row, and the safety
terms flag what the crews' convention leaves out.

**Teacher bias** [teacher_errors]. Synthetic rows are capped at 500 of 19,990 (2.5%) for activity and
none for problems. On the 141 activity rows where both round-2 teacher runs give the same wrong
label, the shipped student repeats the teacher on 54 (38.3%), the same student without generated
rows on 50 (35.5%; exact McNemar p = 0.56), TF-IDF on 43 (30.5%) and GPT-6.1 Terra zero-shot on 110
(78.0%). On 80 such problem rows the student repeats 30 (37.5%), TF-IDF 31 (38.8%) and GPT-6.1
Terra 70 (87.5%). The generated rows did not teach the teacher's mistakes; those come from reading
the written definitions, which training on the crews' labels avoids.

## Evaluation method

Scores are against the crews' labels, with percentile bootstrap intervals (1,000 resamples, seed
20261128) [bootstrap]. The base model is Qwen3-0.6B before training, on the laptop with the same
prompt and label grammar; the large models ran zero-shot with the same prompt, and a non-label answer
counts as wrong. For problems the headline metric is MCC, because accuracy rewards answering OK
everywhere (0.86 on the 400 rows) and F1 rewards answering problem everywhere.

## Results

### 1. Lift on the 2,638 entries that informed no choice

[clean_holdout], laptop Q8_0 files:

| 2,638 test-well entries | Activity accuracy | Activity macro-F1 | Problem MCC | Problem precision | Problem recall |
| --- | --- | --- | --- | --- | --- |
| Qwen3-0.6B before training | 0.331 [0.313, 0.349] | 0.092 [0.085, 0.098] | 0.014 [-0.024, 0.046] | 0.127 | 0.979 |
| TF-IDF and logistic regression | 0.562 [0.543, 0.580] | 0.527 [0.503, 0.550] | 0.347 [0.293, 0.401] | 0.498 | 0.345 |
| **FieldMind on the laptop** | **0.605 [0.588, 0.623]** | **0.578 [0.553, 0.601]** | **0.395 [0.339, 0.450]** | 0.660 | 0.297 |
| **Lift over the base model** | **+0.275 [+0.250, +0.300]**, McNemar p = 6.0e-96 | | **+0.381 [+0.319, +0.450]** | | |
| FieldMind minus TF-IDF | +0.044 [+0.024, +0.064], McNemar p = 8.5e-6 | +0.051 [+0.027, +0.076] | +0.048 [-0.016, +0.115] | +0.162 [+0.086, +0.238] | |

Training nearly doubles activity accuracy and turns a problem detector with no skill into a useful
one; the student beats TF-IDF on activity and ties it on problem MCC, with higher precision.

### 2. Student against teacher and large models on the 400 scored rows

Optimistic, as these rows guided choices. The table shown in the demo, the teacher as the mean of
its two zero-shot runs [lift, teacher_mean]:

| | Teacher GLM-5.3 | FieldMind |
| --- | --- | --- |
| Activity accuracy | 0.505 | **0.655** |
| Activity macro-F1 | 0.434 | **0.627** |
| Problem MCC | 0.271 | **0.351** |
| Problem precision | 0.310 | **0.593** |
| Problem F1 | 0.388 | 0.386 |
| Where it runs | Cloud service only | Offline on the laptop and the phone, 610 MiB per classifier |

Every method [methods, comparisons, contestants]; the gap is FieldMind on the laptop minus the
method, with the exact McNemar p for activity and a bootstrap interval for problems:

| Method | Activity accuracy | Activity gap, p | Problem MCC | Problem gap |
| --- | --- | --- | --- | --- |
| Majority class | 0.268 [0.228, 0.312] | +0.388, 5.7e-27 | 0.000 | |
| Keyword rules (problems only) | | | 0.169 [0.056, 0.292] | +0.181 [+0.008, +0.337] |
| TF-IDF and logistic regression | 0.560 [0.507, 0.608] | +0.095, 1.8e-4 | 0.342 [0.196, 0.486] | +0.009 [-0.150, +0.154] |
| Qwen3-0.6B before training | 0.325 [0.280, 0.375] | +0.330, 8.1e-22 | -0.028 [-0.144, 0.072] | +0.379 [+0.188, +0.569] |
| Gemma 3 1B, no training, on the laptop | 0.115 [0.085, 0.145] | | -0.048 | |
| Gemma 3 4B, no training, on the laptop | 0.258 [0.217, 0.300] | | 0.112 | |
| GLM-5.3 teacher, run 1 | 0.505 [0.455, 0.555] | +0.150, 3.8e-8 | 0.290 [0.179, 0.396] | +0.061 [-0.088, +0.198] |
| GLM-5.3 teacher, run 2 | 0.505 [0.455, 0.555] | +0.150, 2.1e-8 | 0.252 [0.138, 0.363] | +0.099 [-0.053, +0.247] |
| GPT-6.1 Terra | 0.520 [0.470, 0.573] | +0.135, 1.1e-6 | 0.293 [0.184, 0.405] | +0.058 [-0.084, +0.189] |
| Kimi K3.1 Pro | 0.495 [0.445, 0.545] | +0.160, 9.6e-9 | 0.350 [0.231, 0.455] | +0.001 [-0.148, +0.138] |
| Claude Sonnet 5.5 (111 activity answers not a label) | 0.412 [0.360, 0.463] | +0.242, 2.6e-17 | 0.273 [0.169, 0.373] | +0.078 [-0.063, +0.198] |
| FieldMind on the distil labs platform | 0.637 [0.590, 0.685] | +0.018, 0.23 | 0.361 [0.211, 0.493] | -0.010 [-0.072, +0.050] |
| **FieldMind on the laptop** | **0.655 [0.608, 0.700]** | | **0.351 [0.186, 0.488]** | |

The student beats every large model on activity, its teacher included, significantly (+13.5 points
over the best, GPT-6.1 Terra). On problems it ties the best, Kimi K3.1 Pro, with higher precision
(0.593 against 0.372) and lower recall (0.286 against 0.571). Crews flag whole stretches of time, so
the event scores below describe real use better than per-entry scores.

![Activity macro-F1 and problem MCC (Matthews correlation coefficient; 0 is no better than chance) per contestant with 95% intervals. The hatched bars above the line are FieldMind and the base model on the 2,638 test-well entries that informed no choice; the rest are every contestant on the 400 scored rows the training choices followed.](figures/contestants.png)

### 3. Problem events and false alarms

The app alerts when the problem probability is at least 0.25 or the entry names a safety term
(kicks, stuck pipe, losses, overpull of 20 tonnes or more and similar; drills, other senses and
negations ignored). The threshold was chosen on the four validation well slots, which are training
wells, so it is in-sample. A crew event is a run of consecutive crew-flagged entries in one report,
caught when any of them is flagged; a false-alarm event is a run of flagged entries with no crew
flag. All 3,038 test-well entries, 244 report-days, 131 crew events [events]:

| Detector | Events caught | False-alarm events per report-day |
| --- | --- | --- |
| Model alone at 0.5 | 83 (63.4%) [55.0%, 71.8%] | 0.193 [0.135, 0.258] |
| Model alone at 0.25 | 89 (67.9%) [60.3%, 76.3%] | 0.303 [0.234, 0.377] |
| Safety terms alone | 6 (4.6%) [1.5%, 8.4%] | 0.209 [0.139, 0.283] |
| **Shipped: model at 0.25 or a safety term** | **93 (71.0%) [63.4%, 79.4%]** | **0.488 [0.389, 0.586]** |
| TF-IDF and logistic regression | 63 (48.1%) [39.7%, 56.5%] | 0.189 [0.135, 0.246] |
| Keyword rules | 63 (48.1%) [39.7%, 57.3%] | 0.959 [0.828, 1.102] |

The shipped alert catches 10 more events than the model alone at 0.5 and loses none (exact McNemar
p = 0.002). Events in one report are correlated, so true intervals are somewhat wider.

**Hidden problems** [hidden_problems]. The alert flags 175 test-well entries the crews logged as OK.
Of a seeded sample of 50, 28 describe a real downhole or equipment problem, 18 do not and 4 are
unclear (judged by a language model, so indicative), for example "Flow checked well, 400 l/hr static
loss. Simultaneously, checked and greased PRS." (F-10, 2009). A second, blind review of the same 50
([hidden audit](../results/hidden-audit.json)) found 25 real, 19 not and 6 unclear: about half are
real trouble (25 of 50, 36.6% to 63.4%), and the two blind reviews agree on 84% (kappa 0.72).

**Ask Travis** ([Ask evaluation](../results/ask-eval.json)). On 20 new questions about training-well
reports, 16 answerable and 4 deliberately not covered, judged blind: 16 of 20 right (12 correct
answers and 4 correct declines), 1 partial, 2 wrong and 1 decline on a question the reports answer.
Reranking a larger pool (15 right) and retrieving report-day windows (13 right) were tried and not
kept. With 20 questions this is indicative; the judge is a language model.

**Calibration** [calibration]. The expected calibration error is 0.008 on the validation wells (in
sample) and 0.087 on the test wells, where entries above a probability of 0.75 are crew problems 91
of 128 times (71.1%) and 211 crew problems sit below 0.05. The 0.25 threshold was a tie-break: event
recall on the validation wells ties at 181 of 181 from 0.25 down.

### 4. What fixed it last time, and why it claims no match

For a problem entry the laptop finds the most similar past crew-flagged incidents in training-well
reports, leaving out the same ongoing event. Relevant means the same kind of trouble or fix, judged
by a language model, not a drilling engineer, so these figures are indicative; intervals are Wilson.
On 60 seeded training-well entries (20 judged first, 40 more judged blind), a rule fixed in advance
sought the smallest similarity threshold with precision of at least 0.80. Similarity alone never got
there, so the rule chose no gate; the user then chose a similarity of at least 0.38 plus a shared
equipment word, and it was scored once on the test wells:

| Set | Shown | Relevant among shown |
| --- | --- | --- |
| Training wells, no gate, the earlier 20-case check | 20 of 20 | 8 of 20, 0.40 [0.22, 0.61] |
| Training wells, no gate | 60 of 60 | **22 of 60**, 0.367 [0.256, 0.493] |
| Training wells, with the gate | 6 of 60 | 5 of 6, 0.833 [0.436, 0.970] |
| **Test wells, with the gate** | **61 of 389**, 0.157 [0.124, 0.196] | **17 of 40 judged**, 0.425 [0.285, 0.578] |

The gate did not hold: 17 of 40 is far below 5 of 6 and overlaps the 22 of 60 rate without a gate
(the test wells were not judged without one). So FieldMind claims no match (user decision, 29
November 2026) and lists the incidents found as the nearest reports.

**A relevance reranker, measured and not adopted** (results/incidents-eval.json, key relevance). A Qwen3-1.7B classifier, trained on
distil labs on 6,046 teacher-labelled and 1,081 generated training-well pairs, scores the 10
incidents found, the best one is shown when its P(relevant) is at least 0.15, and student and
threshold were chosen on four validation wells against teacher labels (the teacher agrees with the
blind judge on 47 of 50 pairs). Scored once on the test wells, it shows far more and is right more
often than the similarity gate, but 27 of 40 misses the bar of 0.70 set in advance, so the app is
unchanged:

| Set | Shown | Relevant among shown |
| --- | --- | --- |
| Validation wells, teacher labels, index order | 191 of 191 | 66 of 191, 0.346 [0.282, 0.415] |
| Validation wells, teacher labels, reranked and gated | 157 of 191, 0.822 | 110 of 157, 0.701 [0.625, 0.767] |
| **Test wells, reranked and gated** | **314 of 389**, 0.807 [0.765, 0.843] | **27 of 40 judged**, 0.675 [0.520, 0.799] |

## From the platform to the laptop

**Conversion.** distil labs delivers a LoRA adapter (rank 64, attention query and value
projections). make gguf downloads it with the distil CLI (command-line tool), merges it into
Qwen3-0.6B with PEFT (parameter-efficient fine-tuning), converts it to F16 GGUF and quantises it to
Q8_0: 639,446,880 bytes (610 MiB) per classifier. Both Q8_0 files are published at
[Icon1c/fieldmind-classifiers](https://huggingface.co/Icon1c/fieldmind-classifiers) with sha256
bb362a1634046cfbc28e9ca79f0b3d7a69692007ea720a309844159097054ad8 (activity) and
994f65799f742eea7227bcb3faee1c14bc9d0c978715c6ca10dd4543189efd39 (problem). Every file in the chain is recorded by sha256 in [distil/provenance.json](../distil/provenance.json); a rebuild reproduced both shipped files byte for
byte, and 56 of 310 tensors differ from the base model, exactly the adapter's targets
([requirements](REQUIREMENTS.md), PROOF-2 to PROOF-6).

**Laptop against platform** [parity]. The platform samples; the laptop takes the most likely label
under a grammar. They agree on 360 of 400 activity rows (90.0%) and 395 of 400 problem rows (98.8%),
with no significant difference in accuracy (exact McNemar p = 0.23 and 1.0).

**Quantisation** [quantisation]. Our llama-server on the laptop, the 400 rows one request at a time:

| File | Activity accuracy | Same activity label as F16 | Problem MCC | Same problem label as F16 | Size |
| --- | --- | --- | --- | --- | --- |
| F16 | 0.6575 | 100.0% | 0.351 | 100.0% | 1,143 MiB |
| **Q8_0 (shipped)** | 0.6525 | 97.0% | 0.351 | 100.0% | **610 MiB** |
| Q6_K | 0.645 | 95.5% | 0.391 | 99.3% | 472 MiB |
| Q5_K_M | 0.645 | 90.0% | 0.353 | 99.3% | 424 MiB |
| Q4_K_M | 0.6575 | 85.3% | 0.372 | 99.0% | 378 MiB |

No quantisation changes accuracy significantly (every exact McNemar p against F16 is 0.22 or more);
Q4_K_M changes about one activity label in seven, so Q8_0 was shipped. This Q8_0 re-run and the
stored laptop run (0.655) agree on 399 of 400 rows [reproducibility].

**The phone's copies** (results/phone-parity.json). An iPhone 17 browser tab could not hold both
Q8_0 files: the tab was killed while the second loaded. So the phone gets Q4_K_M copies built by
make phone-gguf, with a 1,536-token context (the longest real prompt is about 1,225 tokens) and an
8-bit KV (key and value) cache; the laptop keeps Q8_0. On the 400 rows with one request slot, as on
the phone: activity accuracy 0.6525 for both, macro-F1 0.631 against 0.624, 340 of 400 labels the
same; problem accuracy 0.8775 against 0.8725, 396 of 400 the same. An entry logged on the phone is
labelled again by the laptop's Q8_0 models when it syncs. On the iPhone 17 both copies loaded from
the phone's storage in about 31 seconds and labelled an entry in 2 to 3 seconds, as read from the
screen, not scripted.

**Speed** [latency_ms]. One request at a time, warm, on a shared laptop: activity median 43 ms
(milliseconds), 95th percentile 87 ms; problem median 29 ms, 95th percentile 44 ms. Phone speed is not
scripted; the phone's copies above give what the iPhone 17 showed.

## Cost

[distil/provenance.json](../distil/provenance.json) records the shipped activity training at 0.69 US
dollars, the dry-run price of the same Dataset and config, and the shipped problem training at 1.35
US dollars, a figure the [problem run log](../distil/runs/problem/log.md) gives for the iteration-2
Qwen3-0.6B trainings and notes, as for iteration 1, covers that student's activity and problem
trainings together. Spend read from the platform at 16:40 on 28
November 2026, before later jobs, so no total is given: teacher rounds 13.12 US dollars; large-model
comparisons 30.14; synthetic smoke runs 0.61 and generations 13.97; the four students of iterations
1 and 2, 3.54. The aimed top-up was quoted at 6.33 US dollars. Per 1,000 entries the teacher cost
about 4.10 US dollars and the cloud models about 8.12; the student runs free on the crew's laptop.

## Limits and reproduction

Known limits are in the [roadmap](ROADMAP.md#known-limitations). To reproduce, run make raw-data,
make data and make evaluate, which rewrites results/metrics.json with the sha256 of every input and
names any missing git-ignored prediction file.
