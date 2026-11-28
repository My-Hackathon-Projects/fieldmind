# How FieldMind uses the distil labs pipeline

distil labs' pipeline goes from a use case to an offline model: a test set, synthetic data
generation, model training, model evaluation, running on a laptop, then iterating. This page shows
how FieldMind uses each stage, what it changed, and what to improve next. The full step-by-step
record is in [training-log.md](training-log.md). Every number here is re-checked in
[verification.md](verification.md).

```mermaid
flowchart LR
    UC["Use case<br/>1,759 Volve reports<br/>23,447 crew-labelled entries"] --> TS["Test set<br/>400 real entries from wells<br/>never used in training"]
    UC --> REAL["Real training rows<br/>19,490 crew-labelled entries"]
    UC --> SEED["Seed rows<br/>40 per activity label,<br/>100 per problem label"]
    SEED --> SDG["Synthetic data generation<br/>GLM-5.3 teacher + mutators<br/>+ validator"]
    REAL --> TRAIN["Model training<br/>Qwen3-0.6B, Qwen3.5-0.8B<br/>LoRA, 3 epochs"]
    SDG --> TRAIN
    TRAIN --> EVAL["Model evaluation<br/>exact label match on the test set<br/>vs teacher, frontier models, TF-IDF"]
    TS -.-> EVAL
    EVAL --> LAP["Run on the laptop<br/>merge, GGUF Q8_0, llama-server<br/>24 to 39 ms per entry, offline"]
    LAP --> IT["Iterate<br/>error analysis, one change at a time"]
    IT --> SDG
    IT --> TRAIN
```

## Stage by stage

| Stage | What distil labs provides | What FieldMind did |
| --- | --- | --- |
| **Use case** | A task description and a few examples | Two classifiers from real daily drilling reports: activity code (16 labels) and problem (problem / ok). Each entry is classified **with the two entries before it**, because crews flag a whole problem period, not one line |
| **Test set** | Rows that define "correct" | **400 real entries from held-out wells** (F-11 with its sidetracks, and F-10), labelled by the crews. Never synthetic and never edited, so every score is against real ground truth |
| **Synthetic data generation** | The teacher writes rows; **mutators** steer what each row is about; a **validator** drops wrong rows | GLM-5.3 teacher. First a 1,500-row generation per task from the seeds, after a 128-row smoke run (kept 163 activity and 179 problem rows). Then one 3,000-row generation per task on the all-real Dataset for the data-mix sweep (3,009 activity and 3,040 problem rows kept), which went straight to the full run without its own smoke. The shipped activity model uses 500 of those rows |
| **Model training** | LoRA fine-tuning of a small student | Qwen3-0.6B and Qwen3.5-0.8B, trained in parallel on the same data each time, plus Qwen3-1.7B and Qwen3.5-2B for size. Because we own real labels, we also train on them directly, not only on teacher-written rows |
| **Model evaluation** | Teacher and student scores | Exact label match, two teacher runs per round to measure noise, and the same 400 rows scored for GPT-6.1 Terra, Kimi K3.1 Pro, Claude Sonnet 5.5, TF-IDF and keyword rules |
| **Run on your laptop** | A LoRA adapter to deploy | Merged, converted to GGUF, quantised to Q8_0 (610 MiB per classifier), served by llama-server with a grammar that only allows the labels. The laptop labels agree with the platform's on 90.0% (activity) and 98.75% (problem) of rows; neither accuracy difference is significant |
| **Iterate** | Repeat with a change | Two teacher rounds on the definitions, then trainings: capped real rows, all real rows, the synthetic ablation, the data-mix sweep, and an alert threshold plus safety terms for the problem detector |

### The mutators we used

Each mutator adds one line, "Generated examples should be ...", to every generation prompt.

- **Activity, `label`**: 16 values, one per label, uniform. Spreads rows over every code, including
  rare ones such as `plug_abandon_cut`.
