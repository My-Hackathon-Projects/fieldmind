# distil labs hackathon workshop: meeting notes

Workshop by the distil labs team on the Going Offline track, 28 November 2026 (about 36 minutes).
Summarised from a machine transcript; parts the audio did not capture are listed at the end.

## Track goal and judging

- The track is about **small local models trained from the start**, not about staying on a large
  cloud model such as OpenAI's.
- Judging has three parts:
  - **Lift, 40%**: how much better the fine-tuned model is than the base model it started from
    (the model as downloaded). The skill prints this in the model evaluation step.
  - **Usefulness and real-world application, 30%**: the model must sit inside a useful product,
    not be a good model in a vacuum.
  - **Creativity, 30%**: how unusual and creative the idea is.
- The teacher model is shown above the base model; the aim is to come close to it, at least on a
  specific class of inputs.

## Hardware and the laptop constraint

- The final model **must run on the team's own computer**; data generation and training run in
  the cloud.
- The laptop is the constraint that drives creativity: in practice up to about 4B parameters
  (and slow at that), nothing near 27B.
- No absolute hardware scale: each team **states its hardware at submission** (for example the
  chip and the RAM).
- Smaller is considered more impressive; running on a phone is extra hard and a plus. A model of
  150 to 300 million parameters (a few hundred MB) runs on CPU, even on old laptops; the hard
  part is making it useful.
- Suggested strategy: start with a 4B student; if it works, go down in size step by step.

## How the platform works

- hackathon.md is the fast path (about an hour end to end); onboarding.md is the longer path with
  more complex judges. Both run from a coding agent; the platform has no UI.
- The core of the platform is **synthetic data generation**, not distillation as such: rows are
  generated from the use case, and no real dataset is required.
- Inputs: a train set and a test set if available, the job description (the current system
  prompt) and the config (teacher, student, parallel LLM calls, learning rate and so on).
- Without data, the CLI generates a small smoke set; the agent reviews it and updates the prompt
  until the rows fit the use case.
- A run can be capped by a budget (the demo used 20 dollars).
- The value over prompting an agent directly: an allowed teacher (Anthropic models cannot be
  distilled for licence reasons, so Kimi or GLM is used), a tuned generation prompt, variety
  through mutators, and **cleaning, validators and filters**. Clean data is given as the reason
  students often end up better than their teacher.

### Mutators

- Mutators are lists; generation takes a path through their combinations (a Cartesian product).
- The first generation starts from the real data distribution; later generations are driven by
  the errors the model makes.
- Improving a model mostly means **changing the mix of synthetic data**, not training longer.
- Common failure modes of mutators (for example copying the teacher's blind spots) were not
  covered in general; the team offered to look at specific cases in person.

### Real-world data

- The team's view: large real-world logs contain many mistakes and much noise, and a model
  trained on 100,000 such rows learns the noise. Real data is mainly used to understand the
  distribution.
- A **cleaned real dataset as an anchor is welcome**: it can be uploaded and trained on.
- Pseudo-labelling (keeping real data per class and generating pairs for it) is not built in,
  but can be done by downloading a dataset, changing it and uploading it again; every step's JSON
  can be inspected and edited.

## Training, evaluation and iteration

- Several students can be **trained at the same time** on the same data (4B, 2B, 0.8B, 0.6B), with
  no limit; this "sweep" can also vary epochs, data and mutators.
- Model evaluation compares the base model before training, the fine-tuned model and the teacher
  side by side, with logs that show where the student falls short; those edge cases feed the next
  iteration.
- For conversational use cases, how real users phrase things can differ from the test set;
  logging those cases and iterating on the description is recommended.
- Training must use the distil labs platform; own GPUs are not part of the track. Credits are
  200 dollars and more can be added. A run that runs out of credits still finishes; the next job
  needs more.

## Thinking, judges and quantisation

- Thinking must be **consistent** between training and use: a student trained without thinking
  should not be run with thinking.
- A student can be trained to think briefly (for example about 100 tokens) to keep latency low.
- No judge scores thinking tokens yet; custom LLM-as-a-judge rubrics are possible. Agent
  trajectories are checked on tool calls, which must match exactly.
- Reinforcement learning for thinking use cases is planned for the following week.
- Models are **fine-tuned at full precision and quantised afterwards**; the skill helps choose a
  quantisation. Quantisation may lower the score slightly.

## Other points raised

- Comparing a distil labs model with one distilled elsewhere is welcome, as long as both sit in a
  real product.
- distil labs is text to text only: images can be trained on but not generated; no
  speech-to-text or text-to-speech.

## Points for the FieldMind team to decide

These are open questions raised by the workshop. None has been acted on.

1. **Lift is 40% of the score and is measured against the base model.** Our results so far are
   reported mainly against the teacher, the frontier models and TF-IDF. Should the presentation
   lead with lift (base to fine-tuned: problem accuracy 0.63 to 0.885, activity accuracy 0.13 to
   0.60 for Qwen3.5-0.8B, 0.31 to 0.64 for Qwen3-0.6B)?
2. **The workshop advises against training on large noisy real logs, while our best models train
   on 19,490 real crew labels.** Our measurements favour real labels so far. Keep that approach,
   add a cleaning step, or move the emphasis to synthetic data? The running ablation (synthetic
   only, real plus synthetic) will inform this.
3. **Student size.** The workshop suggests starting at 4B and going down; we started at 0.6B and
   0.8B. Is a 2B or 4B run worth adding for comparison, given that smaller is also praised?
4. **Hardware statement.** The submission must state our laptop: Apple M5 Pro, 24 GB RAM.
5. **Phone.** Running on a phone is called extra hard and a plus; the architecture lists the 0.6B
   classifier on the phone as a stretch goal.

## Not captured by the recording

- Whether judging only counts models trained on the distil labs platform (the answer was
  inaudible).
- One sentence on how close a small model can get to a cloud model ("almost as good ...").
