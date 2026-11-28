# How FieldMind uses the distil labs pipeline

distil labs' pipeline goes from a use case to an offline model: a test set, synthetic data
generation, model training, model evaluation, running on a laptop, then iterating. This page shows
how FieldMind uses each stage, what it changed, and what to improve next. The full step-by-step
record with costs is in [training-log.md](training-log.md).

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
    EVAL --> LAP["Run on the laptop<br/>merge, GGUF Q8_0, llama-server<br/>121 ms per entry, offline"]
    LAP --> IT["Iterate<br/>error analysis, one change at a time"]
    IT --> SDG
    IT --> TRAIN
```

## Stage by stage

| Stage | What distil labs provides | What FieldMind did |
| --- | --- | --- |
| **Use case** | A task description and a few examples | Two classifiers from real daily drilling reports: activity code (16 labels) and problem (problem / ok). Each entry is classified **with the two entries before it**, because crews flag a whole problem period, not one line |
| **Test set** | Rows that define "correct" | **400 real entries from held-out wells** (F-11 with its sidetracks, and F-10), labelled by the crews. Never synthetic and never edited, so every score is against real ground truth |
| **Synthetic data generation** | The teacher writes rows; **mutators** steer what each row is about; a **validator** drops wrong rows | GLM-5.3 teacher, 1,500 rows per task. Mutators below. The validator re-derives the label and rejects wrong format; it kept 163 of 172 activity rows and 179 of 191 problem rows in the smoke runs |
| **Model training** | LoRA fine-tuning of a small student | Qwen3-0.6B and Qwen3.5-0.8B, trained in parallel on the same data each time. Because we own real labels, we also train on them directly, not only on teacher-written rows |
| **Model evaluation** | Teacher and student scores | Exact label match, two teacher runs per round to measure noise, and the same 400 rows scored for GPT-6.1 Terra, Kimi K3.1 Pro, Claude Sonnet 5.5, TF-IDF and keyword rules |
| **Run on your laptop** | A LoRA adapter to deploy | Merged, converted to GGUF, quantised to Q8_0 (774 MB), served by llama-server with a grammar that only allows the labels. Same accuracy as the platform; Q8_0 and F16 agree on every row |
| **Iterate** | Repeat with a change | Two teacher rounds on the definitions, then trainings: capped real rows, all real rows, and the synthetic ablation |

### The mutators we used

Each mutator adds one line, "Generated examples should be ...", to every generation prompt.

- **Activity, `label`**: 16 values, one per label, uniform. Spreads rows over every code, including
  rare ones such as `plug_abandon_cut`.
- **Activity, `context`**: two earlier entries / one / none / all upper case, weighted 4 : 2 : 1 : 1
  to match how reports look.
- **Problem, `case`**: 8 values, weighted to the cases that matter: equipment failure, stuck pipe,
  losses or kick, failed operation, **a routine-looking step inside a problem period**, and three
  kinds of ok entry (planned work, passed tests, planned maintenance).

## The data-mix sweep: real against synthetic

The question: how much teacher-written (synthetic) data should sit next to the crews' real labels?
We trained the same student on a ladder of mixes and scored every model on the same 400 held-out
rows. Synthetic rows come from one 3,000-row generation per task on the all-real Dataset, so mixes
differ only in how many rows are used. Each task was also trained twice on identical data: the gap
between those two runs is the training noise, and a mix counts as better only if it beats real-only
by more than that noise. Rule fixed before the results came in.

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
holds only 56 problem rows.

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
   problems (precision 0.20): they learn the teacher's habit, which the teacher-run validator
   cannot catch. Decision: real labels stay the base.
2. **A small synthetic top-up helps the rarest activity labels; more hurts.** Both runs with 500
   synthetic rows beat both all-real runs on macro-F1, with accuracy unchanged. The gain sits mostly
   in labels with one or a few test rows (waiting on weather, cut, rig up and down), so we read it
   as help for rare labels, not as a general lift. Decision: the shipped activity model is all real
   plus 500 synthetic rows. Problem detection shows no effect beyond the noise either way.
3. **The smallest student is enough.** Decision: Qwen3-0.6B for both classifiers, the size that
   fits the phone (610 MB each at Q8_0).

The shipped models on the laptop (Q8_0, same 400 rows): activity accuracy 0.655, macro-F1 0.627,
120 ms per entry; problem accuracy 0.8725, F1 0.386, precision 0.59, 68 ms per entry. They agree
with distil's own predictions on 90% and 98.75% of rows; distil samples at temperature 1.0, the
laptop takes the most likely label.

## What we learned

1. **Real labels beat a written definition.** Every large model, the teacher included, scores
   about 0.39 to 0.45 problem F1 zero-shot. The crews' convention is in their labels, not in any
   definition we can write.
2. **Training on every real entry is the biggest single gain.** The 0.6B student went from 0.45 to
   **0.64 activity accuracy** (macro-F1 0.60), ahead of TF-IDF (0.56) and every large model (best
   0.52).
3. **The training mix sets the problem detector's operating point.** A balanced mix gives recall
   0.45; the natural mix gives precision 0.69 at the same F1 (0.44).
4. **The synthetic smoke rows were good but skewed.** `interruption_other` got 1 row of 163 under a
   uniform mutator, because the validator rejected most of them.

## Decisions for the next iterations

| # | Change | Why | Stage |
| --- | --- | --- | --- |
| 1 | Keep **all real rows** as the base training set; add synthetic rows on top, never instead | Lesson 2, confirmed by the data-mix sweep above | Training |
| 2 | Generate on top of the **all-real** Dataset, so the teacher sees real crew entries as exemplars | Generated rows then follow real phrasing and abbreviations | Synthetic data |
| 3 | Switch the label mutators to **`method: adaptive`** | It samples more of the labels the validator keeps rejecting, fixing the skew in lesson 4 | Synthetic data |
| 4 | Add a **`hidden problem`** value to the problem mutator, weighted up: an entry that reads routine but the earlier entries show a problem | It is the product's main value and the case large models miss most | Synthetic data |
| 5 | Aim top-ups at the **largest error groups** from each training (300 to 700 rows per top-up, one change per iteration) | hackathon.md: aimed top-ups help when the student is wrong where the teacher is right | Iterate |
| 6 | Choose the problem detector's **alert threshold** from the model's confidence, tuned on wells outside the test set | Lets us pick recall over precision for safety, instead of accepting what the training mix gives | Laptop |
