# Contributing

Thanks for contributing to `gedwerk`. This project lives in a GitHub
repository; all collaboration happens through pull requests (PRs).

## Setup

Follow the setup steps in [README.md](README.md). Use `make check` as the
gate before opening or updating a merge request — it runs tests, lint,
formatting and type-checking in one go.

## Getting started

1. Pick an issue (or open one) so there is a clear scope.
2. Create a branch named with the issue/topic, e.g.
   `feat/75-year-rule-option` or `fix/dangling-ref-edge-case`.
3. Make your changes, adding or updating tests alongside.
4. Run `make check` — everything must pass.
5. Push the branch and open a pull request.

## Workflow

- Keep each PR focused on a single concern.
- Conventions: pure helpers in `gedwerk/core` stay `gedcom`-free,
  transformers follow the `Transformer` ABC in
  `gedwerk/anonymize/transforms/base.py`, logs carry no personal data
  (counts and codes only), no comments unless they explain non-obvious
  intent.
- Tests use the helpers in `tests/conftest.py` (`parse`, `run`, `dump`) and
  `io.BytesIO(...)` when parsing GEDCOM strings.

## Verification (must all pass)

CI (`.github/workflows/ci.yml`) runs exactly these on every push and PR,
across Python 3.9–3.12:

```bash
.venv/bin/python -m pytest -q            # tests
.venv/bin/python -m ruff check .         # lint
.venv/bin/python -m ruff format --check .  # formatting
.venv/bin/python -m mypy gedwerk        # type-check
```

Run them locally with `make check` before pushing.

## Commit messages

Match the project style: short imperative summary, optional details below.
Reference the issue number where relevant.

## Release process

Before **every push** with user-visible changes:

1. Bump `__version__` in `gedwerk/__init__.py` (semver; `pyproject.toml`
   reads the version dynamically from it).
2. Move all `[Unreleased]` entries in `CHANGELOG.md` into a new version
   section with the push date.
3. The pushed version and the newest `CHANGELOG.md` entry must match.

To publish a release:

1. Commit the version bump + changelog entries and push to `master`.
2. Tag the release commit: `git tag v0.1.0 && git push origin v0.1.0`.
3. The `release.yml` workflow verifies the tag matches `__version__` and
   `CHANGELOG.md`, runs the full suite, builds sdist+wheel, checks the
   metadata and uploads to PyPI (credentials: the `PYPI_USERNAME` /
   `PYPI_PASSWORD` repository secrets).

## Reporting issues

Open an issue with the GEDCOM input (or a minimal reproducer) and the
command you ran.
