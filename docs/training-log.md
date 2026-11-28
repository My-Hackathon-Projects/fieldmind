# Training log

Every step taken to build the two FieldMind classifiers on distil labs, with what it showed and what
it cost. Scores are on the same 400 real entries from wells the models never saw (the F-11 well with
its sidetracks, and F-10), labelled by the drilling crews themselves. Every score here is re-checked
in [verification.md](verification.md).

## The task as the data showed it

- **A problem flag covers a stretch of time, not one sentence.** When something goes wrong, the crew
  flags every entry until it is solved, including routine lines. Of all problem entries, 76.6% sit
  in a run of two or more flagged entries in one report, and 60.8% name no problem word at all
  (stuck, loss, leak, fail, repair, overpull and similar). Judging one line alone cannot recover
  that.
- **So each entry is classified together with the two entries before it** in the same report. With
  this context, the TF-IDF baseline reaches activity macro-F1 0.529 and problem precision 0.50 on
  the full held-out set (3,038 entries). The scores of the same baseline without context were not
  kept, so they are not given here.

## Teacher rounds (GLM-5.3, low thinking)

| Round | What changed | Activity accuracy / macro-F1 | Problem F1 (precision, recall) | Cost |
| --- | --- | --- | --- | --- |
| 1 | Label definitions from the most distinctive words per label | 0.43 / 0.40 (two runs, ±0.003) | 0.39 (0.28, 0.66) (two runs) | $6.56 |
| 2 | Activity: every boundary stated, the 50 crew codes inside `other` listed. Problem: two crew conventions | **0.505 / 0.43** (two runs, identical accuracy) | 0.40 (0.32, 0.54) and 0.37 (0.30, 0.50) (two runs) | $6.56 |

Round 2 kept: activity gained 8 points, far above the run-to-run noise; problem F1 stayed within the
noise (mean 0.39, precision 0.31, recall 0.52) while accuracy rose from 0.71 to 0.77.

## The comparison (same 400 rows)

| Method | Activity accuracy / macro-F1 | Problem F1 (precision, recall) |
| --- | --- | --- |
| Majority class | 0.27 / 0.03 | 0.00 |
| Keyword rules | n/a | 0.29 (0.29, 0.29) |
| TF-IDF + logistic regression, trained on the real labels | 0.56 / 0.53 | 0.40 (0.53, 0.32) |
| GLM-5.3 teacher, zero-shot (mean of two runs) | 0.505 / 0.43 | 0.39 (0.31, 0.52) |
| GPT-6.1 Terra, zero-shot (v2 prompt) | 0.52 / 0.50 | 0.41 (0.33, 0.54) |
| Kimi K3.1 Pro, zero-shot (v2 prompt) | 0.495 / 0.45 | 0.45 (0.37, 0.57) |
| Claude Sonnet 5.5, zero-shot (v2 prompt) | 0.41 / 0.46 (111 answers were prose, not a label) | 0.39 (0.29, 0.61) |
| **FieldMind, Qwen3-0.6B on the laptop** | **0.655 / 0.627** | model alone 0.39 (0.59, 0.29); shipped detector 0.37 (0.43, 0.32) |

Every large model lands between 0.37 and 0.45 problem F1: the crews' convention is not learnable
from a written definition. A plain classifier trained on their labels already matches them. That is
why the student is trained on real crew-labelled entries, not only on teacher-written examples.

On activity the shipped student beats GPT-6.1 Terra, the best large model, by 13.5 points
[+8.3, +18.8] (exact McNemar p = 1.1e-6), and its teacher by 15 points.

## Trainings

Scores on the 400 held-out rows. Activity: accuracy / macro-F1. Problem: F1 (precision, recall),
accuracy. "Base" is the same student before training, as reported by the platform; no base
predictions were kept. A local re-check of the base Qwen3-0.6B (Q8_0, greedy, same prompt) gives
activity accuracy 0.32 and problem accuracy 0.165, because it calls almost every entry a problem.

| Iteration | Training data | Student | Activity (base → tuned) | Problem (base → tuned) | Cost |
| --- | --- | --- | --- | --- | --- |
| 1 | Real crew labels, capped per label (6,338 / 5,341 rows) | Qwen3-0.6B | 0.31 → 0.45 / 0.43 | acc 0.24 → 0.81; F1 0.40 (0.36, 0.45) | $0.42 |
| 1 | Same | Qwen3.5-0.8B | 0.13 → **0.54 / 0.50** | acc 0.63 → **0.84; F1 0.435 (0.42, 0.45)** | $0.42 |
| 2 | Every real training entry, natural mix (19,490 rows) | Qwen3-0.6B | **0.64 / 0.60** | acc 0.875; F1 0.39 (0.62, 0.29) | $1.35 |
| 2 | Same | Qwen3.5-0.8B | 0.13 → 0.60 / 0.57 | acc **0.885**; F1 0.44 (**0.69**, 0.32) | $1.35 |
| Sweep | Every real entry plus 500 synthetic rows (19,990 rows) | Qwen3-0.6B | 0.64 / 0.66 (second run 0.62 / 0.62) | n/a | not recorded |

