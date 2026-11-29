# fieldmind-relevance

Entry: B (upload)   ·   Backend: CLI
Task type: question-answering (label: relevant or not_relevant)   ·   Teacher: chosen by a teacher evaluation on the judged pairs (Decisions)   ·   Student(s): Qwen3-0.6B, Qwen3-1.7B
Metric: binary (exact label) on the platform, reported only; selection and the gate use P(relevant) of the Q8_0 GGUF on the laptop, scored by pipeline.evaluation.relevance   ·   Judge: the teacher (exact label match, not used for any number)
Budget: up to $25 for this experiment (user brief, 29 November 2026), every job priced with --dry-run first   ·   Spent: $12.30 quoted for 12 billed jobs (see Spend); balance $226.41 at the start
Run sizes: smoke 128 rows; validation relabel 2,000 pairs; train relabel and generation sized from the dry-run prices

Phase status: 0 done · 1 done (task from the brief) · 2 done · 3 done (validation pairs) · 4 done (one iteration, two students) · 5 laptop only (Q8_0 GGUF on llama-server; scored once on the test wells, not adopted)
Splits by whole wells: validation = the four validation slots NO 15/9-F-14, F-5, F-7, F-9 (problem_alerts.VALIDATION_SLOTS); train = every other training well; test wells F-10, F-11 and sidetracks only in the one final score, never on the platform
Pairs: python -m pipeline.evaluation.relevance export on a copy of the store, out of the repository: judged 60, seeds 51 (judged pairs on train wells), validation 200 queries and 2,000 pairs, train 18,231 pairs (validation-well incidents left out)

## Rules

- 2026-11-29: the user's skill gates (scope, test set, budget) are answered by the brief; decisions are made on evidence and logged here.
- 2026-11-29: test-well text is in no row, prompt, example or seed; the platform test split is the validation-well pairs.
- 2026-11-29: run folders (inputs, downloads, predictions, job logs) stay in a scratch folder outside the repository; only this log, the ids and the configs are tracked.

## Lineage

