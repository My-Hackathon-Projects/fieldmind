# The checks in a Linux container: lint, type check, tests and the phone app lint. The app itself
# does not run here, because its model servers use Apple Metal through llama-server on macOS.
# Build from a git clone: the tests list files with git, so the image needs the .git folder.
#   docker build -t fieldmind-checks .
#   docker run --rm fieldmind-checks
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

RUN apt-get update \
    && apt-get install --yes --no-install-recommends git make nodejs npm \
    && rm -rf /var/lib/apt/lists/*

RUN useradd --create-home fieldmind && install -d -o fieldmind -g fieldmind /app
WORKDIR /app

COPY requirements.txt requirements-dev.txt ./
RUN python -m pip install --no-cache-dir --require-hashes \
    -r requirements.txt -r requirements-dev.txt

COPY --chown=fieldmind:fieldmind . .
USER fieldmind
RUN npm ci

# The same tests as continuous integration: no downloaded models and no end-to-end stack.
CMD ["make", "lint", "typecheck", "test", "lint-web", "PYTEST_ARGS=-m 'not models and not e2e'"]
