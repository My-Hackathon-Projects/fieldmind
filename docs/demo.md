# Demo runbook

A 2-minute demo on the iPhone 17 and the laptop. Every entry and question below has been run on the
shipped models, and the expected screen is what that run showed. The phone-mode steps (both
classifiers on the phone, an entry queued while the laptop is away and sent when it returns) were
checked in Safari's engine (WebKit) at phone size on the laptop, not yet on the iPhone 17: rehearse
them on the device. Ask answers can change with any prompt or retrieval change, so re-run each
question on the final build before going live.

## Student against teacher

The table to show on stage. Same 400 held-out test-well entries, scored against the crews' labels
(`results/metrics.json`, written by `make evaluate`; details in [model.md](model.md)). F1 is the
balance of precision and recall for the problem class; macro-F1 is the F1 of each activity label
averaged over the 16 labels.

| | Teacher GLM-5.3 | FieldMind |
| --- | --- | --- |
| Activity accuracy | 0.505 | **0.655** |
| Activity macro-F1 | 0.434 | **0.627** |
| Problem MCC (Matthews correlation) | 0.271 | **0.351** |
| Problem precision | 0.310 | **0.593** |
| Problem F1 | 0.388 | 0.386 |
| Parameters | 753 billion | 0.6 billion |
| Where it runs | Cloud API only | Offline on the laptop and the phone, 610 MiB per classifier |

On the 2,638 test-well entries that informed no choice (the 400 rows also guided the prompt round,
top-up and size), the lift over the base model is +0.275 activity accuracy (0.331 to 0.605) and
+0.381 problem MCC (0.014 to 0.395); the teacher was not scored there.

The teacher's scores are the mean of its two zero-shot runs; FieldMind's are the shipped files on
the laptop, with weights stored at 8 bits (Q8_0). The same Qwen3-0.6B before training scores 0.325
activity accuracy and problem MCC -0.028, so training doubles activity accuracy. On problems the
student ties the teacher on F1 with almost twice its precision. The teacher's size is from
NVIDIA's model page for GLM-5.3 (753 billion parameters in total, about 40 billion active per
token).

## Before the demo

1. **Start the server on the final build.** `make serve` at least 10 minutes early, with `FM_TOKEN`
   and `FM_HOST_IP` in `.env` (see the README). Without a fixed token every restart unpairs the
   phone; without `FM_HOST_IP` the server listens on 127.0.0.1 only.
2. **Network.** Laptop and phone on the team's travel router, nothing in its WAN (internet) port. The laptop
   keeps the address that is in its certificate. `ping -c 2 1.1.1.1` must fail.
3. **Pair.** Scan the QR code in the terminal with the phone camera; Safari opens with no
   certificate warning. For the home-screen app: Share, Add to Home Screen, open it and paste the
   pairing address (it has its own storage). Expect a green **Models ready** badge.
4. **Warm up.** When `/api/health` shows all three servers up, send one entry, one question and one
   spoken clip, so speech to text, text to speech and the answer model are loaded. In the
   verification run of 28 November 2026 the first question took 6.8 s and later ones 2.2 to 3.5 s.
5. **Models on the phone.** On the Log tab, switch on **On this phone** and wait for "Ready on this
   phone (loaded in N s)". Both 610 MiB classifiers are then stored on the phone. Leave it on.
6. **Wellbore.** Choose a wellbore on the Log tab (for example NO 15/9-19 A). Entries logged with a
   wellbore are stored and synced; after the rehearsal, `make db` rebuilds the store without them.
7. **Offline proof shots, filmed before going live.** (a) The laptop terminal: `ping -c 3 1.1.1.1`
   and `curl -sI https://huggingface.co` failing, `make serve` running. (b) The phone's Control
   Centre: airplane mode on, Wi-Fi on and joined to the router. (c) The laptop-away steps below,
   with the phone's status bar in frame.
8. Close heavy apps on the laptop (the whole stack peaked at about 6.5 GB in the verification run).
   Restart the phone and close Safari tabs.

## The 2 minutes

