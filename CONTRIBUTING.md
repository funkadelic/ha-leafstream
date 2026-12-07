# Contributing to Leafstream

To report a problem, open an issue at https://github.com/funkadelic/ha-leafstream/issues with your Leafstream and Home Assistant versions, what you expected, and a diagnostics file (see the README's Diagnostics section).

## Setting up

You need Python 3.14.

```bash
python3.14 -m venv .venv
.venv/bin/pip install -r requirements-test.txt
.venv/bin/pip install pre-commit && .venv/bin/pre-commit install
```

The pre-commit hook installs Vale and syncs its styles on its first run.

`requirements-test.txt` is what CI installs. It pins one exact Home Assistant release through `pytest-homeassistant`. Don't loosen it to `>=`: pip would then be free to resolve another Home Assistant and the suite would test the wrong one.

## Checks

Run these before you push. CI runs the same commands:

```bash
.venv/bin/pytest                                         # 100% line and branch coverage
.venv/bin/ruff check . && .venv/bin/ruff format --check .
.venv/bin/mypy                                           # strict
```

The pre-commit hook runs ruff and Vale on every commit. ruff can rewrite files under you; stage them again and recommit.

## What CI runs

These checks run on every pull request. The four marked required must pass before a merge.

| Check | What it does |
| --- | --- |
| `test` (required) | Installs `requirements-test.txt`, then runs ruff, mypy and pytest, and uploads coverage and test results to Codecov. |
| `sonar` | Runs a SonarQube scan after `test`. It skips pull requests from forks and Dependabot, and pull requests that touch nothing Sonar reads. |
| `validate` (required) | Runs Home Assistant's hassfest on the manifest, translations and structure. |
| `validate-hacs` (required) | Runs HACS's own repository validation. |
| `pr-title` (required) | Checks the title is a Conventional Commit whose subject starts with a lowercase letter and doesn't end with a period. |
| pre-commit.ci | Runs the local pre-commit hooks, except Vale. |

hassfest and HACS validation also run once a day against `main`, so a new rule in either tool shows up even when nobody has pushed.

Merging to `main` runs release-please, which keeps a release pull request open with the next version and changelog. Merging that pull request publishes the release and attaches `leafstream.zip`, the file HACS installs. To try a build on real lights first, run the **Pre-release (beta)** workflow with your branch selected.

## Writing tests

- Use the `pytest-homeassistant` fixtures and real `homeassistant` imports. Don't hand-mock Home Assistant classes.
- Mock HTTP with `aioclient_mock`. Sockets are blocked; a test that needs loopback UDP uses the `socket_enabled` fixture.
- `aioclient_mock` answers without waiting, and Home Assistant starts background tasks at once, so a mocked request can finish before the code stores its task handle. A test of stop or cancel order needs a `side_effect` that runs `await asyncio.sleep(0)` before it answers, or the test passes with the guard removed.
- Don't mutate a list that comes from `pytest.mark.parametrize`. mutmut reruns the suite in one process, so the second run sees the mutated list.

CI doesn't run mutation testing. Run it by hand from the activated venv, since mutmut calls `mypy` by name. Leave out the module pattern to run the whole integration:

```bash
. .venv/bin/activate
pip install --group mutation
mutmut run --max-children 4 'custom_components.leafstream.<module>.*'
mutmut results
```

mutmut copies only the integration, the tests and the files in `also_copy` under `[tool.mutmut]` in `pyproject.toml` into `mutants/`. If a test reads another repo-root file, add the file there. mutmut keeps old results, so delete `mutants/` after changing the config.

## Code rules

- Keep integration modules under `custom_components/leafstream/` to about 200 lines. Split early.
- No blocking I/O in the event loop. ruff's `ASYNC` rules catch the common cases.
- Log with a module-level `_LOGGER` and lazy `%s` formatting. Never log the token.

## Pull requests

- Branch from `main` and open the pull request as a draft until it is ready.
- The title must be a Conventional Commit using `feat`, `fix`, `perf`, `refactor`, `docs`, `test`, `build`, `ci` or `chore`. release-please builds the changelog and the version number from the squashed title.
- Keep each pull request to one change.
- Don't edit the version in `manifest.json` or add release tags. release-please does both.