- **Activity, `context`**: two earlier entries / one / none / all upper case, weighted 4 : 2 : 1 : 1.
- **Problem, `case`**: 8 values, weighted to the cases that matter: equipment failure, stuck pipe,
  losses or kick, failed operation, **a routine-looking step inside a problem period**, and three
  kinds of ok entry (planned work, passed tests, planned maintenance).

The generated mix does not match the test set. Generated problem rows are 51% problems against 14%
in the test set, and 28% of generated activity rows are upper case against 0% of test entries. The
validator also let through 4 malformed activity rows (an entry text as the answer); 1 of them is in
the shipped activity training mix (1 of 19,990 rows).

## The data-mix sweep: real against synthetic

The question: how much teacher-written (synthetic) data should sit next to the crews' real labels?
We trained the same student on a ladder of mixes and scored every model on the same 400 held-out
rows. Synthetic rows come from the one 3,000-row generation per task, so mixes differ only in how
many rows are used. Each task was also trained twice on identical data: the gap between those two
runs is the training noise, and a mix counts as better only if it beats real-only by more than that
noise. The rule was fixed before the results came in. The sweep points with fewer real rows, or only
synthetic rows, are measurements, not iterations of the shipped model.

**Activity (Qwen3-0.6B), accuracy / macro-F1.** Noise: about 3 points.

| Training data | Accuracy / macro-F1 |
| --- | --- |
| 1,500 real | 0.450 / 0.468 |
| 5,000 real | 0.525 / 0.492 |
| 19,490 real (two runs) | 0.640 / 0.602, 0.608 / 0.576 |
| 1,500 synthetic | 0.367 / 0.291 |
| 3,009 synthetic | 0.398 / 0.300 |
| all real + 500 synthetic (two runs) | 0.637 / 0.662, 0.618 / 0.621 |
| all real + 1,500 synthetic | 0.615 / 0.591 |
| all real + 3,009 synthetic | 0.593 / 0.560 |

```mermaid
xychart-beta
    title "Activity macro-F1 by training data (Qwen3-0.6B, 400 held-out rows)"
    x-axis ["1.5k syn", "3k syn", "1.5k real", "5k real", "19.5k real", "+500 syn", "+1.5k syn", "+3k syn"]
    y-axis "macro-F1" 0.2 --> 0.7
    bar [0.291, 0.300, 0.468, 0.492, 0.589, 0.642, 0.591, 0.560]
```

Two-run means where two runs exist.

**Problem (Qwen3.5-0.8B), F1 of the problem class.** Noise: about 7 points, because the test set
holds only 56 problem rows. This sweep used the 0.8B student, not the shipped Qwen3-0.6B problem
model.

| Training data | F1 (precision) |
| --- | --- |
| 1,500 / 5,000 / 19,490 real | 0.24 (0.31) / 0.33 (0.47) / 0.44 and 0.37 (0.69, 0.70) |
| 1,500 / 3,040 synthetic | 0.31 (0.22) / 0.28 (0.20) |
| all real + 500 / 1,500 / 3,040 synthetic | 0.375 (0.63) / 0.46 (0.82) / 0.39 (0.71) |

**Student size, all real rows.** Activity accuracy / macro-F1, problem F1: Qwen3-0.6B 0.640 / 0.602,
0.39; Qwen3.5-0.8B 0.603 / 0.573, 0.44; Qwen3-1.7B 0.575 / 0.536, 0.38; Qwen3.5-2B 0.635 / 0.605,
0.46. No size wins beyond the noise.

**What it showed and what we decided.**

1. **Real rows are worth more than synthetic rows.** 1,500 real rows beat 3,009 synthetic ones on
   both tasks, and real data had not plateaued at 19,490 rows. Synthetic-only students over-flag
   problems (precision 0.20). Two causes fit: they learn the teacher's habit, which the teacher-run
   validator cannot catch, and the generated rows are 51% problems against 14% in the test set.
   Decision: real labels stay the base.
