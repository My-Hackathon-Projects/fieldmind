# Demo script

A laptop part of about 2 minutes, then the iPhone 17. Every entry and question below was run on
the shipped models, and the expected screen is what that run showed (see
[verification.md](verification.md)). The phone-mode results were checked in a phone-size browser on
the laptop, not yet on the iPhone 17, so check them on the device at the rehearsal. Ask answers can
change with any prompt change: re-run each question on the final build before going live.

## Before the demo

1. **Restart the server on current `main`.** A server started before the fixes has no safety terms,
   so the overpull entry gets no badge. Stop `make serve`, update `main`, start it again.
2. **Fix the token and the address.** Put `FM_TOKEN` and `FM_HOST_IP` in `.env` (see the README).
   Without a fixed token, every restart unpairs the phone. Without `FM_HOST_IP`, the server listens
   on 127.0.0.1 only and the phone cannot connect.
3. **Network.** Laptop and phone on the team's travel router, nothing in its WAN port. The laptop
   keeps the fixed IP that is in the certificate. `ping -c 2 1.1.1.1` must fail.
4. **Pair.** Scan the QR code in the terminal with the phone camera; Safari opens with no
   certificate warning. Then Share, Add to Home Screen, open the home-screen app, and paste the
   pairing address (the home-screen app has its own storage). Expect a green **Models ready** badge.
5. **Warm the models.** Start `make serve` at least 10 minutes early. When `/api/health` shows all
   three servers up, send one entry, one question and one spoken clip, so Whisper and Phonon are
   loaded. The first question takes about 7 s cold and 2 to 3.5 s warm.
6. **Phone-only model.** On Wi-Fi, switch on **On this phone** once and wait for "Ready on this
   phone". The 610 MiB model is then cached on the phone. Switch it off again for the main demo.
7. **Keep the store clean.** Classify with no wellbore chosen. An entry logged with a wellbore joins
   the store at once and can change the Ask sources.
8. **Offline proof shots, filmed before going live.** (a) Laptop terminal next to the browser:
   `ping -c 3 1.1.1.1` and `curl -sI https://huggingface.co` failing, `make serve` running. (b)
   Phone Control Centre: airplane mode on, Wi-Fi on and joined to the router. (c) The phone-only
   step below, with the status bar in frame.
9. Close heavy apps on the laptop (the stack peaks at about 6.5 GB). Restart the phone and close
   Safari tabs, so the phone does not drop the page for memory.

## Part 1: the laptop (about 2 minutes)

Browser on the laptop at `https://localhost:8443` or the router address, Log tab.

| # | Do | Say | Expected screen | If it fails |
| --- | --- | --- | --- | --- |
| 1 | Show the terminal: `ping -c 3 1.1.1.1` | "This laptop has no internet. Everything you see runs on it." | 100% packet loss or "No route to host" | Show the filmed shot (a) |
| 2 | Type "Pulled out of hole, overpull 25 tonnes at 2,840 metres, worked pipe free, circulated bottoms up." and tap Classify | "A crew member logs an overpull. FieldMind flags it and says why." | Red **Problem** badge; reason "safety term (overpull, worked pipe free); model P(problem) 0.00"; activity `drilling_drill`; time in ms | No badge means an old server: restart `make serve` on `main` |
| 3 | Tap to speak and say the same line | "The same works by voice." | Transcript close to "Pulled out of hole, over-pulled 25 tons at 2,840 metros, worked pipe-free, circulated bottoms up."; still **Problem**, same reason | Edit the transcript, or type it |
| 4 | Type "Top drive failure. Troubleshot and repaired top drive." | "Equipment trouble is what the crews flagged, and the trained model learned it." | **Problem**; reason "crew-convention model; model P(problem) 1.00"; activity `interruption_other` | Skip to step 5 |
| 5 | Type "Held kick drill with the crew, well secured in 45 seconds." | "A drill is not a kick." | **OK**; "model P(problem) 0.00" | Skip to step 6 |
| 6 | Ask tab: type "When did we lose circulation before, and what fixed it?" | "Now an engineer asks the old reports." | In about 3 to 4 s, three cited events: 15 December 1992 on NO 15/9-19 S, 25 December 1992 on NO 15/9-19 ST2, 24 November 1997 on NO 15/9-19 B; [n] links, a Sources list, then the answer is spoken | Ask "When did the drawworks shut down on a cooling water alarm?" (step 4 of Part 2) |
| 7 | Type "What is the weather forecast for the Volve field next week?" | "When the reports do not cover a question, it says so." | "The entries do not cover this." | Point at step 6's sources instead |
| 8 | Dashboard tab | "Hours lost to problems, per wellbore and activity." | Table "Problem hours by wellbore and activity"; first row NO 15/9-F-12, interruption other, 446.4 h, 161 entries | Skip |
| 9 | Close | "A 0.6B model trained on the crews' own labels: 0.655 activity accuracy against 0.52 for GPT-6.1 Terra. The alert catches 7 in 10 crew-flagged incidents, with about one alert every two report-days that the crews did not flag." | | |

## Part 2: the iPhone 17

| # | Do | Say | Expected screen | If it fails |
| --- | --- | --- | --- | --- |
| 1 | Open Control Centre | "The phone is in airplane mode. It talks only to the laptop over Wi-Fi." | Airplane icon and Wi-Fi icon, no mobile signal | Show the filmed shot (b) |
| 2 | Open FieldMind from the home screen | "It is installed like an app." | Green **Models ready**; no "Not paired" notice | "Not paired" after a restart means the token changed: paste the pairing address again |
| 3 | Log tab: tap to speak "Took a kick. Shut in well on upper annular. Circulated out kick with drillers method." | "A kick gets flagged even though the crews rarely logged kicks as problems." | **Problem**; reason "safety term (kick, shut in, well control)" | Edit the transcript, or type it |
| 4 | Ask tab: tap to speak "When did the drawworks shut down on a cooling water alarm?" | "Ask by voice, hear the answer." | One sentence: 16 March 2014 on NO 15/9-F-1 C, drawworks shut down on a cooling water alarm, cited [1]; spoken aloud (the wellbore name is read run together) | Edit the transcript before tapping Ask; or type "When were the cranes down because of wind above 40 knots?" |
| 5 | Log tab: switch on **On this phone**, then turn Wi-Fi off in Control Centre | "Now there is no laptop and no network at all." | "Ready on this phone"; header shows "Laptop unreachable" | Stop `make serve` instead of turning Wi-Fi off |
| 6 | Type "Pulled out of hole, overpull 25 t, worked pipe free" | "The problem check still runs on the phone." | **Problem**; reason "safety term (overpull, worked pipe free); model P(problem) 0.00"; time "on this phone, N ms"; activity "Activity needs the laptop" | Play the filmed phone-only clip (c) |
| 7 | Type "Drilled 12 1/4 in hole from 2510 m to 2585 m. ROP 15 m/hr, WOB 12 t, 3200 lpm." | "Routine drilling stays green." | **OK**; "model P(problem) 0.00" | Play clip (c) |

## Backups

| Failure | Backup |
| --- | --- |
| Phone cannot reach the laptop | Check the router IP and the firewall; demo on the laptop at `https://localhost:8443` |
| A model server dies | `/api/health` shows which one; Ctrl+C and `make serve` again (servers were up in 0.5 to 6 s) |
| Whisper mishears | The transcript is editable; type the line |
| An answer is wrong on stage | Say so and show the cited entry under the answer |
| The phone drops the page | Play the phone-only clip; keep "On this phone" for the last step only |
| Everything fails | Play the recorded video |
