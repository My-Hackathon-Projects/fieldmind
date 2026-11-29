# Product overview

FieldMind is offline drilling know-how. Two small classifiers, trained with distil labs on the
crews' own labels in Equinor's Volve daily drilling reports, label each new report entry with its
activity and whether it belongs to a problem. They run on a laptop and in the phone's browser. An
alert combines the problem model with safety terms and shows its reason; "What fixed it last time"
quotes the most similar past incidents; Ask Travis answers questions from past reports with citations;
Hidden problems lists past entries the crew logged as OK that FieldMind flags. Voice works in both
directions, and nothing leaves the laptop and the phone.

## Users

| User | What they need from FieldMind |
| --- | --- |
| Driller or assistant driller | Log an entry by voice or text, see at once whether it looks like trouble, and see how a similar problem went before |
| Toolpusher or rig manager | Check the shift's entries, see what was flagged and why, and review entries logged as OK that may hide a problem |
| Drilling engineer or superintendent | Ask the past reports a question in plain English and get a short answer that cites the entries it used |
| Operator or drilling contractor | Use years of confidential reports without sending them to a cloud service |
| Geothermal driller | The same tools for a field where losses and stuck pipe are routine (not yet trained on geothermal reports; see the [roadmap](ROADMAP.md)) |

## Use cases

1. **Log an entry and get a second look.** The crew speaks or types an entry; FieldMind labels the
   activity, decides whether it is a problem, and says why.
2. **See what fixed it last time.** For an entry flagged as a problem, FieldMind says no close past
   incident was found and offers the three most similar past crew-flagged incidents from the
   training-well reports as the nearest reports, with what each report logged next.
3. **Ask Travis.** "When did we lose circulation before, and what fixed it?" FieldMind answers
   only from the past entries it retrieved, cites each one, and says "The entries do not cover
   this." when they do not.
4. **Find hidden problems.** A list of past entries the crew logged as OK but FieldMind flags, by
   wellbore and day, filterable by why they were flagged.
5. **Keep working without the laptop.** With the models stored on the phone, entries are still
   labelled and kept, and sent to the laptop when it is back.

## Features in the app today

| Feature | Where it runs | What the user sees |
| --- | --- | --- |
| Activity label (16 labels) | Laptop, or the phone with "Run models on this phone" switched on | The activity code for the entry and the time it took |
| Problem alert | Laptop and phone, same rules | A red Problem or green OK badge and the reason: the crew-convention model, a named safety term (for example stuck pipe or overpull), or both, with the model's problem probability |
| Similar past entries | Laptop | The three past report entries most like the new one |
| What fixed it last time | Laptop | For a problem entry: "No close past incident found. Here are the nearest reports for reference.", shown and spoken, and up to three past incidents, collapsed and marked as partial matches, each with "What happened" and "What the report logged next" and numbered citations |
| Ask Travis | Laptop, by voice (tap Travis, speak, tap again) or by typing | Travis greets on the first tap; then the question shown as "You asked", a short answer that cites numbered past entries, a Sources list, and the answer read aloud in Travis's voice |
| Hidden problems | Laptop | Past entries logged as OK by the crew that FieldMind flags, grouped by wellbore and day, filterable by wellbore and by reason (model, safety term or both), with the next entries of the same report |
| Dashboard | Laptop | Problem hours by wellbore and activity |
| Voice in and out | Laptop | Speech to text for entries and questions (with an editable transcript), text to speech for answers |
| Phone mode and outbox | Phone | Both classifiers stored on the phone; entries logged with a wellbore wait in an outbox and are sent oldest first when the laptop is reachable |
| Pairing and privacy | Laptop and phone | The phone pairs with the laptop by scanning a QR (quick response) code; the app talks only to the laptop over the local Wi-Fi, with no internet |

## A night shift, step by step

A driller on the night shift, phone in a pocket, laptop in the doghouse (the driller's cabin on the
rig floor), no internet. Each step is what the app does today.

```mermaid
flowchart TD
    A["Speak or type the entry"] --> B["Classify: activity and problem decision"]
    B -->|"Problem"| C["Badge, reason and named safety terms"]
    C --> D["What fixed it last time: no match claimed, nearest reports for reference"]
    B -->|"OK"| E["Entry stored with its labels"]
    D --> E
    E --> F["Next morning: toolpusher checks Hidden problems; engineer uses Ask Travis"]
```

1. **Before the shift.** The phone is paired with the laptop. In Log the driller has switched on
   "Run models on this phone" once, so both classifiers are stored on the phone, and has chosen
   the wellbore.
2. **02:40, the string will not come up.** The driller taps "Tap to speak" and says: "Pipe stuck at
   2,750 m. Worked pipe with 40 tonnes overpull, no success." The laptop turns the speech into
   text, and the driller fixes any misheard word in the box.
