# Training log

Every step taken to build the two FieldMind classifiers on distil labs, with what it showed and what
it cost. Scores are on the same 400 real entries from wells the models never saw (the F-11 well with
its sidetracks, and F-10), labelled by the drilling crews themselves.

## The task as the data showed it

- **A problem flag covers a stretch of time, not one sentence.** When something goes wrong, the crew
  flags every entry until it is solved, including routine lines ("laid out singles, checked threads"
  is flagged *stuck equipment*), while 517 training entries that mention a repair or a leak are
  marked ok. Judging one line alone cannot recover that.
- **So each entry is classified together with the two entries before it** in the same report. On the
  TF-IDF baseline this raised activity macro-F1 from 0.473 to 0.529 and problem precision from 0.36
  to 0.50 (full held-out set).

## Teacher rounds (GLM-5.3, low thinking)

| Round | What changed | Activity accuracy / macro-F1 | Problem F1 (precision, recall) | Cost |
| --- | --- | --- | --- | --- |
| 1 | Label definitions from the most distinctive words per label | 0.43 / 0.40 (two runs, ±0.003) | 0.39 (0.28, 0.66) (two runs) | $6.56 |
| 2 | Activity: every boundary stated, the 50 crew codes inside `other` listed. Problem: two crew conventions | **0.505 / 0.43** (two runs, identical accuracy) | 0.40 / 0.37 (0.32, 0.54) | $6.56 |

Round 2 kept: activity gained 8 points, far above the run-to-run noise; problem F1 stayed within the
noise while accuracy rose from 0.71 to 0.77.

## The comparison so far (same 400 rows)

| Method | Activity accuracy / macro-F1 | Problem F1 (precision, recall) |
| --- | --- | --- |
| Majority class | 0.27 / 0.03 | 0.00 |
| Keyword rules | n/a | 0.29 (0.29, 0.29) |
| TF-IDF + logistic regression, trained on the real labels | 0.56 / 0.53 | 0.40 (0.53, 0.32) |
| GLM-5.3 teacher, zero-shot | 0.505 / 0.43 | 0.40 (0.32, 0.54) |
| GPT-6.1 Terra, zero-shot (v2 prompt) | 0.52 / 0.50 | 0.41 (0.33, 0.54) |
| Kimi K3.1 Pro, zero-shot (v2 prompt) | 0.495 / 0.45 | 0.45 (0.37, 0.57) |
| Claude Sonnet 5.5, zero-shot (v2 prompt) | 0.41 / 0.46 (111 answers were prose, not a label) | 0.39 (0.29, 0.61) |

Every large model lands near 0.39 problem F1: the crews' convention is not learnable from a written
definition. A plain classifier trained on their labels already matches them. That is why the student
is trained on 5,341 to 6,338 real crew-labelled entries, not only on teacher-written examples.

## Trainings

Scores on the 400 held-out rows. Activity: accuracy / macro-F1. Problem: F1 (precision, recall),
accuracy. "Base" is the same student before training.

| Iteration | Training data | Student | Activity (base → tuned) | Problem (base → tuned) | Cost |
| --- | --- | --- | --- | --- | --- |
| 1 | Real crew labels, capped per label (6,338 / 5,341 rows) | Qwen3-0.6B | 0.31 → 0.45 / 0.43 | acc 0.24 → 0.81; F1 0.40 (0.36, 0.45) | $0.42 |
| 1 | Same | Qwen3.5-0.8B | 0.13 → **0.54 / 0.50** | acc 0.63 → **0.84; F1 0.43 (0.42, 0.45)** | $0.42 |
| 2 | Every real training entry, natural mix (19,490 rows) | Qwen3-0.6B | **0.64 / 0.60** | acc 0.875; F1 0.39 (0.62, 0.29) | $1.35 |
| 2 | Same | Qwen3.5-0.8B | 0.13 → 0.60 / 0.57 | acc **0.885**; F1 0.44 (**0.69**, 0.32) | $1.35 |

Iteration 1 capped the rows per label, which under-weighted the common codes (`other` alone is 27%
of the test set). Training on every real entry in its natural mix lifted the 0.6B activity student
from 0.45 to 0.64 accuracy, past TF-IDF (0.56) and every large model (best: GPT-6.1 at 0.52). For
problems the natural mix trades recall for precision: the 0.8B student reaches the best accuracy and
precision of any method at the same F1 (0.44); with 56 problem rows in the test set, one row moves F1
by about 0.01, so 0.43 to 0.45 is a tie.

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
F1 0.30 against 0.40): it copies the teacher's habit of over-flagging, and the validator, being the
same teacher, cannot catch that. Synthetic rows on top of a capped real set help slightly, but less
than using every real entry. The data-mix sweep with training-noise runs settles it
([evaluation.md](evaluation.md)): real labels stay the base, and only a 500-row synthetic top-up
helps, on the rarest activity labels.

## Running on the laptop

The iteration-1 problem model (Qwen3.5-0.8B) was merged, converted to GGUF and quantised to Q8_0
(774 MB). On this MacBook it answers the 400 test rows in 121 ms each (median), with the same
accuracy as the platform (0.8375). Its labels match the platform's on 94.5% of rows; distil samples
at temperature 1.0, and two sampled runs of the same model agree on only 95.75%, so the conversion is
faithful. Q8_0 and full-precision F16 agree on every row, at half the size.

The iteration-2 activity model (Qwen3-0.6B) is 604 MB at Q8_0 and takes 131 ms per entry (median).
It scores 0.6375 accuracy and 0.66 macro-F1 against 0.64 and 0.60 on the platform. With 16 labels,
temperature-1.0 sampling flips more answers, so its labels match the platform's on 85% of rows,
while Q8_0 and F16 agree on 97.5%: the gap comes from sampling, not from the conversion.

The shipped models are both Qwen3-0.6B at Q8_0 (610 MB each). Activity, trained on every real
entry plus 500 synthetic rows: accuracy 0.655, macro-F1 0.627, 120 ms per entry, 90% agreement
with the platform. Problem, trained on every real entry: accuracy 0.8725, F1 0.386, 68 ms per
entry, 98.75% agreement.

## Spend

Teacher rounds $13.12; large-model comparisons $30.14 (v1 prompt $10.66, v2 prompt with Kimi $19.48);
synthetic smoke runs $0.61; synthetic generations $13.97; trainings $3.54. Total about $61.
