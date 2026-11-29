# fieldmind-activity

Entry: B (upload)   ·   Backend: CLI
Task type: question-answering (label)   ·   Teacher: zai.glm-5.3-low-thinking   ·   Student(s): Qwen3-0.6B, Qwen3.5-0.8B (size sweep also Qwen3-1.7B, Qwen3.5-2B)
Metric: binary (exact label = accuracy); macro-F1 over the 16 labels reported next to it   ·   Judge: zai.glm-5.3-low-thinking (rubric in job_description.json; not used for any headline number)
Budget: approved by the user, every job priced with --dry-run   ·   Spent: about $61 for both tasks together, as recorded in docs/training-log.md § Spend (written 16:40, never updated); jobs after 16:40 (ablation trainings, size runs, the 3,000-row generation, the sweep and confirm trainings) not recorded
Review thresholds: not recorded (the blind review was skipped, see Rules)
Run sizes: smoke 128 rows, first train set 1,500 rows, top-up 300 to 700 rows (hackathon.md); the second generation was one 3,000-row job for the data-mix sweep

Phase status: 0 done · 1 done · 2 done (job description v2, frozen at commit 3aca7bf) · 3 done (400 real held-out rows) · 4 done (stopped; shipped model chosen) · 5 done on the laptop (GGUF Q8_0 served by llama-server, scored on the same 400 rows; no distil inference endpoint)
Root Dataset: 0c1001a7-8737-474b-8e1f-e0d91868c951 (job description v1 at commit c7e54dd); v2 root: 9c6ccb2d-b394-440e-930d-dfb0788c3051
Test set: 400 real rows from held-out wells (F-11 slot, F-10), sampled with seed 7, identical in every predictions file; one row group (real crew labels); label counts: other 107, drilling_drill 50, drilling_casing 46, drilling_trip 42, interruption_other 31, plug_abandon_other 29, drilling_bop_wellhead_equipment 20, workover_wire_line 19, completion_bop_wellhead_equipment 16, interruption_repair 14, plug_abandon_cement_plug 13, completion_completion_string 6, completion_circulating_conditioning 4, three labels with 1 row each
Target: 0.505 accuracy (GLM-5.3 teacher, prompt v2, mean of 2 runs; macro-F1 0.434). Per hackathon.md no extra target models; frontier models were run for comparison only (GPT-6.1 Terra 0.520 / 0.496, Kimi K3.1 Pro 0.495 / 0.449, Claude Sonnet 5.5 0.4125 / 0.456)
Teacher score: prompt v2 runs 0.505, 0.505 (macro-F1 0.427, 0.441); prompt v1 runs 0.4275, 0.425 (macro-F1 0.399, 0.396)
Noise: evaluation ±0.0025 accuracy (v1 runs), 0.000 accuracy and 0.014 macro-F1 (v2 runs); training ±0.0325 accuracy and ±0.026 macro-F1 (all-real Qwen3-0.6B, seeds default and 124: 0.640 / 0.602 against 0.6075 / 0.576); the all-real plus 500 synthetic pair spread 0.020 accuracy and 0.041 macro-F1. Unstable groups: interruption_waiting_on_weather, plug_abandon_cut, workover_rig_up_down (1 test row each; each moves macro-F1 by up to 0.0625)
Base student: platform-reported, no predictions file on disk: Qwen3-0.6B 0.31 accuracy, Qwen3.5-0.8B 0.13 accuracy; macro-F1 not reported. Local check (docs/verification.md 1.4.8, base Qwen3-0.6B Q8_0, greedy): 0.320 / 0.088
Production model: none (entry B)
Best model: 0fa3da26-cde7-4a80-8df4-ba90bb5d6b80 (Qwen3-0.6B, all real plus 500 synthetic; platform 0.6375 / 0.662; laptop Q8_0 0.655 / 0.627) · shipped as models/fm-activity-q8_0.gguf
Best Dataset: the uploaded mix data/mixes/activity/real-all-syn-500 (19,990 rows: all 19,490 real rows of 0cdf9c2d-08e3-4262-b227-4b54d9295997 plus 500 rows sampled with seed 7 from generation 805e2f22-c21f-499a-9e30-0c34537bf999); its Dataset id is not recorded