| # | Entity | Id | Parent | What it is | Cost $ (dry run) | Status |
|---|---|---|---|---|---|---|
| D0 | Dataset (upload) | fb1257f5-4f73-47c5-a79a-8d73309df256 | none | the 60 judged training-well pairs as test rows (verdicts from results/incidents-eval.json), no train rows | 0 | done |
| TE1 | TeacherEvaluation | 145b27af-abd5-43ac-8dad-168915b97973 | D0 | zai.glm-5.3-flash-low-thinking on the judged pairs | 0.04 | done, binary 0.817 (49 of 60); relevant precision 0.762, recall 0.727 |
| TE2 | TeacherEvaluation | fe2a5109-6d97-494c-8907-49a2f1ecb666 | D0 | zai.glm-5.3-low-thinking on the judged pairs | 0.27 | done, binary 0.850 (51 of 60); relevant precision 1.000, recall 0.591 |
| TE3 | TeacherEvaluation | 237e4fd7-f3cd-42b2-b404-b398aa62ba64 | D0 | openai.gpt-oss-120b-thinking on the judged pairs | 0.05 | done, binary 0.683 (41 of 60; 1 judge score not computed) |
| D1 | Dataset (upload) | a17cec7c-d458-45b9-8ed8-23d3708716b5 | none | 2,000 unlabelled validation-well pairs as traces | 0 | done |
| R1 | relabel-traces-test (smoke) | 4371c52e-e915-437a-8b76-1700db1c855b | D1 | smoke, num_test_relabelled 128, zai.glm-5.3-flash-low-thinking | 0.10 | done, 127 rows (98 not_relevant, 29 relevant), every answer exactly a label |
| R2 | relabel-traces-test | 2d1d6b5b-0157-4e66-ad48-a36438ecd5c7 | D1 | all 2,000 validation pairs into the test split, same settings | 1.44 | done, 1,996 rows (1,430 not_relevant, 566 relevant) |
| D2 | Dataset (upload) | 5c83e920-efeb-4919-8d97-c6bd72da2b1a | none | 51 seed rows (train), the 1,996 R2 rows (test, as downloaded), 18,231 unlabelled train-well pairs (traces); job description with the generation instructions, config with the synthgen section | 0 | done |
| R3 | relabel-traces-train | 5c3b74ae-ca3a-4f41-8850-85e71724faf1 | D2 | 6,000 of the train-well traces into the train split, R2 settings | 4.17 | done, 5,995 rows added (6,046 train rows: 4,353 not_relevant, 1,693 relevant); 12,231 traces left |
| G1 | generate-synthetic-data-train (smoke) | 59d5bea0-8dfe-454d-bfe3-4db9205aa374 | R3 | smoke, target 128, mutators case (7 values, weights 2,1,1,3,3,2,3) and trouble (10 values), validator on; config and job description as distil/relevance/ | 0.21 | done, 203 rows added (147 not_relevant, 56 relevant); validator 104 of 112 and 99 of 108 accepted |
| G2 | generate-synthetic-data-train | 91d9d772-43fa-4871-9838-12c7263a8828 | R3 | the full generation, target 1,000, G1 settings (input identical but for the target) | 1.57 | done, 1,081 rows added (797 not_relevant, 284 relevant; 7,127 train rows, 1,996 test rows) |
| M1 | Training | d0d0c41e-7c97-41fe-b800-8ec8fef9c472 | G2 | Qwen3-0.6B, 3 epochs, batch 16, learning rate 2e-4 (the shipped classifiers' settings) | 1.26 | done 11:14; platform on the 1,996 validation rows (teacher labels, sampled answers): binary 0.849 (base 0.036); relevant precision 0.779, recall 0.652 (distil_predictions --positive relevant) |
| M2 | Training | deefe476-b061-4975-9b79-17fb2decf58e | G2 | Qwen3-1.7B, same settings | 3.14 | done 11:20; platform on the 1,996 validation rows: binary 0.858 (base 0.290); relevant precision 0.803, recall 0.661 |
| DS | Dataset (upload) | 4ba18dac-d919-4b5c-8e47-875387ecf1a0 | none | training smoke: the 128 longest R3 train rows and the 32 longest test rows | 0 | done |
| MS1 | Training (smoke) | 72db8050-adf8-41d6-9f7a-961f096c0932 | DS | Qwen3-0.6B, 1 epoch, batch 16, learning rate 2e-4 | 0.02 | done, no out-of-memory, loss fell, base and tuned metrics returned (smoke scores not read) |
| MS2 | Training (smoke) | 745d6ae1-3d07-49b0-9779-a7337de5547a | DS | Qwen3-1.7B, 1 epoch, batch 16, learning rate 2e-4 | 0.03 | done, no out-of-memory, base and tuned metrics returned |

## Spend

| Job | Quoted $ | Running total $ |
|---|---|---|
| TE1, TE2, TE3 | 0.36 | 0.36 |
| R1 | 0.10 | 0.46 |
| R2 | 1.44 | 1.90 |
| R3 | 4.17 | 6.07 |
| G1 | 0.21 | 6.28 |
| MS1, MS2 | 0.05 | 6.33 |
| G2 | 1.57 | 7.90 |
| M1 | 1.26 | 9.16 |
| M2 | 3.14 | 12.30 |

## Decisions

Oldest first, local time (UTC+1).

- 10:06: choose the teacher by agreement with the 60 judged pairs (platform binary metric on D0). Rule, written before the results: the highest agreement wins; a teacher at most 3 pairs (0.05) below the best wins instead when it is cheaper, because 60 pairs cannot separate smaller gaps and the relabels cost 8 times more with zai.glm-5.3-low-thinking.
- 10:12: teacher zai.glm-5.3-flash-low-thinking, by the 10:06 rule: zai.glm-5.3-low-thinking agrees on 51 of 60 judged pairs and the flash model on 49, 2 pairs apart, and the flash model costs $2.20 against $17.00 per million relabel tokens (gpt-oss-120b-thinking 41 of 60). Scores from pipeline.evaluation.distil_predictions --positive relevant on the downloaded predictions. Caveat: the larger model labels relevant more strictly (of its relevant answers, 1.000 against 0.762 are judged relevant; 22 of the 60 judged pairs are relevant), so the flash teacher's relevant labels are looser than the judge's; the spot check measures this on validation pairs.
- 10:13: validation relabel priced $1.44 for all 2,000 pairs (650,917 tokens); smoke first, as make-rows says.
- 10:14: selection rule and gate rule committed in pipeline/evaluation/relevance.py (docstring of select, commit 5ce0b7b) before any student exists.
- 10:15: smoke R1 passes on format (127 of 128 rows, every answer exactly relevant or not_relevant, 23% relevant). Its rows were counted, not read, so the spot check below stays blind: it samples the same validation pairs.
- 10:20: spot check of the teacher (python -m pipeline.evaluation.relevance spot-sample, then agreement; results/incidents-eval.json relevance.teacher_check): 50 seeded R2 validation pairs judged blind from the pair text, verdicts written before the labels were read. Agreement 47 of 50 (0.94 [0.838, 0.979]), Cohen kappa 0.82; the teacher said relevant 9 times and the judge 12, and all 9 of the teacher's are judged relevant. The 3 disagreements are stuck tools worked with overpull that the judge counts as the same kind of trouble as a stuck string. The teacher is at least as strict as the judge on relevant, so teacher-label precision on validation should not overstate judged precision.
- 10:21: R3 relabels 6,000 of the 18,231 train-well pairs ($4.17, 1,891,795 tokens) with the settings R1 and R2 passed, so no second relabel smoke. The size leaves room in the $25 for one generation and two trainings.
- 10:29: generation priced $0.21 for the 128-row smoke and $1.57 for the planned 1,000 rows (603,690 tokens). Training smokes run at the same time, because the pairs are about four times longer than the problem rows the batch of 16 was proven on, and a smoke on the 128 longest rows costs $0.05 for both students.
- 10:34: G1 read by hand (12 rows) and checked by script: all 203 added rows follow the pair format and answer exactly a label; 28% relevant, as in R3. Labels read right against the task description, including a waiting-on-weather pair and a same-liner mud pump pair. Weak points kept: negatives are often easy (a kick against a crane fault) where retrieval would bring a word-sharing incident, two rows end with a 'flagged' remark no crew writes, and rows are cleaner and shorter than crew text (median 653 characters). None changes a label, so the smoke passes and G2 runs with the same settings.
- 10:41: G2 checked by script: all 1,081 added rows in the pair format with an exact label, 26% relevant; 2 rows carry the 'flagged' remark. Both full trainings submitted on G2 without waiting for MS1 and MS2, which were still waiting for a GPU: a training that runs out of memory fails and is refunded, and waiting would cost the time of a second provisioning. Training noise is not measured (one run per student); the selection rule needs no noise figure because it compares gates, not scores.
- 11:15: M1 merged, converted and quantised as make gguf does (make gguf TASK=relevance-q06, with the build venv as PY): models/fm-relevance-q06-q8_0.gguf, 639,446,880 bytes; validation pairs scored on the laptop (python -m pipeline.evaluation.relevance predict, port 8900, one request at a time). Of the 200 validation queries, 191 have a teacher label on every candidate: the relabel dropped 4 pairs and rewrote the pair text of 5 more, so they no longer join (2 of the 6,046 R3 train rows are rewritten the same way; kept, as they hold no validation or test text).
- 11:21: M2 built the same way (make gguf TASK=relevance-q17): models/fm-relevance-q17-q8_0.gguf, 1,834,426,208 bytes, sha256 736a8aab...; validation pairs scored on port 8901.
- 11:40: selection by the rule committed at 5ce0b7b (python -m pipeline.evaluation.relevance select; results/incidents-eval.json relevance.selection), 191 validation queries, teacher labels. The index's own top incident is relevant for 66 of 191 (0.346 [0.282, 0.415]). Qwen3-0.6B reaches precision 0.70 first at 0.14: 155 shown (0.812), 109 relevant (0.703 [0.627, 0.770]). Qwen3-1.7B first at 0.15: 157 shown (0.822), 110 relevant (0.701 [0.625, 0.767]). The gate showing more wins, so Qwen3-1.7B at 0.15 is the gate scored on the test wells. The two gates are 2 queries apart, well inside any noise; the rule decides it, not the evidence. Both gates sit right at the 0.70 bar on validation, so the test-well precision is expected near 0.70 and may fall either side.
- 11:45: test wells scored once (test-predict, test-sample, test-score; results/incidents-eval.json relevance.test_wells): Qwen3-1.7B at 0.15 on all 3,890 candidates of the 389 crew-flagged test-well entries, incidents from training wells only. Shown 314 of 389 (0.807 [0.765, 0.843]). The seeded 40 shown top incidents were judged blind (entry and incident text, no probability), verdicts written before the count: 27 relevant, 0.675 [0.520, 0.799]. Earlier on the same protocol: the similarity gate 17 of 40 (0.425 [0.285, 0.578]) at 61 shown; the 20-case training-well check 8 of 20. Below the 0.70 adoption bar, so the reranker is not adopted: server/incident_summary.py keeps NO_CLOSE_MATCH and the app is unchanged; the result is a finding in docs/DATASET_AND_MODELS.md section 4. Of the 13 judged not relevant, 9 are entries that name no trouble, where the model ranks a past problem on unrelated work.
- 11:50: balance $221.98 against $226.41 at the start ($4.43 charged so far against $12.30 quoted; the platform has billed later than submission before, so the quoted total is the figure to hold against the $25).