2. **A 500-row synthetic top-up does not change accuracy.** Both runs with 500 synthetic rows beat
   both all-real runs on 16-label macro-F1, but the whole gain comes from three labels with one test
   row each (waiting on weather, cut, rig up and down). On the 13 labels with at least 4 test rows
   the two-run means are 0.610 against 0.603. So it is not evidence of a general lift. Decision: the
   shipped activity model is all real plus 500 synthetic rows; accuracy is the same either way.
3. **The smallest student is enough.** Decision: Qwen3-0.6B for both classifiers, the size that
   fits the phone (610 MiB each at Q8_0).

## The shipped models on the laptop

Both classifiers are Qwen3-0.6B at Q8_0, 610 MiB each, on the same 400 rows:

| Model | Accuracy | Other | Agreement with the platform | Median per entry |
| --- | --- | --- | --- | --- |
| Activity (all real + 500 synthetic) | 0.655 [0.608, 0.700] | macro-F1 0.627 | 90.0% | 39 ms |
| Problem (all real), model alone | 0.8725 | F1 0.386, precision 0.59, recall 0.29 | 98.75% | 24 ms |

Latency is the default Metal path, one request at a time, warm (p95 under 60 ms for both). CPU only,
under a load average near 9, the medians were 365 ms (problem) and 671 ms (activity).

The platform scores the activity model 0.6375 / 0.662; the laptop difference is not significant
(exact McNemar p = 0.23). distil samples its answers: the shipped Qwen3-0.6B clients use temperature
0.7 and top_p 0.8 (only the earlier Qwen3.5-0.8B used 1.0). The laptop takes the most likely label.
Two sampled runs of the 0.8B model agreed on 95.75% of rows; no such noise floor was measured for
the shipped activity model.

## The problem detector: threshold plus safety terms

The problem model learned the Volve crews' convention, which flags mostly equipment trouble. In the
training entries the share labelled problem is 0.06 for entries with "kick", 0.16 for "overpull",
0.28 for "loss" and 0.47 for "stuck", against 0.65 for "repair". So the model alone says ok to many
plain kicks, stuck pipe and losses. The shipped alert adds two layers:

1. **A lower threshold.** Alert when P(problem) from the model's first token is at least 0.25
   (`server/problem_threshold.json`). The rule was fixed before the table: the highest event recall
   of the model alone with at most 0.5 false-alarm events per report-day. It was applied on four
   training well slots (F-5, F-7, F-9 and F-14). These are training wells, so the numbers there are
   in-sample for the model and only bound the false-alarm rate: event recall 181 of 181 and 15
   false-alarm events at 0.25 (82 with the safety terms).
2. **Safety terms.** A curated list (`server/safety_terms.json`) flags kicks, stuck pipe, losses,
   overpull with a tonnage, and similar terms, whatever the crews' convention. Drills and other
   senses of a word ("kick drill", "kick off") are ignored, and negations ("no losses") do not
   count. The list came from training wells outside the validation slots, was revised once on the
   validation slots, and was locked before any test-well run.

The laptop and the phone apply the same rule: `server/safety.py` and `web/js/ondevice.js` read the
same two files. The badge shows the reason ("crew-convention model", "safety term", or both) and the
model's probability.

**Before and after, all 3,038 test-well entries** (244 report-days, 131 crew problem events). An
event is a run of consecutive crew-flagged entries in one report; it is caught if any of its entries
is flagged.

| Detector | Events caught [95% CI] | False-alarm events per report-day [95% CI] | Entry precision | Entry recall | Entry F1 |
| --- | --- | --- | --- | --- | --- |
| Model alone at 0.5 (before) | 83 (63%) [55%, 72%] | 0.19 [0.13, 0.25] | 0.653 | 0.296 | 0.407 |
| Model alone at 0.25 | 89 (68%) [60%, 76%] | 0.30 [0.23, 0.38] | 0.540 | 0.347 | 0.423 |
| Safety terms alone | 6 (5%) [2%, 8%] | 0.20 [0.14, 0.27] | 0.101 | 0.018 | 0.031 |
| **Shipped: model at 0.25 or a safety term** | **93 (71%) [63%, 79%]** | **0.49 [0.39, 0.59]** | 0.446 | 0.360 | 0.398 |
| TF-IDF + logistic regression (reference) | 63 (48%) | 0.19 | 0.502 | 0.342 | 0.407 |
| Keyword rules (reference) | 63 (48%) | 0.96 | 0.241 | 0.247 | 0.244 |

