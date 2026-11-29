# Roadmap

This page lists what FieldMind does today, what it cannot yet do, and what comes next. Every change
that needs a new training, paid evaluation credits or a decision by the team is listed with its
evidence, impact and cost; none has been applied. Costs are the team's estimates from the spend
recorded on the distil labs platform ([Dataset and models](DATASET_AND_MODELS.md), Cost): one
Qwen3-0.6B training on every real row cost 1.35 US dollars for both tasks together (about 0.68 US
dollars a task), and one 400-row evaluation of a large model about 1.64 US dollars (the teacher
GLM-5.3) to 3.25 US dollars (the average of the cloud models compared).

## Current minimum viable product

The minimum viable product runs today on one laptop and one phone with no internet:

- Two Qwen3-0.6B classifiers trained with distil labs (activity, 16 labels; problem or OK), on the
  laptop and in the phone's browser.
- A problem alert: the model's problem probability at 0.25 or more, or a named safety term (kick,
  stuck pipe, losses, overpull of 20 tonnes or more and similar), with its reason shown.
- What fixed it last time, Ask Travis with citations, Hidden problems, the Dashboard, voice in and out.
- Phone mode with an outbox that sends entries when the laptop is back.

On the 2,638 test-well entries that informed no choice, activity accuracy is 0.605 (0.331 before
training) and the problem Matthews correlation coefficient (MCC: 0 for a random or constant guess, 1
for perfect) is 0.395 (0.014 before training). The alert catches 93 of 131 crew problem events on
all 3,038 test-well entries, at 0.488 false-alarm events per report-day.

## Known limitations

| Limitation | Evidence | What it means for a user |
| --- | --- | --- |
| One field, one operator's conventions | All data is Equinor's Volve reports | Accuracy on another operator's or a geothermal field's reports is unknown until tested |
| The problem model learned the crews' convention | Crews flag mostly equipment trouble; in the training wells they logged as OK 71% of entries with an overpull of 20 tonnes or more and 81% of those with a kick or another well control term | Kicks, stuck pipe, losses and overpull are caught by the safety terms, not by the model; an unusual wording of one may be missed |
| False alarms | 0.488 false-alarm events per report-day, about one every two days, against 0.193 for the model alone at a probability of 0.5 | The crew sees an alert roughly every other day that the crew of the time did not flag; 28 of 50 sampled ones read like real trouble |
| Missed problems | 38 of 131 crew events not caught; 211 crew problems on the test wells sit below a model probability of 0.05 | No alert does not mean no problem |
| Confidence is not a percentage | On the test wells, entries above a probability of 0.75 are crew problems 71% of the time | Read the probability as a ranking, not a guarantee |
| Incident matches are often off | The top past incident was relevant in 8 of 20 sampled entries; a gate for close matches reached 5 of 6 on training wells but 17 of 40 on the test wells | FieldMind claims no match and shows the nearest reports for reference only |
| Judgements by a language model | The hidden-problem and incident checks were judged by a language model, not a drilling engineer | Those two figures are indicative |
| Noisy reference labels | A one-reader review in the verification run of 28 November 2026 found the crew's activity code plainly wrong on about 4% of 50 random test entries (not recomputed by the make evaluate command) | Scores against crew labels can be a few points off real accuracy either way |
| The 400 scored rows guided choices | distil labs scored every teacher prompt round, the synthetic top-up and the student sizes on them | Figures on those rows are optimistic; the 2,638-entry figures are the clean ones |
| Phone speed not measured | The last phone timing (489 milliseconds for the problem check) predates the change to one request per label | Phone speed is not yet a reported figure |
| Labels can be steered by the text | An instruction written into an entry changed the label in 2 of 10 crafted entries for each classifier in the verification run of 28 November 2026 | The answer always stays inside the label set, but a hostile entry can change it |
| Laptop needed for some features | Ask Travis, voice and past incidents run on the laptop only | With the laptop out of reach the phone labels and keeps entries, nothing more |
| English speech only | Speech to text uses an English-only model | Crews who do not log in English must type |

## Short-term improvements (days, little or no cost)

The numbers are the item numbers the team tracks; they run across both tables.

