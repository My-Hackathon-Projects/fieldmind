# fieldmind-problem

Entry: B (upload)   ·   Backend: CLI
Task type: question-answering (label)   ·   Teacher: zai.glm-5.3-low-thinking   ·   Student(s): Qwen3-0.6B, Qwen3.5-0.8B (size sweep also Qwen3-1.7B, Qwen3.5-2B)
Metric: binary (exact label = accuracy); F1, precision and recall of the problem class reported next to it and used for the decisions   ·   Judge: zai.glm-5.3-low-thinking (rubric in job_description.json; not used for any headline number)
Budget: approved by the user, every job priced with --dry-run   ·   Spent: about $61 for both tasks together, as recorded in docs/training-log.md § Spend (written 16:40, never updated); jobs after 16:40 (ablation trainings, size runs, the 3,000-row generation, the sweep trainings) not recorded
Review thresholds: not recorded (the blind review was skipped, see Rules)
Run sizes: smoke 128 rows, first train set 1,500 rows, top-up 300 to 700 rows (hackathon.md); the second generation was one 3,000-row job for the data-mix sweep

Phase status: 0 done · 1 done · 2 done (job description v2, frozen at commit 3aca7bf) · 3 done (400 real held-out rows) · 4 done (stopped; shipped model chosen) · 5 done on the laptop (GGUF Q8_0 served by llama-server, scored on the same 400 rows; no distil inference endpoint)
Root Dataset: 76c9627a-f4e0-4b2c-95e5-0b5c1c2f1f1c (job description v1 at commit c7e54dd); v2 root: 549156f6-ce59-470b-93c4-21bc3bc58b3a
Test set: 400 real rows from held-out wells (F-11 slot, F-10), sampled with seed 7, identical in every predictions file; one row group (real crew labels); 56 problem, 344 ok (14.0%)
Target: F1 0.388 (GLM-5.3 teacher, prompt v2, mean of 2 runs; precision 0.31, recall 0.52; accuracy 0.771). Per hackathon.md no extra target models; frontier models were run for comparison only (Kimi K3.1 Pro F1 0.451, GPT-6.1 Terra 0.405, Claude Sonnet 5.5 0.389)
Teacher score: prompt v2 runs F1 0.403, 0.373 (accuracy 0.7775, 0.765); prompt v1 runs F1 0.3895, 0.3915 (accuracy 0.710, 0.7125)
Noise: evaluation ±0.002 F1 and ±0.0025 accuracy (v1 runs), ±0.029 F1 and ±0.0125 accuracy (v2 runs); training ±0.071 F1 and ±0.005 accuracy (all-real Qwen3.5-0.8B, seeds default and 124: 0.439 / 0.885 against 0.368 / 0.880). Unstable groups: the problem class itself (56 rows; one row moves F1 by about 0.01)
Base student: platform-reported, no predictions file on disk: Qwen3-0.6B accuracy 0.24, Qwen3.5-0.8B accuracy 0.63; F1 not reported. Local check (docs/verification.md 1.4.8, base Qwen3-0.6B Q8_0, greedy): accuracy 0.165, F1 0.241 (answers problem on 384 of 400 rows)
Production model: none (entry B)
Best model: 2142df14-dfe8-44c9-baca-3550ce79518b (Qwen3-0.6B, all real; platform F1 0.390, precision 0.615, recall 0.286, accuracy 0.875; laptop Q8_0 F1 0.386, accuracy 0.8725) · shipped as models/fm-problem-q8_0.gguf. The highest raw F1 is 9364a951 (Qwen3.5-0.8B, all real plus 1,500 synthetic, 0.4615), within the 0.071 training noise
Best Dataset: ea6bde64-0f86-429d-9689-da7e9e9bbd36 (every real training entry, 19,490 rows)

## Rules