## Rules

- 2026-11-28: the user delegated every gate decision (scope, plan, test set); decisions are made on evidence and logged here.
- 2026-11-28: test rows are real crew labels from held-out wells and are never changed.
- 2026-11-28: input = up to two earlier entries of the same report plus the entry (decision logged in agent-plans m3-training).
- 2026-11-28: standing rules from the distil-cli SKILL.md: fix data on the platform first; never add rows from outside the platform unless the user asks (the real crew rows are the user's own data); one change per iteration; training data only grows; price every submission with --dry-run; every score is a sample, never act on a difference smaller than its noise; cancel only on the user's say-so; log every id, score and decision.
- 2026-11-28: hackathon.md overrides: the target is the teacher's score (no extra target models); keep the best prompt round, then freeze the prompt, judge and test set.
- 2026-11-28: the blind review of a smoke (make-rows Step 3) was skipped, as hackathon.md allows, to save time. The smoke-1 rows were read by hand instead: 163 added rows, label mix skewed (interruption_other 1 of 163, completion_completion_string 23), 42 of 163 all upper case (recounted from smoke-1/output/train.jsonl; finding in docs/evaluation.md lesson 4). No review/ batches, labels or summary exist.
- 2026-11-28: the memory smoke before training (train-model Step 3) was skipped, as hackathon.md allows, to save time. The first trainings ran on the real-label base (uploaded crew rows with the hackathon.md batch 16 x 1), which needed no smoke; all 17 activity trainings, up to Qwen3.5-2B, finished with predictions and no out-of-memory failure.
- 2026-11-28 (recorded after the fact): this log stopped at 14:45 on the day and was completed afterwards from distil/runs/ids.sh, the run folders, docs/verification.md Part 1.1, 1.3 and 1.4, docs/training-log.md, docs/evaluation.md and the decision logs. Every score in the Ledger was recomputed from the predictions files with pipeline.evaluation.distil_predictions. No run.md files exist.

## Lineage

Times are local (UTC+1) file or commit times on 2026-11-28. "Not recorded" means no local source holds it. Costs from docs/training-log.md are shared with the problem task where noted.

| # | Entity | Id | Parent | What it is | Cost $ | Status |
|---|---|---|---|---|---|---|
| D0 | Dataset (upload) | 0c1001a7-8737-474b-8e1f-e0d91868c951 | none | make data at c7e54dd: 640 seed rows (40 per label), 400 test rows, job description v1 | 0 | done |
| TE1 | TeacherEvaluation | d076d81e-0847-49a8-a828-0e7101f12266 | D0 | GLM-5.3 on the 400 test rows, job description v1, run 1 | 6.56 for the 4 round-1 runs of both tasks; per run not recorded | done, 0.4275 / 0.399 |
| TE2 | TeacherEvaluation | 80285c70-016a-4222-9a9c-fb89009ce3e8 | D0 | GLM-5.3, job description v1, run 2 | in TE1 | done, 0.425 / 0.396 |
| TE3 | TeacherEvaluation | e36b3848-4118-4653-90ec-fbd87e2a9557 | D0 | anthropic.claude-sonnet-5-5 (comparison only), job description v1 | 10.66 for the 4 v1 comparison runs of both tasks | done, 0.395 / 0.412 (68 prose answers) |
| TE4 | TeacherEvaluation | 65718bf8-d2bb-41f5-aee7-64ab130151bf | D0 | openai.gpt-6.1-terra (comparison only), job description v1 | in TE3 | done, 0.470 / 0.444 |
| TE5 | TeacherEvaluation | not recorded | not recorded (a Dataset with job description v2) | GLM-5.3, job description v2, run 1 (folder glm-jd-v2-r1, 14:57) | 6.56 for the 4 round-2 runs of both tasks | done, 0.505 / 0.427 |
| TE6 | TeacherEvaluation | not recorded | not recorded | GLM-5.3, job description v2, run 2 (folder glm-jd-v2-r2) | in TE5 | done, 0.505 / 0.441 |
| D1 | Dataset (upload) | 9c6ccb2d-b394-440e-930d-dfb0788c3051 | none | seeds v2: the same 640 seed rows and 400 test rows with job description v2 (3aca7bf) | 0 | done |
| D2 | Dataset (upload) | 59a8d81b-ad98-4ef9-b5d2-0e253d0ff2bd | none | real crew rows capped per label, 6,338 train rows, 400 test rows, job description v2 | 0 | done |
| G1 | SyntheticDataGeneration (smoke-1) | 8fa6c07f-685e-4af7-bafe-5e2aa65c8f33 | D1 | smoke, target 128, label mutator uniform over 16, context mutator 4:2:1:1, validator on; 163 rows added (803 total) | 0.61 for both tasks' smokes | done, read by hand |
| G2 | SyntheticDataGeneration | 2de8ebac-0d71-4e71-b65c-3f2fed7f8053 | D1 (inferred; input folder not downloaded) | 1,500-row generation from the seeds (training input shows target 1,500) | 13.97 for the generations recorded by 16:40, both tasks; split not recorded | done |
| G3 | SyntheticDataGeneration | 345503a9-9eee-4cf4-9295-3058d813323b | not recorded (most likely D2) | capped real plus 1,500 generated rows (about 7,800 rows); training input is a platform generation config with target 1,500 | in G2, not recorded separately | done |
| D3 | Dataset (upload) | 0cdf9c2d-08e3-4262-b227-4b54d9295997 | none | every real training entry in its natural mix, 19,490 rows, job description v2 (commit 9b23fbc, 15:37) | 0 | done |
| TE7 | TeacherEvaluation | 8fca0981-6906-454a-9d7a-a8c5c00c2006 | not recorded (a Dataset with job description v2) | moonshotai.kimi-k3.1-pro-low-thinking (comparison only), job description v2 | 19.48 for the 6 v2 comparison runs of both tasks | done, 0.495 / 0.449 |
| TE8 | TeacherEvaluation | 5180df3c-32d8-4ea9-9578-697c649745fc | not recorded | openai.gpt-6.1-terra (comparison only), job description v2 | in TE7 | done, 0.520 / 0.496 |
| TE9 | TeacherEvaluation | 841bba66-5f78-476f-ad65-c9fb1111d9e2 | not recorded | anthropic.claude-sonnet-5-5 (comparison only), job description v2 | in TE7 | done, 0.4125 / 0.456 (111 prose answers) |
| G4 | SyntheticDataGeneration (mix-3000) | 805e2f22-c21f-499a-9e30-0c34537bf999 | D3 | one 3,000-row generation for the data-mix sweep, same mutators, no method: adaptive, no smoke on this parent; 3,009 rows added (22,499 total) | not recorded | done |
| DM1 | Dataset (upload) | not recorded | none | mix real-1500: 1,500 real rows from D3, seed 7 | 0 | done |
| DM2 | Dataset (upload) | not recorded | none | mix real-5000: 5,000 real rows from D3, seed 7 | 0 | done |
| DM3 | Dataset (upload) | not recorded | none | mix syn-1500: 1,500 generated rows from G4 | 0 | done |
| DM4 | Dataset (upload) | not recorded | none | mix syn-all: all 3,009 generated rows from G4 | 0 | done |
| DM5 | Dataset (upload) | not recorded | none | mix real-all-syn-500: 19,490 real plus 500 generated rows (19,990) | 0 | done |
| DM6 | Dataset (upload) | not recorded | none | mix real-all-syn-1500: 20,990 rows | 0 | done |
| DM7 | Dataset (upload) | not recorded | none | mix real-all-syn-all: 22,499 rows | 0 | done |
| M1 | Training | f97fec09-88e3-47b2-afbb-e354aeebd310 | D2 | iteration 1, Qwen3-0.6B, capped real | 0.42 (training-log row; covers this student's activity and problem trainings) | done, 0.4475 / 0.428 |
| M2 | Training | d8856638-bbd0-4619-aa0f-7db1abf9ff19 | D2 | iteration 1, Qwen3.5-0.8B, capped real | 0.42 (as M1) | done, 0.5375 / 0.497 |
| M3 | Training | 667f08e2-a8ea-4042-864c-1d8f14fa32eb | D3 | iteration 2, Qwen3-0.6B, all real (first activity GGUF, 17:25) | 1.35 (as M1) | done, 0.640 / 0.602 |
| M4 | Training | f633c40a-d8d2-45ef-a359-a199dcfbf5ba | D3 | iteration 2, Qwen3.5-0.8B, all real | 1.35 (as M1) | done, 0.6025 / 0.573 |
| M5 | Training | 1a0e237b-080a-4c3c-b64e-b938b73c3513 | G2 | ablation, Qwen3.5-0.8B, synthetic only (seeds plus 1,500 generated) | not recorded | done, 0.385 / 0.348 |
| M6 | Training | 290d64c3-b882-4cde-a091-9fb12d5f9675 | G3 | ablation, Qwen3.5-0.8B, capped real plus 1,500 generated | not recorded | done, 0.5425 / 0.559 |
| M7 | Training | 371c0789-502e-4f57-bd80-f9b313702b28 | D3 | size sweep, Qwen3-1.7B, all real | not recorded | done, 0.575 / 0.536 |
| M8 | Training | 828ce9b9-e700-4227-8020-defdbb59b4aa | D3 | size sweep, Qwen3.5-2B, all real | not recorded | done, 0.635 / 0.605 |
| M9 | Training | cca441bd-9246-4cf1-a9f4-c368510fbbf0 | DM1 | sweep, Qwen3-0.6B, real 1,500 | not recorded | done, 0.450 / 0.468 |
| M10 | Training | 627e2bf3-45d2-495d-a65a-77ffad1527d0 | DM2 | sweep, Qwen3-0.6B, real 5,000 | not recorded | done, 0.525 / 0.492 |
| M11 | Training | ad9a95d4-4ce6-456c-94c0-c534f16b34e7 | D3 (inferred from mix-sweep/noise) | sweep, Qwen3-0.6B, all real again with random_seed 124 (training noise) | not recorded | done, 0.6075 / 0.576 |
| M12 | Training | 6aad847b-6ee1-417e-b647-2e1ee82a6c77 | DM3 | sweep, Qwen3-0.6B, synthetic 1,500 | not recorded | done, 0.3675 / 0.291 (11 prose answers) |
| M13 | Training | 9ce6bbc7-65c1-4b3d-9e2f-5e54dce78c6a | DM4 | sweep, Qwen3-0.6B, synthetic 3,009 | not recorded | done, 0.3975 / 0.300 |
| M14 | Training | 0fa3da26-cde7-4a80-8df4-ba90bb5d6b80 | DM5 | sweep, Qwen3-0.6B, all real plus 500 synthetic; shipped (GGUF 20:14) | 0.69 (dry-run price of the same Dataset and config, 29 Nov) | done, 0.6375 / 0.662 |
| M15 | Training | 0c5dd108-0cce-4bfb-8e15-68bf8c0acf2d | DM6 | sweep, Qwen3-0.6B, all real plus 1,500 synthetic | not recorded | done, 0.615 / 0.591 |
| M16 | Training | fadb1a71-d036-49f0-9f20-e3d3d832c6d7 | DM7 | sweep, Qwen3-0.6B, all real plus 3,009 synthetic | not recorded | done, 0.5925 / 0.560 |
| M17 | Training | 45c175cf-0bf9-40eb-a334-0232e90cd91d | DM5 | confirm run, Qwen3-0.6B, all real plus 500 synthetic with random_seed 124 (mix-sweep/confirm-syn-500) | not recorded | done, 0.6175 / 0.621 |

## Ledger, test set 400 real held-out rows (seed 7)

Target 0.505 accuracy (teacher v2 mean; macro-F1 0.434) · Noise: evaluation ±0.0025 accuracy, training ±0.0325 accuracy and ±0.026 macro-F1 · Base (platform-reported accuracy): Qwen3-0.6B 0.31, Qwen3.5-0.8B 0.13, Qwen3-1.7B and Qwen3.5-2B not recorded · closed = (accuracy - base) / (target - base), using the base of the same student; above 1 means past the teacher

Score = accuracy / macro-F1, recomputed with `.venv/bin/python -m pipeline.evaluation.distil_predictions <predictions.jsonl>` (folders model-training/<run>/output and sweep-predictions/<name>). By group: the test set has one group (real held-out rows), so the column repeats the score; per-label F1 of the shipped model is in docs/verification.md 1.4.2. vs best: accuracy minus the best kept accuracy at that point. Kept refers to the Dataset.

| Iteration | Hypothesis | Change | Trained on | SLM | Score | By group | closed | vs best | Cost $ | Kept |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | teachers stall near 0.43 to 0.52 zero-shot; the crews' codes are in their labels, not in a definition | train on real crew labels, capped per label | D2 59a8d81b (6,338 rows; real labels, no review) | f97fec09 (Qwen3-0.6B) | 0.4475 / 0.428 | real 0.4475 | 0.71 | best | 0.42 | yes |
| 1 | same | same data, second student size | D2 (6,338) | d8856638 (Qwen3.5-0.8B) | 0.5375 / 0.497 | real 0.5375 | 1.09 | +0.090 (new best) | 0.42 | yes |
| 2 | the cap under-weights common codes (other is 27% of the test set) | remove the cap: every real row | D3 0cdf9c2d (19,490 rows) | 667f08e2 (Qwen3-0.6B) | 0.640 / 0.602 | real 0.640 | 1.69 | +0.1025 (new best) | 1.35 | yes |
| 2 | same | same data, second student size | D3 (19,490) | f633c40a (Qwen3.5-0.8B) | 0.6025 / 0.573 | real 0.6025 | 1.26 | -0.0375 | 1.35 | yes (Dataset); 0.6B chosen |
| A1 | measurement: can teacher-written rows replace real ones | synthetic only | G2 2de8ebac (seeds plus 1,500 generated, about 2,140; smoke read by hand) | 1a0e237b (Qwen3.5-0.8B) | 0.385 / 0.348 | real 0.385 | 0.68 | -0.255 | not recorded | rolled back (ablation) |
| A2 | measurement: do generated rows add to a capped real set | capped real plus 1,500 generated | G3 345503a9 (about 7,800) | 290d64c3 (Qwen3.5-0.8B) | 0.5425 / 0.559 | real 0.5425 | 1.10 | -0.0975 (+0.005 vs its baseline d8856638) | not recorded | no (ablation) |
| Z1 | does a bigger student help | Qwen3-1.7B on all real | D3 (19,490) | 371c0789 (Qwen3-1.7B) | 0.575 / 0.536 | real 0.575 | not recorded (no base) | -0.065 | not recorded | no |
| Z2 | same | Qwen3.5-2B on all real | D3 (19,490) | 828ce9b9 (Qwen3.5-2B) | 0.635 / 0.605 | real 0.635 | not recorded (no base) | -0.005 (within noise) | not recorded | no (no gain beyond noise; larger file) |
| S | measurement: value of real rows by count | real 1,500 | DM1 (1,500) | cca441bd (Qwen3-0.6B) | 0.450 / 0.468 | real 0.450 | 0.72 | -0.190 | not recorded | no (measurement) |
| S | same | real 5,000 | DM2 (5,000) | 627e2bf3 (Qwen3-0.6B) | 0.525 / 0.492 | real 0.525 | 1.10 | -0.115 | not recorded | no (measurement) |
| S | training noise | all real, random_seed 124 | D3 (19,490) | ad9a95d4 (Qwen3-0.6B) | 0.6075 / 0.576 | real 0.6075 | 1.53 | -0.0325 (the noise) | not recorded | n/a (noise run) |
| S | measurement: synthetic only | synthetic 1,500 | DM3 (1,500; no review) | 6aad847b (Qwen3-0.6B) | 0.3675 / 0.291 | real 0.3675 | 0.29 | -0.2725 | not recorded | no (measurement) |
| S | same | synthetic all | DM4 (3,009; no review) | 9ce6bbc7 (Qwen3-0.6B) | 0.3975 / 0.300 | real 0.3975 | 0.45 | -0.2425 | not recorded | no (measurement) |
| S | a small top-up helps rare labels | all real plus 500 synthetic | DM5 (19,990) | 0fa3da26 (Qwen3-0.6B) | 0.6375 / 0.662 | real 0.6375 | 1.68 | -0.0025 accuracy (within noise); macro-F1 +0.060 | not recorded | yes (shipped) |
| S | more synthetic helps more | all real plus 1,500 synthetic | DM6 (20,990) | 0c5dd108 (Qwen3-0.6B) | 0.615 / 0.591 | real 0.615 | 1.56 | -0.025 | not recorded | no |
| S | same | all real plus 3,009 synthetic | DM7 (22,499) | fadb1a71 (Qwen3-0.6B) | 0.5925 / 0.560 | real 0.5925 | 1.45 | -0.0475 | not recorded | no |
| S | confirm the 500 top-up with a second seed | all real plus 500 synthetic, random_seed 124 | DM5 (19,990) | 45c175cf (Qwen3-0.6B) | 0.6175 / 0.621 | real 0.6175 | 1.58 | -0.0225 accuracy; macro-F1 beats both all-real runs | not recorded | yes (confirms DM5) |

Laptop (phase 5, not a training): 0fa3da26 as Q8_0 GGUF, greedy, 0.655 / 0.627, 90.0% label agreement with the platform predictions; 667f08e2 as Q8_0 0.6375 / 0.659, F16 0.625 / 0.652, Q8_0 against F16 97.5% (docs/verification.md 1.1.8; local-*.jsonl files store only gold and prediction and are not readable by distil_predictions).

## Decisions

Oldest first. Times are local (UTC+1); decisions.tsv stamps are UTC and given as such.

- 2026-11-28 13:41Z (m3-training/decisions.tsv): classify each entry together with the two earlier entries of its report. Evidence: the crews flag a whole problem period, and activity codes depend on the running operation; TF-IDF with 0 against 2 earlier entries: activity macro-F1 0.473 to 0.527. Adopted; baselines get the same input.
- 2026-11-28 14:43: job description v1 and configs committed (c7e54dd); D0 uploaded; TE1 to TE4 submitted together (GLM-5.3 twice for noise, Claude Sonnet 5.5 and GPT-6.1 Terra for comparison only).
- 2026-11-28 14:59 (13:59:57Z in m3-training/decisions.tsv): prompt v2 frozen at commit 3aca7bf. Round 2 states every boundary (BOP tests, stinger trips and perforating are other), "only the labels below are used", and lists the crew codes inside other. Evidence, recomputed: GLM-5.3 accuracy 0.4275 / 0.425 (v1) to 0.505 / 0.505 (v2), against a 0.0025 run spread; macro-F1 0.398 mean to 0.434 mean. No commit touches the job descriptions after 3aca7bf, and every later run input hashes equal to the repo file (docs/verification.md 1.1.3).
- 2026-11-28 14:59 (13:59:57Z): train on real crew-labelled rows rather than only generated rows. Evidence: the teacher and two frontier models scored 0.395 to 0.47 accuracy zero-shot on v1, while 19,490 real labelled train rows exist. Iteration 1 used a per-label cap (D2, 6,338 rows).
- 2026-11-28 15:02 to 15:07: smoke-1 (G1) on D1, 163 rows added. Read by hand, blind review skipped (Rules). Finding: interruption_other 1 of 163 under a uniform label mutator, because the validator rejected most of them; proposed fix method: adaptive (docs/evaluation.md decision 3). That fix was never applied: G4's config has no method key, and G4 again under-produced interruption_other (108 of 3,009, against a uniform 6.25%).
- 2026-11-28 15:37 (commit 9b23fbc): iteration 2 trains on every real entry in its natural mix (D3, 19,490 rows). Evidence, recomputed: Qwen3-0.6B 0.4475 / 0.428 to 0.640 / 0.602, about six times the 0.0325 training noise; past TF-IDF (0.560) and every large model (best GPT-6.1 Terra v2 0.520). No decisions.tsv row; the commit and the scores are the record.
- 2026-11-28 16:23: v2 comparison runs back (TE7 to TE9): GPT-6.1 Terra 0.520 / 0.496, Kimi K3.1 Pro 0.495 / 0.449, Claude Sonnet 5.5 0.4125 / 0.456 with 111 of 400 answers in prose (scored wrong).
- 2026-11-28 17:19 (commit 8051f8b; m3-mix-sweep/plan.md, base e6898ac): data-mix sweep planned before any result came in. One 3,000-row generation on the all-real Dataset (G4), sub-sampled into mixes with seed 7, plus a second all-real training with random_seed 124 for training noise. Noise rule, fixed in the plan: "a mix is better only if it beats real-only by more than the training noise". G4 went straight to the full run without its own smoke on the new parent. m3-mix-sweep/decisions.tsv holds only its header; this entry is the record.
- 2026-11-28 17:25 (16:25:39Z in m3-training/decisions.tsv): first activity GGUF from 667f08e2 (Q8_0 604 MiB, Q8_0 0.6375 / 0.659, 85.25% agreement with the platform). Laptop step, replaced at 20:14 by 0fa3da26.
- 2026-11-28 17:27: ablations back. Synthetic only (M5): 0.385 / 0.348, below the teacher that wrote the rows (0.505). Capped real plus 1,500 generated (M6): 0.5425 / 0.559 against 0.5375 / 0.497 for capped real alone; accuracy within noise, less than using every real row.
- 2026-11-28 18:31: size sweep results (submitted 17:11 on D3). Qwen3-1.7B 0.575 / 0.536, Qwen3.5-2B 0.635 / 0.605, against Qwen3-0.6B 0.640 / 0.602: no size wins beyond the noise, so the smallest student, which fits the phone, stays.
- 2026-11-28 18:31 to 18:51: sweep results (recomputed). 1,500 real 0.450 / 0.468 beats 3,009 synthetic 0.3975 / 0.300; real 1,500 to 5,000 to 19,490 still rising (0.450, 0.525, 0.640), so real data had not plateaued. Training noise 0.0325 accuracy, 0.026 macro-F1. Decision: real labels stay the base; generated rows only on top.
- 2026-11-28 19:41 (18:41:09Z in m4-answer/decisions.tsv): the answer model for Ask was switched from Gemma 3 4B to Qwen3-4B-Instruct-2507. This is not a distil decision: it is a local model, not trained or evaluated on the platform, and it does not touch this classifier. Noted here only so nobody looks for it in this lineage.
- 2026-11-28 20:14 (19:14:50Z in m3-training/decisions.tsv): ship slm 0fa3da26, Qwen3-0.6B on all real plus 500 synthetic. The user decided: top up only if a second seed confirms. Second seed 45c175cf: both seeds beat both all-real runs on macro-F1 (0.662, 0.621 against 0.602, 0.576); accuracy unchanged (0.628 against 0.624 mean). The gain sits in labels with 1 test row (waiting on weather +0.33, cut +0.25, rig up and down +0.17), so it is reported as a gain on the rarest labels with accuracy unchanged, not as a general lift. Note on the noise rule: the mean macro-F1 gain (0.642 against 0.589, +0.053) is larger than the 0.026 training noise, but the smallest pairwise margin (0.621 against 0.602, +0.019) is not, and the two seeds of this mix differ by 0.041. GGUF built at 20:14 (gguf-syn500.log; Q8_0 604.15 MiB, 639,446,880 bytes); laptop 0.655 / 0.627, 90.0% agreement with the platform.