| # | Change | Evidence and impact | Cost |
| --- | --- | --- | --- |
| 4 | **Choose the alert threshold on wells the model never trained on.** | The 0.25 threshold was chosen on four training wells, where the model has seen the entries, and a tie-break picked it: event recall ties at 181 of 181 from 0.25 down. The two control models of iteration 3, trained without those wells, now exist: on them the same rule picks 0.15, and at 0.25 the model alone raises 0.30 and 0.37 false alarms per report-day, close to its 0.30 on the test wells. Moving to 0.15 would catch more events and raise more false alarms | No new training; a team decision |
| 3 | **Decide whether to keep the 500 teacher-written rows in the activity model.** | Mean accuracy over two runs is 0.624 without them and 0.628 with them; the gain in macro-F1 (the F1 score, the balance of precision and recall, averaged over the 16 labels) rests on three labels with one scored row each. The student repeats the teacher's consistent mistakes no more often than the same student trained without them (38% against 35%, exact McNemar test p = 0.56). Dropping them means shipping the all-real model, whose file already exists | Decision only |
| 7 | **Time both classifiers on the phone.** | Phone speed can then be reported | About 15 minutes of a person with the phone |
| 8 | **Consider 4-bit model files for the phone.** | On the 400 rows the activity model scores 0.6575 at 4 bits against 0.6525 at the shipped 8 bits; the problem model agrees with the full-precision file on 99% of rows. Files shrink from 610 to 378 mebibytes, 38% less download and memory; about 1 activity label in 7 changes against the full-precision file | Free to make; a decision, because the shipped files and the phone's cache would change |
| 9 | **Report activity macro-F1 on all 3,038 test-well entries next to the 400-row figure.** | Three labels have one scored row each, so 400-row macro-F1 swings by up to 6 points a row; the stable figure (0.581) is already computed | Free; a documentation decision |
| 10 | **Re-run the event probabilities one request at a time.** | Two parallel runs of the same file differ in problem probability by up to 0.0051 on the test wells and give a different label on 1 of 3,038 entries; no reported count changed | Free |
| 2 | **Drop malformed teacher-written rows before training.** | 1 of the 19,990 rows of the shipped activity mix has an entry text as its answer, and 2 garble the mark before the entry; the validator let them through. Negligible effect on scores | Included in item 1; alone about 0.68 US dollars |

## Medium-term improvements (one retraining round)

| # | Change | Evidence and impact | Cost |
| --- | --- | --- | --- |
| 1 | **Remove training rows that nearly repeat a test-well entry, then retrain both models.** | Exact repeats are already removed. Still, 33 of 3,038 test-well entries have a training entry at 0.9 word-and-pair similarity or more, and 419 training rows carry a test-well entry's text as an earlier entry; all are generic rig-floor lines such as a choke drill. Five of the 400 scored rows are affected, so accuracy can move by at most 1.25 points; the held-out claim becomes fully clean | About 1.35 US dollars for both models |
| 11 | **Re-select the teacher prompt, the synthetic top-up and the model size on held-out training-well slots, then score once on the test wells.** | Done on 29 November 2026 for an aimed problem top-up (selected this way, it did not beat real rows); the prompt round, the activity top-up and the model size remain. Every reported score would then come from rows that informed no choice | At least about 20.55 US dollars, plus about 1.64 US dollars a task to keep the teacher comparison |
| 5 | **Score the teacher and the large models on every test-well entry.** | Events caught and false alarms per report-day exist only for FieldMind and the baselines, because the large models were run on the 400 rows only | About 12 US dollars for GLM-5.3 and about 25 US dollars per cloud model per task |
| 6 | **Keep the platform's evaluation of the untrained base model.** | The platform's "before training" numbers (0.31 activity, 0.24 problem accuracy) have no stored predictions; our laptop run of the base model gives 0.325 and 0.165. The lift would then be measured on the platform as well | One base-model evaluation per task on the next training |
| 12 | **Give the problem model a new training target for kicks, stuck pipe, losses and overpull.** | The crews label most such entries OK, so a model scored against their labels gains nothing from extra rows that call them problems: 500 or 1,000 aimed rows moved validation MCC by -0.019 and +0.006 against a 0.012 gap between two runs of one recipe. Decided on 29 November 2026: the safety terms keep flagging these. The next step is a new target, labelled by drilling engineers as a well-control or stuck-pipe event whatever the crew logged, with the model scored against that engineer-reviewed set | A labelled check set; a larger aimed generation costs about 2.73 US dollars per 1,200 rows and about 0.51 US dollars a training, plus a labelled check set |

## Future features (proposals, not built)

- **Import an operator's own reports.** Load a company's daily drilling reports from its archive,
  retrain both classifiers on its crews' labels with distil labs, and keep the whole pipeline on the
  company's own hardware.
- **An engineer-reviewed check set.** Have drilling engineers review the Hidden problems list and a
  set of kick, stuck pipe and loss entries; use the result to score the problem model (item 12) and
  to replace the language-model judge in the hidden-problem and incident checks.
- **Better incident matching.** Find matches good enough to claim (17 of 40 relevant on the test
  wells under the best training-well gate), for example by matching on depth, hole section and the
  type of trouble, measured with the same seeded, blind check before any match is shown as one.
- **Shift handover summary.** A cited summary of the shift's flagged entries for the next crew,
  quoted from the entries as the incident summary is today.
- **Geothermal and other fields.** Train and test on geothermal drilling reports, where lost
  circulation is the most expensive routine problem.
- **More languages for voice**, for crews who do not log in English.
- **Ask Travis and past incidents on the phone**, so the phone alone can answer when the laptop is away.

None of these will make FieldMind a safety system. It stays a tool that helps people find what
earlier crews learned.
