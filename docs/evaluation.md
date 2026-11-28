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
| 1 | Keep **all real rows** as the base training set; add synthetic rows on top, never instead | Lesson 2; the synthetic-only and real-plus-synthetic ablation is running to confirm | Training |
| 2 | Generate on top of the **all-real** Dataset, so the teacher sees real crew entries as exemplars | Generated rows then follow real phrasing and abbreviations | Synthetic data |
| 3 | Switch the label mutators to **`method: adaptive`** | It samples more of the labels the validator keeps rejecting, fixing the skew in lesson 4 | Synthetic data |
| 4 | Add a **`hidden problem`** value to the problem mutator, weighted up: an entry that reads routine but the earlier entries show a problem | It is the product's main value and the case large models miss most | Synthetic data |
| 5 | Aim top-ups at the **largest error groups** from each training (300 to 700 rows per top-up, one change per iteration) | hackathon.md: aimed top-ups help when the student is wrong where the teacher is right | Iterate |
| 6 | Choose the problem detector's **alert threshold** from the model's confidence, tuned on wells outside the test set | Lets us pick recall over precision for safety, instead of accepting what the training mix gives | Laptop |
