# Roadmap

What FieldMind cannot yet do, and what comes next; figures are in
[Dataset and models](DATASET_AND_MODELS.md). No change below has been applied. Costs are estimates
from recorded prices: the shipped activity training at 0.69 US dollars (a dry-run price) and 1.35
US dollars for the iteration-2 Qwen3-0.6B trainings of both tasks (distil/provenance.json and the
[run logs](../distil/runs/problem/log.md)); a 400-row
evaluation of a large model cost about 1.64 US dollars (teacher) to 3.25 (cloud model average).

## Known limitations

| Limitation | Evidence | What it means for a user |
| --- | --- | --- |
| One field | All data is Equinor's Volve reports | Accuracy on other operators' or geothermal reports is unknown until tested |
| The problem model learned the crews' convention | The crews logged most overpull and kick entries as OK | Kicks, stuck pipe, losses and overpull are caught by the safety terms; an unusual wording may be missed |
| False alarms | 0.488 false-alarm events per report-day, against 0.193 for the model alone at 0.5 | An alert about every other day that the crew of the time did not flag |
| Missed problems | 38 of 131 crew events not caught; 211 crew problems sit below a probability of 0.05 | No alert does not mean no problem |
| The probability is not a percentage | Entries above 0.75 are crew problems 91 of 128 times on the test wells | Read it as a ranking |
| The threshold is in-sample | 0.25 was chosen on training wells the model had seen | The false-alarm rate on new wells may differ (item 1) |
| No incident match | A match gate reached 5 of 6 on training wells but 17 of 40 on the test wells | Past incidents are shown only as the nearest reports |
| Language-model judgements | Hidden-problem and incident checks, not a drilling engineer | Indicative figures |
| Noisy reference labels | A one-reader review on 28 November 2026 found the crew's activity code plainly wrong on 2 of 50 test entries (not recomputed by make evaluate) | Scores against crew labels can be a few points off either way |
| The 400 scored rows guided choices | They chose the prompt round, the top-up and the size | Their figures are optimistic; the 2,638-entry figures are clean |
| Fragile 400-row macro-F1 | Three activity labels have one scored row each | The stable figure covers all 3,038 test-well entries (item 5) |
| Phone speed read by hand only | On the iPhone 17 both 4-bit copies load in about 31 seconds and label an entry in 2 to 3 seconds, read from the screen | A scripted on-device timing is not yet in results |
| Labels can be steered by the text | An instruction in an entry changed the label in 2 of 10 crafted entries per classifier on 28 November 2026 | The answer stays in the label set, but a hostile entry can change it |
| English speech only | The speech to text model is English-only | Other crews must type |

## Short-term improvements (days, little or no cost)

| # | Change | Evidence and impact | Cost |
| --- | --- | --- | --- |
| 1 | **Choose the alert threshold on wells the model never trained on.** | The shipped 0.25 was chosen in-sample on four training wells by a tie-break (event recall ties at 181 of 181 from 0.25 down); an out-of-sample re-selection on models trained without those wells may move it and the false-alarm rate | No training; a team decision |
| 2 | **Decide whether to keep the 500 teacher-written activity rows.** | Two-run mean accuracy 0.628 with them against 0.624 without; the macro-F1 (F1 averaged over the 16 labels) gain rests on three labels with one scored row each; teacher mistakes repeated 38.3% against 35.5% (exact McNemar test, which compares two models on the same rows: p = 0.56). The all-real model file exists | Decision only |
| 3 | **Time both classifiers on the phone.** | Phone speed becomes a reported figure | About 15 minutes |
| 4 | **Consider 4-bit files for the phone.** | Activity accuracy 0.6575 at 4 bits against 0.6525 at 8; the problem labels agree with full precision on 99.0% of rows; files shrink from 610 to 378 mebibytes, but about 1 activity label in 7 changes | Free; a decision, as the phone's cache would change |
| 5 | **Report activity macro-F1 on all 3,038 test-well entries.** | The 400-row figure swings by up to 6 points a row; the stable figure, 0.581, is computed | Free |
| 6 | **Re-run the event probabilities one request at a time.** | Two parallel runs differ by up to 0.0051 in probability and on 1 of 3,038 labels; no reported count changed | Free |
| 7 | **Drop malformed teacher-written rows before training.** | 3 of the 19,990 shipped activity rows are malformed and passed the validator; negligible effect | In item 8; alone about 0.69 US dollars |

## Medium-term improvements (one retraining round)

| # | Change | Evidence and impact | Cost |
| --- | --- | --- | --- |
| 8 | **Remove near-repeats of test-well entries from training and retrain both models.** | 33 test-well entries have a near copy in training and 419 training rows carry test-well text as an earlier entry, all generic lines; at most 1.25 points of accuracy on the 400 rows | Estimate: about 1.35 US dollars for both models, the recorded price of the iteration-2 trainings |
| 9 | **Re-select the prompt round, the activity top-up and the size on held-out training-well slots, then score once on the test wells.** | Done on 29 November 2026 for the aimed problem top-up. Every score would then come from rows that informed no choice | Estimate: at least about 20.55 US dollars, plus about 1.64 US dollars a task for the teacher |
| 10 | **Score the teacher and the large models on every test-well entry.** | Event scores exist only for FieldMind and the baselines | Estimate: about 12 US dollars for GLM-5.3 and 25 per cloud model per task |
| 11 | **Keep the platform's evaluation of the untrained base model.** | Its "before training" figures (0.31 activity, 0.24 problem accuracy) have no stored predictions; our laptop run gives 0.325 and 0.165 | One evaluation per task |
| 12 | **Train the problem model on an engineer-labelled target for kicks, stuck pipe, losses and overpull.** | Scored against crew labels, aimed rows gain nothing (validation MCC, the Matthews correlation coefficient, moved by -0.019 and +0.006 against 0.012 run-to-run noise); the safety terms flag these meanwhile | An engineer-labelled check set, plus about 2.73 US dollars per 1,200 aimed rows and 0.49 to 0.51 US dollars a training (run log quotes) |

## Future features (proposals, not built)

Importing an operator's own reports and retraining on its crews' labels; an engineer-reviewed check
set to score the problem model (item 12) and replace the language-model judge; incident matches good
enough to claim, tested with the same blind check first; a cited shift handover summary; geothermal
and other fields; more voice languages; Ask Travis and past incidents on the phone. None of these
will make FieldMind a safety system.