- 2026-11-28: the user delegated every gate decision (scope, plan, test set); decisions are made on evidence and logged here.
- 2026-11-28: test rows are real crew labels from held-out wells and are never changed.
- 2026-11-28: input = up to two earlier entries of the same report plus the entry (decision logged in agent-plans m3-training).
- 2026-11-28: standing rules from the distil-cli SKILL.md: fix data on the platform first; never add rows from outside the platform unless the user asks (the real crew rows are the user's own data); one change per iteration; training data only grows; price every submission with --dry-run; every score is a sample, never act on a difference smaller than its noise; cancel only on the user's say-so; log every id, score and decision.
- 2026-11-28: hackathon.md overrides: the target is the teacher's score (no extra target models); keep the best prompt round, then freeze the prompt, judge and test set.
- 2026-11-28: the blind review of a smoke (make-rows Step 3) was skipped, as hackathon.md allows, to save time. The smoke-1 rows were read by hand instead: 179 added rows, 100 problem and 79 ok (56% problem against 14% in the test set; recounted from smoke-1/output/train.jsonl). No review/ batches, labels or summary exist.
- 2026-11-28: the memory smoke before training (train-model Step 3) was skipped, as hackathon.md allows, to save time. The first trainings ran on the real-label base (uploaded crew rows with the hackathon.md batch 16 x 1), which needed no smoke; all 16 problem trainings, up to Qwen3.5-2B, finished with predictions and no out-of-memory failure.
- 2026-11-28 (recorded after the fact): this log stopped at 14:45 on the day and was completed afterwards from distil/runs/ids.sh, the run folders, docs/verification.md Part 1.1, 1.3 and 1.4, docs/training-log.md, docs/evaluation.md and the decision logs. Every score in the Ledger was recomputed from the predictions files with pipeline.evaluation.distil_predictions --positive problem. No run.md files exist.

## Lineage

Times are local (UTC+1) file or commit times on 2026-11-28. "Not recorded" means no local source holds it. Costs from docs/training-log.md are shared with the activity task where noted. Status scores: F1 (precision, recall), accuracy.

| # | Entity | Id | Parent | What it is | Cost $ | Status |
|---|---|---|---|---|---|---|
| D0 | Dataset (upload) | 76c9627a-f4e0-4b2c-95e5-0b5c1c2f1f1c | none | make data at c7e54dd: 200 seed rows (100 per label), 400 test rows, job description v1 | 0 | done |
| TE1 | TeacherEvaluation | 0ffadd33-0a53-43ca-b5ca-e4b4e81e27ae | D0 | GLM-5.3 on the 400 test rows, job description v1, run 1 | 6.56 for the 4 round-1 runs of both tasks; per run not recorded | done, 0.3895 (0.276, 0.661), 0.710 |
| TE2 | TeacherEvaluation | f710ae24-08f1-4d6e-9d56-3730cc143159 | D0 | GLM-5.3, job description v1, run 2 | in TE1 | done, 0.3915 (0.278, 0.661), 0.7125 |
| TE3 | TeacherEvaluation | 359677e3-1708-47ee-aa1c-c54ec2c8d7e9 | D0 | anthropic.claude-sonnet-5-5 (comparison only), job description v1 | 10.66 for the 4 v1 comparison runs of both tasks | done, 0.3915 (0.278, 0.661), 0.6525 (25 prose answers) |
| TE4 | TeacherEvaluation | 5725a51f-a6c6-46d5-9470-5adedcb602be | D0 | openai.gpt-6.1-terra (comparison only), job description v1 | in TE3 | done, 0.391 (0.285, 0.625), 0.7275 |
| TE5 | TeacherEvaluation | not recorded | not recorded (a Dataset with job description v2) | GLM-5.3, job description v2, run 1 (folder glm-jd-v2-r1, 14:58) | 6.56 for the 4 round-2 runs of both tasks | done, 0.403 (0.323, 0.536), 0.7775 |
| TE6 | TeacherEvaluation | not recorded | not recorded | GLM-5.3, job description v2, run 2 (folder glm-jd-v2-r2) | in TE5 | done, 0.373 (0.298, 0.500), 0.765 |
| D1 | Dataset (upload) | 549156f6-ce59-470b-93c4-21bc3bc58b3a | none | seeds v2: the same 200 seed rows and 400 test rows with job description v2 (3aca7bf) | 0 | done |
| D2 | Dataset (upload) | cb83d71c-a965-47af-8bf3-6eeb4851b9a3 | none | real crew rows capped per label, 5,341 train rows, 400 test rows, job description v2 | 0 | done |
| G1 | SyntheticDataGeneration (smoke-1) | 53f8684d-c57f-4307-80d2-ff457af4c4c1 | D1 | smoke, target 128, case mutator with 8 values weighted 2,2,2,1,2 (problem) : 4,2,2 (ok), validator on; 179 rows added (379 total) | 0.61 for both tasks' smokes | done, read by hand |
| G2 | SyntheticDataGeneration | cf57c6ec-45d7-4311-9a58-7fc692c1d30c | D1 (inferred; input folder not downloaded) | 1,500-row generation from the seeds (training input shows target 1,500) | 13.97 for the generations recorded by 16:40, both tasks; split not recorded | done |
| G3 | SyntheticDataGeneration | 6bfbbd99-1646-4ece-bceb-772c8d616caa | not recorded (most likely D2) | capped real plus 1,500 generated rows (about 6,800 rows); training input is a platform generation config with target 1,500 | in G2, not recorded separately | done |
| D3 | Dataset (upload) | ea6bde64-0f86-429d-9689-da7e9e9bbd36 | none | every real training entry in its natural mix, 19,490 rows, job description v2 (commit 9b23fbc, 15:37) | 0 | done |
| TE7 | TeacherEvaluation | 4fab3dc5-8edc-4fd6-9851-cedecc77c662 | not recorded (a Dataset with job description v2) | moonshotai.kimi-k3.1-pro-low-thinking (comparison only), job description v2 | 19.48 for the 6 v2 comparison runs of both tasks | done, 0.451 (0.372, 0.571), 0.805 |
| TE8 | TeacherEvaluation | ba809978-9909-47c1-8e30-2d70f133ad8a | not recorded | openai.gpt-6.1-terra (comparison only), job description v2 | in TE7 | done, 0.405 (0.326, 0.536), 0.780 |
| TE9 | TeacherEvaluation | 2feee335-6414-40c2-9c18-474e0a238018 | not recorded | anthropic.claude-sonnet-5-5 (comparison only), job description v2 | in TE7 | done, 0.389 (0.286, 0.607), 0.720 (5 prose answers) |
| G4 | SyntheticDataGeneration (mix-3000) | 54e168a9-e09a-49a9-ba3c-78749e365ff8 | D3 | one 3,000-row generation for the data-mix sweep, same mutator, no smoke on this parent; 3,040 rows added (22,530 total), 1,562 problem (51%) | not recorded | done |
| DM1 | Dataset (upload) | not recorded | none | mix real-1500: 1,500 real rows from D3, seed 7 | 0 | done |
| DM2 | Dataset (upload) | not recorded | none | mix real-5000: 5,000 real rows from D3, seed 7 | 0 | done |
| DM3 | Dataset (upload) | not recorded | none | mix syn-1500: 1,500 generated rows from G4 | 0 | done |
| DM4 | Dataset (upload) | not recorded | none | mix syn-all: all 3,040 generated rows from G4 | 0 | done |
| DM5 | Dataset (upload) | not recorded | none | mix real-all-syn-500: 19,490 real plus 500 generated rows (19,990) | 0 | done |
| DM6 | Dataset (upload) | not recorded | none | mix real-all-syn-1500: 20,990 rows | 0 | done |
| DM7 | Dataset (upload) | not recorded | none | mix real-all-syn-all: 22,530 rows | 0 | done |
| M1 | Training | f04c1ca7-1ea0-44ae-ae98-c7381aad53f8 | D2 | iteration 1, Qwen3-0.6B, capped real | 0.42 (training-log row; covers this student's activity and problem trainings) | done, 0.400 (0.362, 0.446), 0.8125 |
| M2 | Training | a716fba6-6322-4f29-a2e9-8dfa7ff313cf | D2 | iteration 1, Qwen3.5-0.8B, capped real (first problem GGUF, 774 MiB) | 0.42 (as M1) | done, 0.435 (0.424, 0.446), 0.8375 |
| M3 | Training | 2142df14-dfe8-44c9-baca-3550ce79518b | D3 | iteration 2, Qwen3-0.6B, all real; shipped (GGUF 19:49) | 1.35 (as M1) | done, 0.390 (0.615, 0.286), 0.875 |
| M4 | Training | ccdaa1b7-b01a-4e6c-bd00-d5ba1bb31729 | D3 | iteration 2, Qwen3.5-0.8B, all real | 1.35 (as M1) | done, 0.439 (0.692, 0.321), 0.885 |
| M5 | Training | 96ba5b03-2149-4bd5-b85a-e405b793e823 | G2 | ablation, Qwen3.5-0.8B, synthetic only (seeds plus 1,500 generated) | not recorded | done, 0.304 (0.226, 0.464), 0.7025 |
| M6 | Training | bfd317e2-fd78-4fd5-bc41-4bd4fe919316 | G3 | ablation, Qwen3.5-0.8B, capped real plus 1,500 generated | not recorded | done, 0.448 (0.433, 0.464), 0.840 |
| M7 | Training | 85c0dd37-d117-4b5e-8269-f3cbe3bdfc1f | D3 | size sweep, Qwen3-1.7B, all real | not recorded | done, 0.380 (0.652, 0.268), 0.8775 |
| M8 | Training | 59de32c0-5921-4266-a7f7-492730ab20b2 | D3 | size sweep, Qwen3.5-2B, all real | not recorded | done, 0.4565 (0.583, 0.375), 0.875 |
| M9 | Training | 2d74d2f7-f9c7-4a28-8700-be1e9b318a33 | DM1 | sweep, Qwen3.5-0.8B, real 1,500 | not recorded | done, 0.239 (0.306, 0.196), 0.825 |
| M10 | Training | be68fd97-4615-4c74-b9a1-51d7137e475b | DM2 | sweep, Qwen3.5-0.8B, real 5,000 | not recorded | done, 0.326 (0.467, 0.250), 0.855 |
| M11 | Training | 2324f3ae-c9f7-4cfb-93ea-c309ae40fad1 | D3 (inferred from mix-sweep/noise) | sweep, Qwen3.5-0.8B, all real again with random_seed 124 (training noise) | not recorded | done, 0.368 (0.700, 0.250), 0.880 |
| M12 | Training | c31fdc7f-8391-48fa-896d-9c9df259b246 | DM3 | sweep, Qwen3.5-0.8B, synthetic 1,500 | not recorded | done, 0.314 (0.216, 0.571), 0.650 |
| M13 | Training | 6e1f7ac5-c3b1-4931-94ad-b200e0e516cd | DM4 | sweep, Qwen3.5-0.8B, synthetic 3,040 | not recorded | done, 0.278 (0.202, 0.446), 0.675 |
| M14 | Training | cf9ae611-225c-44cf-aee5-89c37f977377 | DM5 | sweep, Qwen3.5-0.8B, all real plus 500 synthetic | not recorded | done, 0.375 (0.625, 0.268), 0.875 |
| M15 | Training | 9364a951-25cf-460c-850f-5ab59c25441c | DM6 | sweep, Qwen3.5-0.8B, all real plus 1,500 synthetic | not recorded | done, 0.4615 (0.818, 0.321), 0.895 |
| M16 | Training | db0551eb-0722-48ea-b6fc-64ef95f0361e | DM7 | sweep, Qwen3.5-0.8B, all real plus 3,040 synthetic | not recorded | done, 0.390 (0.714, 0.268), 0.8825 |

## Ledger, test set 400 real held-out rows (seed 7)

Target F1 0.388, accuracy 0.771 (teacher v2 mean) · Noise: evaluation ±0.029 F1 (v2), training ±0.071 F1 and ±0.005 accuracy · Base (platform-reported accuracy): Qwen3-0.6B 0.24, Qwen3.5-0.8B 0.63, Qwen3-1.7B and Qwen3.5-2B not recorded; base F1 not recorded · closed = (accuracy - base) / (target - base), on accuracy because no base F1 exists, using the base of the same student; above 1 means past the teacher

Score = F1 (precision, recall), accuracy of the problem class, recomputed with `.venv/bin/python -m pipeline.evaluation.distil_predictions <predictions.jsonl> --positive problem` (folders model-training/<run>/output and sweep-predictions/<name>). By group: the test set has one group (real held-out rows), so the column repeats the F1. vs best: F1 minus the best kept F1 at that point. Kept refers to the Dataset.

| Iteration | Hypothesis | Change | Trained on | SLM | Score | By group | closed | vs best | Cost $ | Kept |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | every large model lands near 0.39 F1 zero-shot; the crews' convention is in their labels, not in a definition | train on real crew labels, capped per label | D2 cb83d71c (5,341 rows; real labels, no review) | f04c1ca7 (Qwen3-0.6B) | 0.400 (0.362, 0.446), 0.8125 | real 0.400 | 1.08 | best | 0.42 | yes |
| 1 | same | same data, second student size | D2 (5,341) | a716fba6 (Qwen3.5-0.8B) | 0.435 (0.424, 0.446), 0.8375 | real 0.435 | 1.47 | +0.035 (within noise) | 0.42 | yes |
| 2 | the cap distorts the natural mix (14% problem in the test set) | remove the cap: every real row | D3 ea6bde64 (19,490 rows) | 2142df14 (Qwen3-0.6B) | 0.390 (0.615, 0.286), 0.875 | real 0.390 | 1.20 | -0.045 (within noise); precision 0.362 to 0.615 against M1 | 1.35 | yes (shipped) |
| 2 | same | same data, second student size | D3 (19,490) | ccdaa1b7 (Qwen3.5-0.8B) | 0.439 (0.692, 0.321), 0.885 | real 0.439 | 1.81 | +0.004 (within noise) | 1.35 | yes (Dataset) |
| A1 | measurement: can teacher-written rows replace real ones | synthetic only | G2 cf57c6ec (seeds plus 1,500 generated, about 1,700; smoke read by hand) | 96ba5b03 (Qwen3.5-0.8B) | 0.304 (0.226, 0.464), 0.7025 | real 0.304 | 0.51 | -0.135 | not recorded | rolled back (ablation) |
| A2 | measurement: do generated rows add to a capped real set | capped real plus 1,500 generated | G3 6bfbbd99 (about 6,800) | bfd317e2 (Qwen3.5-0.8B) | 0.448 (0.433, 0.464), 0.840 | real 0.448 | 1.49 | +0.009 (within noise; +0.013 vs its baseline a716fba6) | not recorded | no (ablation) |
| Z1 | does a bigger student help | Qwen3-1.7B on all real | D3 (19,490) | 85c0dd37 (Qwen3-1.7B) | 0.380 (0.652, 0.268), 0.8775 | real 0.380 | not recorded (no base) | -0.059 (within noise) | not recorded | no |
| Z2 | same | Qwen3.5-2B on all real | D3 (19,490) | 59de32c0 (Qwen3.5-2B) | 0.4565 (0.583, 0.375), 0.875 | real 0.4565 | not recorded (no base) | +0.0175 (within noise) | not recorded | no (no gain beyond noise; larger file) |
| S | measurement: value of real rows by count | real 1,500 | DM1 (1,500) | 2d74d2f7 (Qwen3.5-0.8B) | 0.239 (0.306, 0.196), 0.825 | real 0.239 | 1.38 | -0.200 | not recorded | no (measurement) |
| S | same | real 5,000 | DM2 (5,000) | be68fd97 (Qwen3.5-0.8B) | 0.326 (0.467, 0.250), 0.855 | real 0.326 | 1.59 | -0.113 | not recorded | no (measurement) |
| S | training noise | all real, random_seed 124 | D3 (19,490) | 2324f3ae (Qwen3.5-0.8B) | 0.368 (0.700, 0.250), 0.880 | real 0.368 | 1.77 | -0.071 (the noise) | not recorded | n/a (noise run) |
| S | measurement: synthetic only | synthetic 1,500 | DM3 (1,500; no review) | c31fdc7f (Qwen3.5-0.8B) | 0.314 (0.216, 0.571), 0.650 | real 0.314 | 0.14 | -0.125 | not recorded | no (measurement) |
| S | same | synthetic all | DM4 (3,040; no review) | 6e1f7ac5 (Qwen3.5-0.8B) | 0.278 (0.202, 0.446), 0.675 | real 0.278 | 0.32 | -0.161 | not recorded | no (measurement) |
| S | a small top-up helps | all real plus 500 synthetic | DM5 (19,990) | cf9ae611 (Qwen3.5-0.8B) | 0.375 (0.625, 0.268), 0.875 | real 0.375 | 1.73 | -0.064 (within noise) | not recorded | no |
| S | more synthetic helps more | all real plus 1,500 synthetic | DM6 (20,990) | 9364a951 (Qwen3.5-0.8B) | 0.4615 (0.818, 0.321), 0.895 | real 0.4615 | 1.88 | +0.0225 (within noise) | not recorded | no (no effect beyond noise) |
| S | same | all real plus 3,040 synthetic | DM7 (22,530) | db0551eb (Qwen3.5-0.8B) | 0.390 (0.714, 0.268), 0.8825 | real 0.390 | 1.79 | -0.049 (within noise) | not recorded | no |

Laptop (phase 5, not a training): 2142df14 as Q8_0 GGUF, greedy, F1 0.386 (0.593, 0.286), accuracy 0.8725, 98.75% label agreement with the platform predictions; a716fba6 as F16 accuracy 0.8375, 94.5% agreement, two sampled laptop runs agree 95.75% with each other (docs/verification.md 1.1.8; laptop files store only gold and prediction and are not readable by distil_predictions).

## Decisions

Oldest first. Times are local (UTC+1); decisions.tsv stamps are UTC and given as such.

- 2026-11-28 13:41Z (m3-training/decisions.tsv): classify each entry together with the two earlier entries of its report. Evidence: the crews flag a whole non-productive period, so routine lines inside it are flagged ("Laid out singles... checked threads" is stuck equipment) while 517 entries that mention a repair or a leak are ok; TF-IDF with 0 against 2 earlier entries: problem F1 0.381 to 0.392, precision 0.36 to 0.46. Adopted; baselines get the same input.
- 2026-11-28 14:43: job description v1 and configs committed (c7e54dd); D0 uploaded; TE1 to TE4 submitted together (GLM-5.3 twice for noise, Claude Sonnet 5.5 and GPT-6.1 Terra for comparison only).
- 2026-11-28 14:59 (13:59:57Z in m3-training/decisions.tsv): prompt v2 frozen at commit 3aca7bf. Round 2 adds the "planned tests" wording and two crew conventions (washing or reaming through a tight spot is ok; use earlier entries only while the same problem work goes on). Evidence, recomputed: GLM-5.3 F1 0.3895 / 0.3915 (v1) against 0.403 / 0.373 (v2), within the noise, while accuracy (the platform's binary metric) rose from 0.711 to 0.771 mean and macro-F1 from 0.601 to 0.624; v2 is the best round on the agreed metric. No commit touches the job descriptions after 3aca7bf, and every later run input hashes equal to the repo file (docs/verification.md 1.1.3).
- 2026-11-28 14:59 (13:59:57Z): train on real crew-labelled rows rather than only generated rows. Evidence: the teacher and two frontier models all score about 0.39 F1 zero-shot (v1: 0.3895 to 0.3915), so the crews' convention is not learnable from a definition, while 19,490 real labelled train rows exist. Iteration 1 used a per-label cap (D2, 5,341 rows).
- 2026-11-28 15:02 to 15:08: smoke-1 (G1) on D1, 179 rows added, 100 problem and 79 ok. Read by hand, blind review skipped (Rules). The problem share (56%) was not corrected before the generations; G4 produced 51% problem against 14% in the test set.
- 2026-11-28 15:37 (commit 9b23fbc): iteration 2 trains on every real entry in its natural mix (D3, 19,490 rows). Evidence, recomputed: Qwen3-0.6B accuracy 0.8125 to 0.875 and precision 0.362 to 0.615 with F1 flat (0.400 to 0.390, within the 0.071 noise); Qwen3.5-0.8B accuracy 0.8375 to 0.885, precision 0.424 to 0.692, F1 0.435 to 0.439. The natural mix trades recall for precision. No decisions.tsv row; the commit and the scores are the record.
- 2026-11-28 16:23: v2 comparison runs back (TE7 to TE9): Kimi K3.1 Pro F1 0.451, GPT-6.1 Terra 0.405, Claude Sonnet 5.5 0.389 (5 prose answers, scored wrong). Every large model lands between 0.39 and 0.45 F1.
- 2026-11-28 16:39 (15:39:54Z in m3-training/decisions.tsv): the iteration-1 problem model a716fba6 (Qwen3.5-0.8B) was converted to Q8_0 (774 MiB) and accepted at 94.5% agreement with the platform, because two sampled laptop runs agree only 95.75%. Laptop step, replaced at 19:49 by 2142df14.
- 2026-11-28 17:10 to 17:27: ablations back. Synthetic only (M5): F1 0.304, precision 0.226, below the teacher that wrote the rows (0.388). Capped real plus 1,500 generated (M6): 0.448 against 0.435 for capped real alone, within noise. The docs explain the over-flagging as the teacher's habit; the generated rows are also 51% problem against 14% in the test set, which teaches a high prior for problem.
- 2026-11-28 17:19 (commit 8051f8b; m3-mix-sweep/plan.md, base e6898ac): data-mix sweep planned before any result came in, on the current best problem student (Qwen3.5-0.8B). One 3,000-row generation on the all-real Dataset (G4), sub-sampled into mixes with seed 7, plus a second all-real training with random_seed 124 for training noise. Noise rule, fixed in the plan: "a mix is better only if it beats real-only by more than the training noise". G4 went straight to the full run without its own smoke on the new parent. m3-mix-sweep/decisions.tsv holds only its header; this entry is the record.
- 2026-11-28 18:31 to 19:40: size sweep and data-mix sweep results (recomputed). Training noise 0.071 F1 (0.439 against 0.368). Real rows beat synthetic rows: 1,500 real 0.239 F1 at precision 0.306 against synthetic-only students at precision 0.20 to 0.22; real 1,500 to 5,000 to 19,490 still rising (0.239, 0.326, 0.439 and 0.368). All real plus 500, 1,500 or 3,040 synthetic: 0.375, 0.4615, 0.390, none beyond the noise of the all-real runs. Sizes on all real: Qwen3-0.6B 0.390, Qwen3.5-0.8B 0.439, Qwen3-1.7B 0.380, Qwen3.5-2B 0.4565, none beyond the noise. Decision: real labels stay the base; no synthetic top-up for problem.
- 2026-11-28 19:41 (18:41:09Z in m4-answer/decisions.tsv): the answer model for Ask was switched from Gemma 3 4B to Qwen3-4B-Instruct-2507. This is not a distil decision: it is a local model, not trained or evaluated on the platform, and it does not touch this classifier. Noted here only so nobody looks for it in this lineage.
- 2026-11-28 19:49 (gguf-final.log; docs/evaluation.md decision 3, commit ee2478f at 20:16): ship slm 2142df14, Qwen3-0.6B trained on every real row (D3). Evidence: no student size and no data mix beats the all-real runs beyond the 0.071 F1 training noise (2142df14 0.390 against ccdaa1b7 0.439, a 0.049 gap), so the smallest student, the size that fits the phone (639,446,880 bytes at Q8_0), is used for both classifiers. Laptop Q8_0: F1 0.386, precision 0.593, accuracy 0.8725, 98.75% agreement with the platform. No decisions.tsv row records this choice. Caveat: the sweep that found no synthetic effect ran on Qwen3.5-0.8B, not on the shipped Qwen3-0.6B.

## Memorable workstream 1: aimed synthetic top-up (29 November 2026)

Goal: teach the problem model itself to flag kicks, stuck pipe, losses and overpull with an aimed
generation on the all-real Dataset, select the recipe on training-well validation slots, and ship
only if it beats the shipped model on the 2,638 clean test-well entries beyond training noise
without raising false alarms per report-day by more than 0.1. Budget: up to $100 of credits
(user approved); balance at start $229.38, hard floor $129.38. Branch memorable-ws1.

Rules for this section: test wells (F-10, F-11 and sidetracks) are used only to score; the
mutator values, generation instructions and validator were written by hand from the problem
categories and the task description, with style compared against training-well rows only (not
the four validation slots used for selection). task_description is unchanged (the aimed job
description in distil/problem/aimed/job_description.json differs only in
synthetic_data_generation_instructions).

Ledger (L) and decisions (D), oldest first, local time (UTC+1):

- D 2026-11-29: parent confirmed. PRB_REAL_ALL_V2 = ea6bde64 is a direct upload with no parent,
  19,490 train rows identical (as a multiset of user text and answer) to
  distil/problem/train_real.jsonl, and the 400 test rows of distil/problem/test.jsonl; its
  config and job description equal distil/problem/config.yaml and job_description.json.
- L1 03:28: aimed smoke-1, SyntheticDataGeneration 662304e0-5921-424d-8775-a56b5751509d on
  ea6bde64, target 128 (generation_iteration_size 32, mutator_update_frequency 1, smoke weights
  2 per problem value and 1 per ok value so the review sees more problem rows), input in
  synthetic-data-generation-train/aimed-smoke-1/input. Quoted $0.30; balance before $229.38,
  right after submit $229.38 (charge not yet shown).
- D 03:33: smoke-1 read by hand, all 135 added rows (87 problem, 48 ok at the smoke weights;
  the blind review is skipped as in the earlier smoke, per hackathon.md). Every row has the
  trained format with two earlier entries, sentence case, an exact label; no entry names its
  label; every value produced rows once the adaptive sampler moved (losses and the hidden-problem
  value started at 0). Labels read correct against the task description; one debatable row (a
  bridge washed and reamed with 25 MT overpull, labelled problem). Entry length matches the
  training wells (median 98 characters against 85; 95th percentile 162 against 285). What does
  not read like crew writing: full sentences with articles ("Performed a kick drill with the
  crew. Shut in the well and practiced ..."), elaborate drill entries, and repeated kick
  patterns ("Shut in on BOP, SIDPP 18 bar, SICP 24 bar" in many rows). Fix for smoke-2: one
  sentence in the generation instructions asking for crew shorthand, short routine entries and
  varied wording; validator unchanged. Smoke-2 uses the full-run weights (problem 9 : ok 27) to
  check the mix as well.
- L2 03:34: aimed smoke-2, SyntheticDataGeneration 82f6eac2-e1b0-4fcf-b5b7-831ba7169ef5 on
  ea6bde64, target 128, full-run weights, input in aimed-smoke-2/input. Quoted $0.30; balance
  before $229.38 (the CLI still shows $229.38 after smoke-1 finished, so the smoke-1 charge was
  not visible yet).
- D 03:38, written before any training of this workstream was submitted: selection rule and
  ship rule.
  Selection. Three recipes on the training wells without the four validation slots
  (NO 15/9-F-5, F-7, F-9, F-14; 14,362 real rows): (a) real only, the control; (b) real plus the
  first 500 kept aimed rows; (c) real plus the first 1,000. Each is trained twice with the
  shipped model's config (Qwen3-0.6B, 3 epochs, batch 16, learning rate 2e-4), once with the
  default random_seed and once with random_seed 124, as the earlier noise run did. Every run is
  merged, converted and quantised to Q8_0 as make gguf does and scored on the laptop on all
  5,128 validation-slot entries (334 report-days), model alone, flagged when P(problem) >= 0.5.
  For each recipe: mean entry MCC of its two runs, mean false-alarm events per report-day.
  Noise = the largest absolute gap in entry MCC between the two runs of one recipe, over the
  three recipes. An aimed recipe qualifies when its mean MCC exceeds the control's by more than
  the noise and its mean false alarms per report-day are at most the control's plus 0.1. The
  winner is the qualifying recipe with the highest mean MCC; with none, the control wins and no
  new model is built. Event recall, entry F1, the platform scores on the 400-row validation
  sample and the demo-line probabilities are reported and decide nothing.
  Ship. The winner's recipe is retrained once on every training well (19,490 real rows plus
  the same aimed rows) and scored once on the test wells. It ships only if all hold: (1) on the
  2,638 clean test-well entries, its entry MCC (model alone, the answered label) minus the
  shipped model's is larger than the noise above and the paired bootstrap 95% interval of that
  difference lies above 0; (2) on all 3,038 test-well entries (events need whole reports), its
  false-alarm events per report-day, model alone at 0.5, are at most the shipped model's plus
  0.1, and the same holds for the full detector (model at its threshold, re-tuned on the
  validation slots by the existing rule, or a safety term) against the shipped detector.
- D 03:41: smoke-2 read by hand, all 144 added rows (44 problem, 31%, against the 25% target;
  100 ok). Every row has the trained format, an exact label and sentence case (one line starts
  "RIH WITH 8 1/2 ... TAGged bottom" and is kept by the local filter, under 0.8 capitals).
  Entries are shorter and terser than smoke-1 (median 80 characters against 85 on the training
  wells), drills read as crew lines ("Held kick drill with crew while waiting on cement unit.
  Response time 3 min"), and kick rows vary more. Labels read correct against the task
  description in every row; minor realism slips remain (850 rpm in three rows, a pit gain in
  MT in one). The look-alikes work as intended: ok rows after a solved kick, a cured loss, a
  freed string and a repaired top drive. The local filter (pipeline/evaluation/aimed_mixes.py:
  label, format, upper case, and no line repeating a test-well or validation-slot entry) drops
  0 of 135 smoke-1 rows and 0 of 144 smoke-2 rows. Smoke passes; full run with these settings.
- L3 03:42: aimed full-1, SyntheticDataGeneration 8b306d33-4c7b-4496-a8c4-7bf6cc44a15a on
  ea6bde64, target 1,200 (enough for the 1,000-row top-up after the local filter), settings of
  smoke-2 with the full-run weights; input in aimed-full-1/input, identical to
  distil/problem/aimed/config.yaml and job_description.json. Quoted $2.73; balance before
  $229.38 (no smoke charge visible yet).
- D 03:48: full-1 done, 1,201 rows added (validator 1,201 of 1,218 accepted; 20,691 train rows
  in 8b306d33). A read of 20 random kept rows found no wrong label. Local filter
  (python -m pipeline.evaluation.aimed_mixes build --generated aimed-full-1/output/train.jsonl):
  1,187 kept (346 problem, 29%), dropped 9 with a line in upper case, 4 not in the trained
  format, 1 answer not exactly a label; 0 repeat a test-well or validation-slot entry. Kept rows
  in one seeded order in data/mixes/problem/aimed-rows.jsonl, so the 500-row top-up is the start
  of the 1,000-row one. Mixes (train rows, problem rows): aimed-sel-real 14,362 (1,827),
  aimed-sel-real-500 14,862 (1,954), aimed-sel-real-1000 15,362 (2,118), aimed-all-real-500
  19,990 (2,468), aimed-all-real-1000 20,490 (2,632). Selection mixes carry as test.jsonl 400
  validation-slot entries (seed 7), so the platform never scores them on a test well; the
  aimed-all mixes carry the locked 400 test rows, as ea6bde64 does.
- D 03:50: selection Datasets uploaded (free) with distil/problem/config.yaml and
  job_description.json: aimed-sel-real d4a8b193-b2aa-4b79-a1a7-99764d31de82, aimed-sel-real-500
  d95471a3-5a2e-41d8-8a25-d371933959d1, aimed-sel-real-1000
  cf4f1d40-b652-4f0e-9090-0626d73e8103 (matched by train size in bytes).
- L4 03:51: six selection trainings, Qwen3-0.6B, shipped config; the seed-124 runs add only
  base.random_seed: 124 (inputs in model-training/aimed-sel-<recipe>-seed-<seed>/input).
  real default 4c1ff56a-b380-44fe-b1a6-7b69b656f21c ($0.49), real 124
  6597d24c-c03f-414d-823c-1117c1c90c91 ($0.49), 500 default
  3b58f3c1-2a11-4b18-b0b8-dfe5ad9c8764 ($0.50), 500 124 2e766852-5a67-4b6e-b234-797671b1bbd1
  ($0.50), 1000 default 99dfe006-c57a-4afb-9223-cab0a4f99046 ($0.51), 1000 124
  194b0b3c-3c61-478c-9d09-991ee8524996 ($0.51). Quoted $3.00 in all. Balance before $229.38,
  after $226.92 (the first drop shown by the CLI since the session started: $2.46 for
  everything so far, against $6.33 quoted; the platform evidently bills some jobs later).
- D 03:58: final Datasets uploaded ahead of the selection (free; only the winner's will be
  trained): aimed-all-real-500 dccccee9-5201-4e9f-bc8e-371dbd5f6695 (19,990 train rows),
  aimed-all-real-1000 9e59960b-64e0-46b8-93c5-7a09063c6d22 (20,490); test.jsonl identical to
  distil/problem/test.jsonl (checked with cmp).
- D 04:28: the six selection trainings succeeded. Platform binary accuracy on the 400
  validation-slot rows (sampled answers; reported, decides nothing): real 0.895 and 0.885,
  +500 0.9025 and 0.900, +1000 0.910 and 0.895 (default seed, then seed 124). Balance $226.41.
  Each is now merged, converted and quantised to Q8_0 into models/aimed/ (new files only) and
  scored on the laptop on the 5,128 validation-slot entries and the demo lines (outputs in
  logs/memorable-ws1/).
- D 04:40: selection result (python -m pipeline.evaluation.candidates select --control real,
  outputs in logs/memorable-ws1/selection.json), 5,128 validation-slot entries, 334
  report-days, 181 crew events, model alone at P(problem) >= 0.5:

  | Recipe | Run | MCC | F1 | Precision | Recall | Events caught | False alarms per report-day |
  | --- | --- | --- | --- | --- | --- | --- | --- |
  | real | default | 0.443 | 0.457 | 0.665 | 0.348 | 135 (0.746) | 0.156 |
  | real | 124 | 0.439 | 0.464 | 0.628 | 0.368 | 135 (0.746) | 0.228 |
  | real + 500 | default | 0.416 | 0.440 | 0.610 | 0.344 | 140 (0.773) | 0.228 |
  | real + 500 | 124 | 0.428 | 0.451 | 0.626 | 0.352 | 136 (0.751) | 0.222 |
  | real + 1,000 | default | 0.443 | 0.462 | 0.650 | 0.358 | 139 (0.768) | 0.192 |
  | real + 1,000 | 124 | 0.451 | 0.474 | 0.643 | 0.375 | 137 (0.757) | 0.222 |

  Means: real MCC 0.441 (seed gap 0.004), +500 0.422 (gap 0.012), +1,000 0.447 (gap 0.008);
  false alarms per report-day 0.192, 0.225, 0.207. Noise = 0.012. +1,000 is 0.006 above the
  control, inside the noise; +500 is below it. No aimed recipe qualifies, so by the rule the
  control wins: no model is retrained on every well, nothing is scored on the test wells, and
  no serving file changes. Event recall rose by 0.016 for both top-ups (about 3 of 181
  events), also inside the run-to-run spread (135 and 135 against 136 to 140).
  Demo lines, P(problem) of the model alone (shipped; the six runs in table order):
  overpull 0.001; 0.001, 0.002, 0.139, 0.198, 0.973, 0.007. Kick ("Took 2 m3 gain ... shut in
  well") 0.000; 0.000, 0.000, 0.014, 0.005, 0.011, 0.226. Flow check positive 0.003; 0.001,
  0.005, 0.002, 0.001, 0.079, 0.475. Stuck pipe 0.473; 0.956, 0.874, 0.986, 0.902, 0.981,
  0.985. Losses 0.952; 0.795, 0.995, 0.993, 0.992, 0.998, 0.997. Top drive, drilled, static
  loss and the three ok look-alikes stay on their side in every run. The top-up moves kicks and
  overpull in single runs only; 1,000 aimed rows (about 290 problem) do not outweigh the crews'
  labels, which call 84% of overpull entries and 94% of kick entries in the training wells ok.
- D 04:42: side finding for changes-required item 4. Repeating the threshold rule
  (problem_alerts.choose_threshold) on the control runs, which never trained on the validation
  slots, picks 0.15 in both runs (event recall 0.829 and 0.818, false alarms 0.392 and 0.500 per
  report-day), not 0.25; at the shipped 0.25 the model alone has 0.302 and 0.374 false alarms
  per report-day there, close to the 0.30 the shipped model has on the test wells. Not applied:
  it is a serving change outside this workstream.
- Spend: quoted $6.33 (smokes $0.30 + $0.30, full generation $2.73, six trainings $3.00).
  Balance $229.38 at start, $226.41 at 04:42 ($2.97 shown so far; the CLI showed no charge for
  the generations, so later lines may still arrive). Far inside the $100 budget; floor $129.38
  never approached.
- D 05:10 (correction): the 84% overpull and 94% kick shares quoted in the 04:40 entry and in
  the first draft of docs/model.md section 12 were plain substring counts (361 and 50
  training-well entries), which include kick drills, kicked-off sidetracks and small deliberate
  pulls. make evaluate now computes them in [crew_convention] with the safety-term matcher:
  overpull of 20 tonnes or more 54 of 76 ok (71%), well control terms 88 of 108 ok (81%), the
  word kick alone 2 of 3, stuck pipe terms 69 of 124 (56%), loss terms 214 of 277 (77%); the
  substring counts are kept there as plain words (302 of 361, 47 of 50). Docs use the matcher
  figures. The selection table is copied into [selection] from
  logs/evaluation/problem-aimed-selection.json (a copy of logs/memorable-ws1/selection.json).
