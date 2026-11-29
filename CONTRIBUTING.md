# Contributing to FieldMind

Thank you for helping. This page covers the setup, the checks to run before a pull request, the
model rebuild, the code rules and the one data rule that must never be broken.

## Setup

You need Python 3.12 and, for the phone app checks, Node.

1. Make the virtual environment: python3.12 -m venv .venv
2. Install the locked packages with their hashes: make install
3. Run the checks once to see a clean start: make lint typecheck test

The data, the models and the HTTPS (encrypted web) certificate are only needed to run the app or the end-to-end
tests; the README section "Run it yourself" lists every step. Serving is tested on macOS on Apple
silicon only. To run the checks on Linux, build the image from a git clone with docker build -t
fieldmind-checks . and run it with docker run --rm fieldmind-checks; serving on Linux has not been
tested.

## Before a pull request

Run these and make sure each one passes:

- make lint (ruff), make typecheck (mypy, strict) and make test (pytest)
- make lint-web (ESLint over the phone app; installs the Node packages from package-lock.json)
- make coverage when you add code, to see which lines your tests reach

When the change touches the models, the data or the problem decision, also run:

- make check-regression, which runs make evaluate into a scratch file and fails on any difference
  from results/metrics.json; if the change is meant to move a number, run make evaluate and say
  which number moved and why in the pull request
- make e2e on a Mac with the models present (every feature with outbound network denied, and the app
  in Chromium and WebKit through Playwright); install the browsers once with python -m playwright
  install chromium webkit
- make check-requirements, which rewrites docs/REQUIREMENTS.md

make scan runs pip-audit, bandit, gitleaks and npm audit. Continuous integration runs lint, type
check, tests, lint-web, npm audit and gitleaks on every pull request.

## Rebuilding the classifier files

The shipped GGUF files (llama.cpp's model format) are published at
[Icon1c/fieldmind-classifiers](https://huggingface.co/Icon1c/fieldmind-classifiers), with their
digests in distil/provenance.json. To rebuild them, make gguf downloads a trained adapter, merges it
into Qwen3-0.6B and converts it. It needs, once:

1. The build packages: make install-build.
2. The distil CLI (the distil labs command-line tool), logged in to the team's distil labs account.
3. The llama.cpp source at the commit recorded under rebuild in distil/provenance.json, checked out
   in tools/llama.cpp-src (the make variable LLAMA_SRC).
4. A separate Python environment for llama.cpp's converter, with that checkout's
   requirements/requirements-convert_hf_to_gguf.txt, in tools/.venv-convert (the make variable CONVERT_PY). The converter runs on
   transformers 4, unlike the build environment.
5. llama-quantize on the path (Homebrew's llama.cpp); the rebuild record in distil/provenance.json
   names the version it used.

make provenance then records every file of the chain by sha256 in distil/provenance.json, and with
REBUILD_DIR set it rebuilds both files and records whether they match the shipped ones byte for
byte.

## Code rules

- Python 3.12, mypy strict, ruff (line length 100, rules in pyproject.toml); no inline suppressions
  (noqa or type: ignore).
- Small modules with one purpose; name the data shape (a dataclass or typed dict) before the logic.
- Named constants instead of magic numbers; errors carry context and are never swallowed; no
  mutable default arguments, overwritable global state or debug prints in library code.
- Comments explain a non-obvious why, never what the next line does.
- Build-only packages (torch, transformers, datasets, tavily, peft) are imported inside the function
  that needs them, with a typed stub under typings/.
- Tests go through public functions with synthetic data; unit tests never use the network.
- The phone app is plain ES modules (JavaScript's standard module files): no inline script or style,
  text through textContent only, and every served file in the SHELL list of web/sw.js.
- config/ (safety terms, threshold, glossary) changes what the app flags: re-run make flags and make
  evaluate after changing it.
- Documents are plain English with no emojis and no en or em dashes; a test checks this.
- Small commits with a plain imperative message.

## The test-well rule

The test wells (F-10, F-11 and their sidetracks, the rows with split equal to test in
data/activities.parquet) are used only to score. Never train on them, and never take thresholds,
keyword lists, prompts or examples from them. Choose anything you tune on the training wells, for
example the validation well slots in pipeline/evaluation/problem_alerts.py.
tests/pipeline/test_leakage.py checks the parts of this rule that a test can see. It needs make data
(CI, which has no Volve data, skips it), and one of its tests also needs the team's distil labs
downloads in distil/runs, so it fails in a fresh worktree that lacks them.

The shipped models were never trained on a test well, but the rule was not fully kept: the scores
on the 400 scored test-well rows guided the choice of the teacher prompt round, the activity top-up
and the student size. The other 2,638 test-well entries informed no choice, and they carry the
clean figures. Moving those choices to training-well slots is on the [roadmap](docs/ROADMAP.md),
item 9.
