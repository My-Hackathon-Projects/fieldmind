# Contributing to FieldMind

Thank you for helping. This page covers the setup, the checks to run before a pull request, the
code rules and the one data rule that must never be broken.

## Setup

You need Python 3.12 and, for the phone app checks, Node.

1. Make the virtual environment: python3.12 -m venv .venv
2. Install the locked packages with their hashes: make install
3. Run the checks once to see a clean start: make lint typecheck test

The data, the models and the HTTPS certificate are only needed to run the app or the end-to-end
test. The README section "Run it yourself" lists every step.

## Before a pull request

Run these and make sure each one passes:

- make lint (ruff), make typecheck (mypy, strict) and make test (pytest)
- make lint-web (ESLint over the phone app; installs the Node packages from package-lock.json)
- make coverage when you add code, to see which lines your tests reach

When the change touches the models, the data or the problem decision, also run:

- make check-regression, which runs make evaluate into a scratch file and fails on any
  difference from results/metrics.json; if the change is meant to move a number, run make
  evaluate and say which number moved and why in the pull request
- make e2e on a Mac with the models present (every feature with outbound network denied, and
  the app in Chromium and WebKit); install the browsers once with python -m playwright install
  chromium webkit, which puts them in the Playwright cache in your home folder
- make check-requirements, which rewrites docs/REQUIREMENTS.md

To run the same checks in Linux, build the image from a git clone with docker build -t
fieldmind-checks . and run it with docker run --rm fieldmind-checks. The app itself needs
macOS, because its model servers use Apple Metal.

make scan runs the dependency, code and secret scans. Continuous integration runs lint, type
check, tests, lint-web, npm audit and gitleaks on every pull request.

## Code rules

- Python 3.12, mypy strict, ruff with a line length of 100 and the rule set in pyproject.toml.
  No inline suppressions (noqa or type: ignore); fix the code instead.
- Small modules with one purpose each. Name the data shape (a dataclass or a typed dict) before
  writing the logic that uses it.
- No magic numbers: give every number a named constant, with a comment when its value needs a
  reason.
- Errors carry the context needed to act on them and are never swallowed.
- No mutable default arguments and no global state that can be overwritten.
- No debug prints in library code; only command-line entry points print their results.
- Comments explain a non-obvious why, never what the next line does.
- Packages that only the build needs (torch, transformers, datasets, tavily, peft) are imported
  inside the function that needs them, with a typed stub under typings/.
- Tests go through public functions with synthetic data, and unit tests never use the network.
- The phone app is plain ES modules: no inline script or style, and text goes in through
  textContent only. A new file the app serves goes in the SHELL list of web/sw.js.
- Runtime configuration (safety terms, problem threshold, glossary) lives in config/. Changing it
  changes what the app flags, so re-run make flags and make evaluate afterwards.
- Documents are plain English with no emojis and no en or em dashes; a test checks this.
- Commits are small, with a plain imperative message that says what changed.

## The test-well rule

The test wells (F-10, F-11 and their sidetracks, the rows with split equal to test in
data/activities.parquet) are used only to score. Never use them for training, tuning,
thresholds, keyword lists, prompts or examples. Choose anything you tune on the training wells,
for example the validation well slots in pipeline/evaluation/problem_alerts.py.
tests/pipeline/test_leakage.py checks the parts of this rule that a test can see.
