# Lunatico Dragonfly: Home Assistant integration, REST bridge and Python client

Three ways to control a [Lunatico](https://www.lunaticoastro.com) **Dragonfly** relay controller (8 relays, 8 sensor inputs), typically used to run a roll-off-roof observatory:

| | What it is | Use it when |
|---|---|---|
| [Home Assistant integration](#home-assistant) | A custom integration: switches, binary sensors and a roof entity | You use Home Assistant. Nothing else needs to be installed |
| [REST bridge](#rest-bridge) | A Docker container that turns the Dragonfly's UDP protocol into a JSON API, with a relay interlock | You want a JSON API for scripts or other software |
| [Python library](#python-library) | The UDP client the bridge is built on | You are writing your own Python |

```text
Home Assistant integration ──HTTP :80──────────────────────────────┐
                                                                   ▼
Scripts, other software ──HTTP──▶ REST bridge ──UDP :10000──▶ Dragonfly ──▶ relays (roof motor buttons, lights, power)
                                  (Python library)                          and sensors (limit switches, rain, park)
```

The Dragonfly has **no authentication** on any of its interfaces, and neither does the bridge. Anything that can reach them on the network can switch relays, so keep them on a network only trusted devices can reach.

## Direct or through the bridge?

The Home Assistant integration talks to the Dragonfly directly. The bridge is a separate route to the same relays. This is why the integration does not go through the bridge, and when the bridge is still the right tool.

| | Direct (the integration) | Through the bridge |
|---|---|---|
| What you run | Nothing extra | A Docker container, on a machine that must stay up |
| What can fail | Home Assistant, the network, the Dragonfly | All of those, plus the bridge and its host |
| How it talks to the Dragonfly | The Dragonfly's own web interface, port 80 | The Dragonfly's UDP protocol, port 10000 |
| Cost of one reading | 2 requests | About 32 UDP exchanges |
| On/off for an input | The Dragonfly's own reading, using the threshold set in the Dragonfly | The raw 0-1023 reading; you choose the threshold |
| Never pressing both roof buttons | Enforced inside the roof entity, for everything Home Assistant does | Enforced inside the bridge, for every program that goes through it |
| Firmware | Needs the web interface (`/slp/...`); checked on 6.27 | Any firmware that speaks the UDP protocol |

**Use the integration directly** if Home Assistant is what controls your observatory. It is fewer parts between a button on your dashboard and the roof, and fewer things to keep running at a remote site.

**Use the bridge** if something other than Home Assistant needs to switch relays (your own scripts, another automation system), and especially if several things do. Its interlock is then the one place that stops two of them pressing open and close together. For that to be a real guarantee, firewall the Dragonfly so that only the bridge can reach it. Otherwise anything on the network can still switch relays behind the bridge's back.

**Avoid mixing them for the roof.** Neither side knows what the other is doing: the bridge's interlock does not see relay changes made by the integration, and the integration's roof entity does not see requests made through the bridge until its next reading. If both can reach the roof relays, pick one of them to move the roof.

The integration does not offer a "connect through the bridge" option. It would mean two versions of the code that moves the roof, and that code is the part that most needs to stay simple and well tested. If you need it, for example because your firmware has no web interface, or because your Dragonfly is firewalled so that only the bridge can reach it, please [open an issue](https://github.com/robbrad/lunaticoastro-dragonfly-controller/issues).

## Home Assistant

The integration talks to the web interface built into the Dragonfly (`http://<dragonfly>/slp/...`), so it needs no bridge, no YAML and no extra software. It has been checked against a Dragonfly on firmware 6.27.

### What you get

- **A switch for each relay** and **a binary sensor for each input**, named after the labels you gave them in the Dragonfly software. Unlabelled ones are created disabled.
- **An optional roof entity** with open, close and (where possible) stop, built from the relays and limit switches you choose. See [Roll-off roof](#roll-off-roof).
- After changing a relay, the integration reads it back, and reports an error if it did not change.
- If the Dragonfly stops answering, the entities become *unavailable* rather than showing a stale state.

### Install

With [HACS](https://hacs.xyz):

1. HACS → ⋮ → **Custom repositories**. Add `https://github.com/robbrad/lunaticoastro-dragonfly-controller` with type **Integration**.
2. Find **Lunatico Dragonfly** in HACS, download it, and restart Home Assistant.

Without HACS: copy the `custom_components/lunatico_dragonfly` folder from this repository into the `custom_components` folder of your Home Assistant configuration, and restart Home Assistant.

Needs Home Assistant 2025.1 or newer.

### Set up

1. Give the Dragonfly a fixed IP address in your router.
2. **Settings → Devices & services → Add integration → Lunatico Dragonfly**.
3. Enter the Dragonfly's address. Leave the port at 80.

To change how often the Dragonfly is read (every 5 seconds by default), or to set up a roof, press **Configure** on the integration. If you rename relays or inputs in the Dragonfly software, reload the integration to pick up the new names.

### Roll-off roof

**Configure → Roll-off roof** turns the roof's relays and limit switches into one roof entity, which you can put on a dashboard or use in automations (`cover.open_cover`, `cover.close_cover`). Once a relay belongs to the roof it no longer appears as a switch, so the roof can only be moved through the roof entity and its checks.

| Setting | Meaning |
|---|---|
| Open button relay, Close button relay | The relays wired to your roof controller's buttons. If one button does both, choose the same relay for both |
| Fully-open and fully-closed limit switch | The inputs that are on when the roof is at each end |
| How the buttons are pressed | **Short press**: a brief press starts the move, as with a garage-door opener. **Hold until the limit switch is reached**: pressed for the whole move, then released. **Hold, and leave held**: pressed and left pressed until the roof is sent the other way or stopped |
| Longest a move may take | If the limit switch isn't reached in this time, the buttons are released and an error is logged |
| Only move while all of these are on | Sensors that must be on to open *or* close, such as "mount parked" |
| Do not open while any of these is on | Sensors that block opening only, such as a rain sensor. Closing is never blocked by these |

How it behaves:

- With two buttons, the other button is always released, and read back as released, before one is pressed.
- With one button, the roof is only moved from a limit switch. Between the two, there is no telling which way a press would send it, so the request is refused.
- A roof that is already where you asked for it is left alone.
- If a safety sensor is unavailable or missing, the roof does not move.
- **Stop** is offered when the buttons are held, because releasing them stops the roof. It always works, whatever the safety sensors say. It is not offered for a short-press roof, because what stops one of those depends on its controller.
- A held button is still released at its limit switch if Home Assistant restarts mid-move. While Home Assistant is *down*, nothing is supervising the roof, so your roof controller's own limit switches must still stop the motor.

Safety sensors can be any binary sensor or toggle helper, including the Dragonfly's own inputs. To use something else, such as a mount that reports `parked` as text, wrap it in a [template binary sensor](https://www.home-assistant.io/integrations/template/#binary-sensor).

**Test with the roof in sight first.** Start with a long enough travel time, check that open, close and stop do what you expect, and check that a deliberately false safety sensor blocks the move.

### Moving from YAML

If you followed [Lunatico's Home Assistant write-up](https://lunaticoastro.com/dragonfly-home-assistant/) or the `rest`/`rest_command` configuration from this project's issue tracker, the integration replaces all of it: the two raw `rest` sensors, the `rest_command` entries, the sixteen template entities and the roof scripts. Remove those from `configuration.yaml` and `scripts.yaml` once the integration is working, so that two things aren't driving the roof.

## REST bridge

A small HTTP bridge for anything that isn't Home Assistant. It speaks the Dragonfly's UDP protocol and exposes a JSON API (read sensors and relays, set relays). Once the container is running, the interactive API docs are at `http://<host>:8080/docs`.

The Home Assistant integration does not use the bridge. See [Direct or through the bridge?](#direct-or-through-the-bridge) before running both.

### Safety features

The Dragonfly can drive a roll-off roof, so the bridge errs on the side of refusing:

- **Relay interlock.** `RELAY_INTERLOCK` lists relay pairs that must never be energised together, such as a roof's open and close buttons. Energising one while its partner is energised returns **409**. If the partner's state can't be read, the request is refused (504/502) rather than assumed safe. Releasing a relay is always allowed. Relay changes are handled one at a time.
- **Confirmed changes.** After setting a relay, the bridge reads it back and returns **502** if it didn't change.
- **Strict replies.** The Dragonfly echoes each command in its reply. The client discards replies to other commands (such as a late reply to an earlier one) and raises an error for anything unexpected, instead of guessing a relay is released.
- **No retried toggles.** Commands that set a state are retried on silence; a toggle is sent once, because repeating it would toggle it back.

### Running it

The image is on Docker Hub as [robbrad182/dragonfly-dome-controller](https://hub.docker.com/r/robbrad182/dragonfly-dome-controller). Each release is tagged with its version (e.g. `0.15.0`) as well as `latest`. Pin a version in production so you can roll back.

```bash
docker run -d --name dragonfly-bridge --restart always -p 8080:8080 \
  -e DRAGONFLY_IP=192.168.x.x -e DRAGONFLY_PORT=10000 -e RELAY_INTERLOCK=0:1 \
  robbrad182/dragonfly-dome-controller:latest
```

Or use [docker-compose.yml](docker-compose.yml). To build the image yourself: `docker build -t dragonfly-bridge .`

#### Configuration

| Variable | Default | Meaning |
|---|---|---|
| `DRAGONFLY_IP` | `127.0.0.1` | Dragonfly's IP address |
| `DRAGONFLY_PORT` | `10000` | Dragonfly's UDP port |
| `RELAY_INTERLOCK` | *(none)* | Relay pairs never energised together, `a:b`, comma-separated, e.g. `0:1` |
| `DRAGONFLY_TIMEOUT_SECONDS` | `2.0` | How long to wait for each reply (3 attempts for reads and sets) |

Invalid settings stop the container at startup.

### API

| Method and path | Returns |
|---|---|
| `GET /all` | `{"sensors": [{"name", "value"} ×8], "relays": [{"name", "is_active", "state"} ×8]}` |
| `GET /sensors`, `GET /sensor/{0-7}` | Sensor names and raw readings |
| `GET /relays`, `GET /relay/{0-7}` | Relay names and states |
| `PUT /relay/{0-7}?state=closed\|open` | Sets a relay. `closed` energises it (presses the button), `open` releases it. Returns `{"status", "relay_id", "state"}`, where `state` is read back from the Dragonfly |
| `GET /health` | `{"bridge": "ok", "dragonfly": "Dragonfly fwv 6.27"}`, or **503** if the Dragonfly isn't answering. Also used by the Docker healthcheck |

Relay `state` is the relay's contact state, not the roof's: `closed` means energised.

| Status | Meaning |
|---|---|
| 409 | Interlock: the partner relay is energised |
| 422 | Relay or sensor id outside 0-7, or a state other than `open`/`closed` |
| 502 | The Dragonfly returned an error or an unexpected reply, or a relay didn't change |
| 504 | The Dragonfly didn't answer |

## Python library

```python
from dragonfly_dome.controller import DragonFlyDomeController, DragonflyError

with DragonFlyDomeController("192.168.x.x", 10000) as dragonfly:
    print(dragonfly.echo())               # "Dragonfly fwv 6.27"
    print(dragonfly.get_relay_status(0))  # "open" or "closed"
```

Failures raise subclasses of `DragonflyError`: `DragonflyTimeoutError` (also a `TimeoutError`), `DragonflyConnectionError` (also a `ConnectionError`), `DragonflyCommandError` and `DragonflyProtocolError`.

## Development

The bridge and client, and the Home Assistant integration, are tested in separate environments, because Home Assistant pins its own versions of almost everything.

```bash
# Bridge and client (Python 3.12)
pip install -r requirements-test.txt
python -m pytest

# Home Assistant integration (Python 3.14)
pip install -r tests_ha/requirements.txt
python -m pytest tests_ha
ruff check . && ruff format --check .
```

Both suites run against a fake Dragonfly ([tests/fake_dragonfly.py](tests/fake_dragonfly.py)) whose reply formats were captured from real hardware. The bridge tests talk to it over real UDP and can inject silence, stale replies and garbage. The integration tests run Home Assistant against it over real HTTP, with nothing mocked in between.

CI runs both suites, plus Home Assistant's `hassfest` and the HACS validator, on every pull request. Merging to `master` bumps the version with commitizen (from the Conventional Commit messages), and the release publishes the Python library to PyPI and the bridge image to Docker Hub. The integration takes its version from the same release.

## Authors

* **Robert Bradley** - _Initial work_ - [robbrad](https://github.com/robbrad)

## License

This project is licensed under the Apache License 2.0 - see the [LICENSE](LICENSE) file for details.

## Acknowledgments

* Miguel Angel García Grande
* Jaime Alemany
* [lunaticoastro.com](https://www.lunaticoastro.com)
