# Product overview

FieldMind is offline drilling know-how. Two small classifiers, trained with distil labs on the
crews' own labels in Equinor's Volve daily drilling reports, label each new report entry with its
activity and whether it belongs to a problem, on a laptop and in the phone's browser. Travis is the
voice assistant in Ask Travis: he answers questions from past reports with citations, speaking with
the local Phonon voice "Trevor". By default nothing leaves the laptop and the phone; the optional
Gradium cloud voice is off unless configured.

## Users

Drillers log entries and meet trouble first; toolpushers review the shift and hidden problems;
engineers ask the past reports questions; operators use confidential reports without a cloud. Geothermal
drillers face the same losses and stuck pipe, but FieldMind is not yet trained on their reports
([roadmap](ROADMAP.md)). More in the [Problem statement](PROBLEM_STATEMENT.md#who-has-this-problem).

## Features in the app today

| Feature | Where it runs | What the user sees |
| --- | --- | --- |
| Activity label (16 labels) | Laptop, or the phone with "Run models on this phone" on | The activity code and the time it took |
| Problem alert | Laptop and phone, same rules | A red Problem or green OK badge with its reason (the crew-convention model, a named safety term, or both) and the model's problem probability |
| Similar past entries | Laptop | The three past entries most like the new one |
| What fixed it last time | Laptop | For a problem entry, the nearest past crew-flagged incidents with what each report logged next, cited; it claims no match, showing and speaking "No close past incident found. Here are the nearest reports for reference." above up to three partial matches, or "No similar past incident with a crew problem type was found." when there are none |
| Ask Travis | Laptop, by voice (tap Travis, speak, tap again) or typing | "You asked", a short answer citing numbered past entries, a Sources list, the answer read aloud; "The entries do not cover this." when they do not |
| Hidden problems | Laptop | Past entries the crew logged as OK that FieldMind flags, by wellbore and day, filterable by wellbore and reason, with the next entries of the report |
| Dashboard | Laptop | Problem hours by wellbore and activity |
| Shift brief | Laptop, on the Dashboard | For a chosen wellbore, its last 12 report hours: the flagged entries, the hidden problems and the hours by activity, every sentence quoted from or citing a report entry, read aloud by Travis |
| Voice in and out | Laptop | Speech to text with an editable transcript; text to speech for answers |
| Phone mode and outbox | Phone | Both classifiers on the phone; entries logged with a wellbore wait in an outbox and are sent oldest first when the laptop is back |
| Pairing | Laptop and phone | The phone scans a QR (quick response) code and then talks only to the laptop over the local Wi-Fi |

## Screens

The same design on the laptop and the phone, before and after the redesign of 29 November 2026.

| View | Before | After |
| --- | --- | --- |
| Log | [laptop](images/before-log-laptop.png), [phone](images/before-log-phone.png) | [laptop](images/after-log-laptop.png), [sidebar folded to icons](images/after-sidebar-rail-laptop.png), [phone menu](images/after-drawer-open-phone.png) |
| Ask Travis | [laptop](images/before-ask-laptop.png), [phone](images/before-ask-phone.png) | [laptop](images/after-ask-laptop.png), [phone](images/after-ask-phone.png); the sphere idle ([laptop](images/after-ask-orb-idle-laptop.png), [phone](images/after-ask-orb-idle-phone.png)), listening ([laptop](images/after-ask-orb-listening-laptop.png), [phone](images/after-ask-orb-listening-phone.png)) and speaking ([laptop](images/after-ask-orb-speaking-laptop.png), [phone](images/after-ask-orb-speaking-phone.png)) |
| Dashboard | [laptop](images/before-dashboard-laptop.png), [phone](images/before-dashboard-phone.png) | [laptop](images/after-dashboard-laptop.png), [phone](images/after-dashboard-phone.png) |
| Hidden problems | [laptop](images/before-hidden-laptop.png), [phone](images/before-hidden-phone.png) | [laptop](images/after-hidden-laptop.png), [phone](images/after-hidden-phone.png) |

## A night shift, step by step

A driller on the night shift, phone in a pocket, laptop in the doghouse (the driller's cabin on the
rig floor), no internet. Each step is what the app does today.

1. **Before the shift.** The phone is paired, "Run models on this phone" is on, and the wellbore is
   chosen.
2. **02:40, the string will not come up.** The driller taps "Tap to speak": "Pipe stuck at 2,750 m.
   Worked pipe with 40 tonnes overpull, no success." The laptop transcribes it; the driller fixes
   any misheard word.
3. **Classify.** A red Problem badge appears with the reason "safety term (stuck pipe, overpull)"
   and the model's probability. The safety terms fire whatever the model says, because the model
   learned the Volve crews' habit of flagging mostly equipment trouble.
4. **What fixed it last time.** The panel claims no match and lists the
   nearest past incidents, each with date, wellbore, depth, report, what happened and what was logged next,
   every line cited. These are quoted past reports, not advice; the crew's procedures decide.
5. **The entry is kept** on the laptop with its labels. Were the laptop out of reach, the phone would
   label it and hold it in the outbox; What fixed it last time, Ask Travis and voice wait for the
   laptop.
6. **Next morning.** The toolpusher opens Hidden problems for the wellbore; an engineer asks Travis
   "When did we lose circulation before, and what fixed it?" and gets an answer citing past entries.

## How well it works

On wells no model trained on, training lifts activity accuracy from 0.331 to 0.605, and the alert
catches 93 of 131 crew problem events at about one false-alarm event every two report-days. A gate
meant to claim close incident matches did not hold on those wells, so the panel claims no match.
Every figure, with its interval and set: [Dataset and models](DATASET_AND_MODELS.md).

## Scope of the minimum viable product

**In:** everything in the features table, with no network use at run time and encrypted web traffic
(HTTPS) on the local Wi-Fi with a locally made certificate. **Out:** any cloud service at run time
(the optional cloud voice aside); reports other than Volve; rig sensor data, kick detection from flow
or pit volume, or control of equipment; advice on what to do; speech in languages other than
English; Ask Travis, voice and past incidents without the laptop; sharing across rigs.

## What makes it different

- **Offline by design** on hardware the crew already has.
- **Small and trained on the crews' own labels:** a 0.6 billion parameter model that labels activity
  more accurately than the large cloud models we compared, and fits on a phone.
- **Cites, does not invent:** Travis answers only from retrieved entries; incidents are quoted word
  for word and never claimed as a match.
- **Honest alerts:** each says why it fired, and the false-alarm rate is published.

FieldMind does not prevent incidents. It helps crews find what earlier crews learned, faster.