3. **Classify.** The phone labels the activity and the problem. A red Problem badge appears with
   the reason "safety term (stuck pipe, overpull)" and the model's problem probability. The safety
   terms fire on this line whatever the model says: the app's matcher, run on this exact sentence,
   returns "stuck pipe" and "overpull" (an overpull counts at 20 tonnes or more). The model alone
   learned the Volve crews' habit of flagging mostly equipment trouble, which is why the safety
   terms are there.
4. **What fixed it last time.** Below the alert, the panel shows and speaks "No close past
   incident found. Here are the nearest reports for reference." The three most similar past
   incidents with a crew problem type from the training-well reports sit collapsed, each marked as
   a partial match, with its date, wellbore, depth and source report, what happened and what the
   report logged next, every line cited.
5. **What the driller should not assume.** These are past reports, quoted, not advice. The top
   incident was relevant for 8 of 20 sampled training-well entries. A gate meant to pick out close
   matches reached 5 of 6 on training wells but 17 of 40 on the test wells, so FieldMind claims no
   match (judged by a language model, not a drilling engineer; results/incidents-eval.json). The
   crew's procedures and the toolpusher decide what to do.
6. **The entry is kept.** Because a wellbore is chosen, the entry is stored on the laptop with its
   labels. If the laptop were out of reach, the phone would still label it and keep it in the
   outbox ("1 entry waiting for the laptop"); What fixed it last time, Ask Travis and voice wait for the
   laptop.
7. **Next morning.** The toolpusher opens Hidden problems and filters by the wellbore. A drilling
   engineer asks: "When did we lose circulation before, and what fixed it?" The answer cites the
   past entries it used, each shown under the answer.

## How well it works

The lead figures are on the 2,638 test-well entries that informed no choice, from whole wells no
model trained on. MCC is the Matthews correlation coefficient: 0 for a random or constant guess, 1
for perfect.

| 2,638 entries that informed no choice | Activity accuracy | Problem MCC |
| --- | --- | --- |
| Qwen3-0.6B before training | 0.331 | 0.014 |
| Word-weight classifier (TF-IDF, term frequency times inverse document frequency, with logistic regression) | 0.562 | 0.347 |
| **FieldMind on the laptop** | **0.605** | **0.395** |

- **Alerts per event.** On all 3,038 test-well entries, the shipped alert (model probability at
  least 0.25, or a safety term) catches 93 of 131 crew problem events (71%), with 0.488
  false-alarm events per report-day, about one every two days.
- **Against large models.** On the other 400 test-well entries, the only rows the large models were
  scored on (optimistic, because they also guided the prompt, top-up and size choices), FieldMind
  scores 0.655 activity accuracy against 0.520 for GPT-6.1 Terra and 0.505 for its teacher
  GLM-5.3.
- **Hidden problems.** The alert flags 175 test-well entries the crews logged as OK. Of a random
  sample of 50, 28 describe a real downhole or equipment problem, 18 do not and 4 are unclear,
  judged by a language model, not a drilling engineer (results/hidden-problems.json).
- **Speed and size.** On the laptop each classifier labels an entry in a median of 43 milliseconds
  (activity) and 29 milliseconds (problem); each file is 610 mebibytes. Phone timing after the
  latest change has not been measured.

Every figure, with its interval and source: [Dataset and models](DATASET_AND_MODELS.md).

## Scope of the minimum viable product

**In the minimum viable product:**

- Activity and problem labels on the laptop and on the phone, with the same rules on both.
- The problem alert with its reason and named safety terms.
- What fixed it last time, Ask Travis with citations, Hidden problems and the Dashboard.
- Speech to text and text to speech on the laptop.
- Phone mode with an outbox that syncs when the laptop is back.
- Pairing, encrypted web traffic on the local Wi-Fi (HTTPS) with a locally made certificate, and no
  network use at run time.

**Out of the minimum viable product:**

- Any cloud service at run time (an optional cloud voice exists only when switched on with a key).
- Reports other than Volve: no import of an operator's own reports yet.
- Real-time rig sensor data, kick detection from flow or pit volume, or any control of equipment.
- Advice on what to do: FieldMind quotes past reports; it does not recommend actions.
- Speech in languages other than English.
- Ask Travis, voice and past incidents without the laptop.
- Sharing across rigs or a whole company.

## What makes it different

- **Offline by design.** Every model runs on hardware the crew already has; reports never leave the
  laptop and the phone.
- **Small and trained on the crews' own labels.** A 0.6 billion parameter model that labels drilling
  activity more accurately than the large cloud models we compared, and fits on a phone.
- **Cites, does not invent.** Ask Travis answers only from retrieved entries and cites them; the incident
  entries are quoted word for word from the reports, and no past incident is claimed as a match.
- **Honest alerts.** Each alert says why it fired, and the false-alarm rate and the incident-match
  rate are published with the product.
- **Turns old reports into a second pair of eyes.** Hidden problems surfaces entries that past crews
  logged as OK but that read like trouble.

FieldMind does not prevent incidents. It helps the crew and the engineers find what earlier crews
learned, faster.