| # | Do | Say | Expected screen | If it fails |
| --- | --- | --- | --- | --- |
| 1 | Show the terminal: `ping -c 3 1.1.1.1`, and the phone's Control Centre | "No internet. The phone is in airplane mode and talks only to this laptop." | 100% packet loss; airplane icon with Wi-Fi on | Show filmed shots (a) and (b) |
| 2 | Log tab: tap to speak "Pulled out of hole, overpull 25 tonnes at 2,840 metres, worked pipe free, circulated bottoms up." and tap Classify | "A crew member logs an overpull by voice. Both models run on the phone." | Transcript close to the sentence; red **Problem**; reason "safety term (overpull, worked pipe free); model P(problem) 0.00"; activity `drilling_drill`; "on this phone, N ms"; similar past entries | Edit the transcript, or type it |
| 3 | Type "Top drive failure. Troubleshot and repaired top drive." | "Equipment trouble is what the crews flagged, and the trained model learned it." | **Problem**; reason "crew-convention model; model P(problem) 1.00"; activity `interruption_other` | Skip to step 4 |
| 4 | Ask tab: tap to speak "When did the drawworks shut down on a cooling water alarm?" | "An engineer asks the old reports by voice and hears the answer." | One sentence: 16 March 2014 on NO 15/9-F-1 C, drawworks shut down on a cooling water alarm, cited [1]; Sources list; the answer is spoken (the wellbore name is read run together) | Type "When did we lose circulation before, and what fixed it?": three cited events, 15 December 1992 on NO 15/9-19 S, 25 December 1992 on NO 15/9-19 ST2, 24 November 1997 on NO 15/9-19 B |
| 5 | Type "What is the weather forecast for the Volve field next week?" | "When the reports do not cover a question, it says so." | "The entries do not cover this." | Point at step 4's sources |
| 6 | Stop the laptop: Ctrl+C on `make serve` | "Now the laptop is gone." | Header badge **Laptop unreachable**; the Ask tab says "Ask and voice come back when the laptop is reachable." | Turn the phone's Wi-Fi off in Control Centre instead |
| 7 | Log tab: type "Drilled 8 1/2 in hole from 2,850 m to 2,910 m." and tap Classify | "The phone still labels every entry and keeps it." | Green **OK**; reason "model P(problem) 0.00"; activity `drilling_drill`; "on this phone, N ms"; "1 entry waiting for the laptop." | Play filmed clip (c) |
| 8 | Start `make serve` again (or turn Wi-Fi back on) | "When the laptop is back, the phone sends what it logged." | The waiting line disappears once the laptop is up (within about 3 s in the check run) | Show filmed clip (c) |
| 9 | Close on the table above | "A 0.6 billion parameter model trained on the crews' own labels: 0.655 activity accuracy against 0.505 for its teacher and 0.520 for GPT-6.1 Terra. The alert catches 93 of 131 crew-flagged problem events, with about one alert every two report-days that the crews did not flag." | | |

The step 2 and step 7 results are from the phone-mode check; steps 3 to 5 and the voice transcript
are from runs of the same shipped models on the laptop. The phone runs the same files with the same
prompts, threshold and safety terms (`tests/server/test_web.py` checks that it asks and decides
like the laptop), but step 3's label on the phone has not been checked on the device.

## Fallbacks

| Failure | Fallback |
| --- | --- |
| The phone cannot reach the laptop | Check the router address and the laptop's firewall; run the demo in the laptop's browser at `https://localhost:8443` |
| "Not paired" after a restart | The token changed: paste the pairing address again, and set `FM_TOKEN` in `.env` |
| "Ready on this phone for problems only" | The activity model did not load: turn **On this phone** off and on once while the laptop is reachable |
| A model server dies | `/api/health` names it; Ctrl+C and `make serve` again |
| Speech to text mishears | The transcript is editable; type the line |
| An answer is wrong on stage | Say so and show the cited entry under the answer |
| The phone drops the page | Play filmed clip (c) |
| Everything fails | Play the recorded video |