- The shipped detector gains 10 events and loses none against the model alone (exact McNemar
  p = 0.002); 78 of its 93 events are caught on their first entry.
- The price is false alarms: 119 false-alarm events against 46. The safety terms add 64 entries the
  model does not flag, and only 5 of them are crew-flagged problems. Most of the rest describe real
  downhole trouble the crews left as ok (tight hole with 20 to 50 t overpull, repeated pack-offs,
  mud losses). At least 6 are wrong matches, such as "kick stand".
- Per entry, F1 is unchanged within noise (paired difference -0.009 [-0.036, +0.021]). On the 400
  sampled rows the shipped detector has precision 0.43 [0.26, 0.57], recall 0.32 and F1 0.367,
  against Kimi K3.1 Pro at 0.451; the difference is not significant.
- P(problem) can move by up to 0.008 between runs of the same GGUF, so an entry within about 0.01
  of 0.25 can flip. On the test wells that is one entry, and no event count changes.

## What we learned

1. **Real labels beat a written definition.** Every large model, the teacher included, scores
   0.37 to 0.45 problem F1 zero-shot. The crews' convention is in their labels, not in any
   definition we can write.
2. **Training on every real entry is the biggest single gain.** The 0.6B student went from 0.45 to
   **0.64 activity accuracy** (macro-F1 0.60), ahead of TF-IDF (0.56) and every large model (best
   0.52).
3. **The training mix sets the problem detector's operating point.** A capped mix gives recall
   0.45; the natural mix gives precision 0.69 at the same F1 (0.44). A threshold on the model's
   probability moves along the same curve: it buys recall, not a better F1.
4. **The synthetic rows were skewed.** `interruption_other` got 1 row of 163 in the activity smoke
   run under a uniform mutator, and 108 of 3,009 rows (3.6%, against 6.25% uniform) in the
   3,000-row generation.
5. **Event recall describes real use better than per-entry F1.** A crew needs to learn once per
   incident that something is going wrong, not to tick every line the crew later flagged.

## Decisions for the next iterations

| # | Change | Why | Stage |
| --- | --- | --- | --- |
| 1 | Keep **all real rows** as the base training set; add synthetic rows on top, never instead | Lesson 2, confirmed by the data-mix sweep above | Training |
| 2 | Generate on top of the **all-real** Dataset, so the teacher sees real crew entries as exemplars | Generated rows then follow real phrasing and abbreviations. Done for the 3,000-row generation | Synthetic data |
| 3 | Switch the label mutators to **`method: adaptive`**, and smoke 128 rows on the same parent first | Fixes the skew in lesson 4. Proposed after the smoke run but not applied to the 3,000-row generation | Synthetic data |
| 4 | Weight the problem mutator toward the test rate (about 1 problem to 3 ok) and drop or down-weight upper case | The generated mix is 51% problems and 28% upper case against 14% and 0% in the test set | Synthetic data |
| 5 | Add a **`hidden problem`** value to the problem mutator, weighted up: an entry that reads routine but the earlier entries show a problem | It is the case large models miss most | Synthetic data |
| 6 | Aim top-ups at the **largest error groups** from each training (300 to 700 rows per top-up, one change per iteration) | hackathon.md: aimed top-ups help when the student is wrong where the teacher is right. The 500-row top-up was a random sample, not aimed | Iterate |
| 7 | Train on mixed-case copies of upper-case reports, so the model itself flags sentence-case kicks and overpull | Today the safety terms catch them; the model alone does not | Training |
| 8 | Drop generated rows whose answer is not a label before building a mix | One malformed row reached the shipped activity training mix | Synthetic data |

Done: the problem detector's alert threshold, chosen from the model's probability on training wells
outside the test set (section above).