Iteration 1 capped the rows per label, which under-weighted the common codes (`other` alone is 27%
of the test set). Training on every real entry in its natural mix lifted the 0.6B activity student
from 0.45 to 0.64 accuracy, past TF-IDF (0.56) and every large model (best: GPT-6.1 at 0.52). For
problems the natural mix trades recall for precision: the 0.8B student reaches the best accuracy and
precision of any method at the same F1 (0.44). Training noise on problem F1 is about 7 points (two
identical 0.8B runs scored 0.44 and 0.37), so 0.43 to 0.45 is a tie.

**Shipped:** activity is the sweep model (every real entry plus 500 synthetic rows), problem is the
iteration-2 Qwen3-0.6B. The 0.6B problem model was chosen over the 0.8B because its F1 is the same
within the noise and it is the size that fits the phone. The sweep points that use fewer real rows,
or only synthetic rows, are measurements, not iterations of the shipped model; the shipped lineage
only added rows.

## Real against synthetic data

The same Qwen3.5-0.8B student, trained four ways and scored on the same 400 rows. The synthetic
rows are 1,500 teacher-written examples generated from the seeds.

| Training data | Activity | Problem F1 (precision, recall) |
| --- | --- | --- |
| Synthetic only | 0.385 / 0.35 | 0.30 (0.23, 0.46) |
| Real, capped per label | 0.54 / 0.50 | 0.435 (0.42, 0.45) |
| Real, capped, plus 1,500 synthetic | 0.54 / 0.56 | 0.45 (0.43, 0.46) |
| Every real entry | **0.60 / 0.57** | 0.44 (0.69, 0.32) |

A student trained only on teacher-written rows scores below the teacher that wrote them (problem
F1 0.30 against 0.39). It over-flags, and two causes fit: it copies the teacher's habit, which the
validator (the same teacher) cannot catch, and the generated rows are 51% problems against 14% in
the test set. Synthetic rows on top of a capped real set help slightly, but less than using every
real entry. The data-mix sweep with training-noise runs settles it
([evaluation.md](evaluation.md)): real labels stay the base. The 500-row synthetic top-up raises
16-label macro-F1, but the gain rests on three labels with one test row each, and accuracy is
unchanged. The problem part of the sweep used the 0.8B student, not the shipped 0.6B.

## Running on the laptop

**Shipped models.** Both are Qwen3-0.6B, merged, converted to GGUF and quantised to Q8_0: 610 MiB
per file (639,446,880 bytes). Measured one request at a time on the default Metal path, warm:

| Model | Laptop accuracy | Other | Agreement with the platform | Median (p95) per entry |
| --- | --- | --- | --- | --- |
| Activity | 0.655 | macro-F1 0.627 | 90.0% | 39 ms (60 ms) |
| Problem, model alone | 0.8725 | F1 0.386, precision 0.59 | 98.75% | 24 ms (39 ms) |

distil samples its answers: the shipped Qwen3-0.6B clients use temperature 0.7 and top_p 0.8. The
laptop takes the most likely label. Neither accuracy difference against the platform is
significant (activity 0.655 against 0.6375, exact McNemar p = 0.23). Earlier notes gave 120 ms and
68 ms per entry; those were measured four requests at a time, so they include queueing.

**The problem alert.** The app does not use the model's top label alone. It alerts when P(problem)
is at least 0.25, or when the entry names a safety term (kick, stuck pipe, losses, overpull and
similar). The threshold was chosen on training wells, so it is in-sample for the model. On all
3,038 test-well entries this catches 93 of 131 crew problem events (71%) instead of 83 (63%), at
0.49 false-alarm events per report-day instead of 0.19. Details and the full table:
[evaluation.md](evaluation.md).

**Iteration-1 history.** The first laptop test used the iteration-1 problem model (Qwen3.5-0.8B),
quantised to Q8_0 (774 MiB). The full-precision F16 file scored the same accuracy as the platform
(0.8375) and matched its labels on 94.5% of rows. That model's distil client sampled at temperature
1.0, and two sampled laptop runs of it agreed with each other on only 95.75%, so the conversion was
faithful. The iteration-2 activity model (Qwen3-0.6B, all real) scored 0.6375 accuracy and 0.66
macro-F1 on the laptop against 0.64 and 0.60 on the platform; its labels matched the platform's on
85% of rows, while its own Q8_0 and F16 files agreed on 97.5%.

## Spend

Recorded from the platform at 16:40, before the later runs (the data-mix sweep and its 3,000-row
generation among them). These figures were not updated after that and were not re-checked, so no
total is given.

Teacher rounds $13.12; large-model comparisons $30.14 (v1 prompt $10.66, v2 prompt with Kimi $19.48);
synthetic smoke runs $0.61; synthetic generations $13.97; trainings $3.54.
