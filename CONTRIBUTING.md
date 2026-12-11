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

## How it fits together

One listener in `udp.py` holds UDP 4048 for every config entry and hands each datagram to every entry's `Bridge`. `Bridge` in `bridge.py` owns every other piece below, one bridge per config entry. Frames take this path:

```mermaid
flowchart LR
    WLED["WLED"] -- "DDP, UDP 4048" --> L["udp.py shared listener"]
    L --> F["bridge.py<br>source IP filter, if set"]
    F --> A["ddp.py<br>assemble frame,<br>keep this entry's LED range"]
    A --> M{"bridge mode"}
    M -- "LIVE" --> P["pacer.py<br>max FPS, newest wins"]
    M -- "PAUSED" --> H["hold newest frame"]
    M -- "YIELDED" --> D["drop"]
    P --> E["egress.py<br>delta.py: changed LEDs only<br>frame.py: pack datagrams"]
    E -- "extControl, UDP 60222" --> N["Nanoleaf controller"]
    M -. "LIVE frame" .-> EN["enabler.py<br>display PUT, HTTP 16021"]
    EN -. "enabled" .-> P
    EN -. "enabled" .-> W["watcher.py<br>poll every 5 s"]
    W -. "YIELD: hand off" .-> M
    W -. "REENABLE: re-arm" .-> EN
```

Nothing is sent until the enabler's display PUT succeeds. Then the watcher polls the controller and returns a verdict:

- `YIELD`: someone picked a scene, a color or white in the Nanoleaf app, or the lights read off on two polls in a row.
- `REENABLE`: the controller came back after a failed poll, for example after a reboot.
- `OK`: nothing changed, so the watcher polls again in 5 s.

Either verdict releases the stream. After `REENABLE` the next frame starts again with a fresh display PUT. After `YIELD` the bridge drops frames until WLED is quiet for 3 s, then the next frame starts again the same way.

The bridge mode decides who has the lights:

```mermaid
stateDiagram-v2
    [*] --> PAUSED: setup, until the Paused switch restores
    PAUSED --> LIVE: Paused off (queues the held frame if under 2 s old)
    LIVE --> PAUSED: Paused on
    YIELDED --> PAUSED: Paused on
    LIVE --> YIELDED: watcher YIELD
    YIELDED --> LIVE: WLED quiet for 3 s
```

Turning Paused on always takes over. Turning it off while yielded changes nothing, and WLED going quiet never ends a pause.

## Capturing a controller

`scripts/probe_controller.py` records what a Nanoleaf controller answers. Use it to refresh `tests/fixtures/` or to check a model or firmware version Leafstream hasn't seen. It needs Python 3.14 but not the integration or the venv, and a token from [Get a Nanoleaf token](README.md#get-a-nanoleaf-token).

```bash
export LEAFSTREAM_HOST=<controller IP>
read -rsp 'Token: ' LEAFSTREAM_TOKEN && export LEAFSTREAM_TOKEN  # kept out of shell history
python3.14 scripts/probe_controller.py --steps info,badtoken
```

The capture goes to `~/.leafstream-probe/capture.json` (or `--out`), with the token, serial number, names, MAC and IPv4 addresses replaced by placeholders. Scene names are kept, so read it before sharing. The raw log in `~/.leafstream-probe/` masks only the token, so don't share it. `--steps info --fixtures-dir tests/fixtures` rewrites `get_root.json` and `get_length.json`. `info` and `badtoken` leave the lights alone. `display`, `off` and `reboot` change them, and those three and `scene` ask you to do something or report what you saw. `--help` lists every step.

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
