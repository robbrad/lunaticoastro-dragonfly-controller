# Lunatico Dragonfly: Home Assistant integration, REST bridge and Python client

Three ways to control a [Lunatico](https://www.lunaticoastro.com) **Dragonfly** relay controller (8 relays, 8 sensor inputs), typically used to run a roll-off-roof observatory:

| | What it is | Use it when |
|---|---|---|
| [Home Assistant integration](#home-assistant) | A custom integration: switches, binary sensors, a roof entity and a dashboard card | You use Home Assistant. Nothing else needs to be installed |
| [REST bridge](#rest-bridge) | A Docker container that turns the Dragonfly's UDP protocol into a JSON API, with a relay interlock | You want a JSON API for scripts or other software |
| [Python library](#python-library) | The UDP client the bridge is built on | You are writing your own Python |

```text
Home Assistant integration ──HTTP :80 (or through the bridge)──────┐
                                                                   ▼
Scripts, other software ──HTTP──▶ REST bridge ──UDP :10000──▶ Dragonfly ──▶ relays (roof motor buttons, lights, power)
                                  (Python library)                          and sensors (limit switches, rain, park)
```

The Dragonfly has **no authentication** on any of its interfaces, and neither does the bridge. Anything that can reach them on the network can switch relays, so keep them on a network only trusted devices can reach.

## Direct or through the bridge?

The Home Assistant integration can reach the Dragonfly either way, and asks which when you set it up. Everything it offers (switches, sensors, the roof, the dashboard card) is the same both ways. If you are not already running the bridge, connect directly.

| | Direct | Through the bridge |
|---|---|---|
| What you run | Nothing extra | A Docker container, on a machine that must stay up |
| What can fail | Home Assistant, the network, the Dragonfly | All of those, plus the bridge and its host |
| How the Dragonfly is reached | Its own web interface, port 80 | Its UDP protocol, port 10000 |
| Cost of one reading | 2 requests | About 33 UDP exchanges |
| Never pressing both roof buttons | Enforced by the roof entity, for everything Home Assistant does | Enforced by the roof entity, and again by the bridge for every program that goes through it |
| Firmware | Needs the web interface (`/slp/...`); checked on 6.27 | Any firmware that speaks the UDP protocol |

**Connect directly** if Home Assistant is the only thing that controls your observatory. It is fewer parts between a button on your dashboard and the roof, and fewer things to keep running at a remote site.

**Connect through the bridge** if:

- something other than Home Assistant also switches relays (your own scripts, another automation system). With `RELAY_INTERLOCK` set, the bridge is then the one place that stops any two of them pressing open and close together;
- your Dragonfly is firewalled so that only the bridge can reach it. That firewall is also what turns the interlock into a real guarantee: without it, anything on the network can still switch relays behind the bridge's back;
- your Dragonfly's firmware has no web interface.

**Do not let two routes move the roof.** If Home Assistant connects directly while scripts use the bridge, neither knows what the other is doing: the bridge's interlock does not see relay changes made directly, and the roof entity only sees the bridge's changes at its next reading. Send everything that moves the roof the same way.

You can switch later without losing your entities: **Settings → Devices & services → Lunatico Dragonfly → ⋮ → Reconfigure**.

## Home Assistant

By default the integration talks to the web interface built into the Dragonfly (`http://<dragonfly>/slp/...`), so it needs no bridge, no YAML and no extra software. It can also go [through the bridge](#direct-or-through-the-bridge). It has been checked against a Dragonfly on firmware 6.27.

### What you get

- **A switch for each relay** and **a binary sensor for each input**, named after the labels you gave them in the Dragonfly software. Unlabelled ones are created disabled.
- **An optional roof entity** with open, close and (where possible) stop, built from the relays and limit switches you choose. See [Roll-off roof](#roll-off-roof).
- **A dashboard card** showing the roof, relays and sensors together. See [Dashboard card](#dashboard-card).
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
3. Choose **Directly to the Dragonfly** and enter its address, leaving the port at 80. Or choose **Through the REST bridge** and enter the address and port of the bridge, which must be version 0.16 or newer.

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

### Dashboard card

![The Dragonfly card: on the left a closed roof with open, stop and close buttons; on the right an open roof asking for confirmation before closing. Below each are relay toggles and sensor states.](docs/dragonfly-card.png)

The integration comes with its own card, so there is nothing more to install. Edit a dashboard, **Add card**, and search for **Dragonfly**; or add it in YAML:

```yaml
type: custom:dragonfly-card
```

It finds the Dragonfly's roof, relays and sensors by itself. If the card isn't offered straight after installing, refresh the browser once.

| Option | Default | Meaning |
|---|---|---|
| `title` | The device's name | Heading of the card |
| `device_id` | The first Dragonfly | Which Dragonfly to show, if you have more than one. Easiest to choose in the card's visual editor |
| `confirm_roof` | `true` | Ask "Open the roof?" before opening or closing. Stop never asks |
| `show_relays` | `true` | Show the relay toggles |
| `show_sensors` | `true` | Show the sensors |

If the roof refuses to move, the card shows why, for example that the mount isn't parked. Relays and sensors you have disabled or hidden in Home Assistant are left out.

### Moving from YAML

If you followed [Lunatico's Home Assistant write-up](https://lunaticoastro.com/dragonfly-home-assistant/) or the `rest`/`rest_command` configuration from this project's issue tracker, the integration replaces all of it: the two raw `rest` sensors, the `rest_command` entries, the sixteen template entities and the roof scripts. Remove those from `configuration.yaml` and `scripts.yaml` once the integration is working, so that two things aren't driving the roof.

## REST bridge

A small HTTP bridge for anything that isn't Home Assistant. It speaks the Dragonfly's UDP protocol and exposes a JSON API (read sensors and relays, set relays). Once the container is running, the interactive API docs are at `http://<host>:8080/docs`.

The Home Assistant integration can use the bridge, but doesn't need it. See [Direct or through the bridge?](#direct-or-through-the-bridge).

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
| `GET /all` | `{"sensors": [{"name", "value", "active"} ×8], "relays": [{"name", "is_active", "state"} ×8]}` |
| `GET /sensors`, `GET /sensor/{0-7}` | Sensor names, raw readings (`value`, 0-1023) and on/off states (`active`, as the Dragonfly reads them with the threshold set in it) |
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

Both suites run against a fake Dragonfly ([tests/fake_dragonfly.py](tests/fake_dragonfly.py)) whose reply formats were captured from real hardware. The bridge tests talk to it over real UDP and can inject silence, stale replies and garbage. The integration tests run Home Assistant against it with nothing mocked in between, most of them twice: once over the Dragonfly's own HTTP interface, and once through the real bridge. The dashboard card has no automated tests; check it in a browser after changing it.

CI runs both suites, plus Home Assistant's `hassfest` and the HACS validator, on every pull request. Merging to `master` bumps the version with commitizen (from the Conventional Commit messages), and the release publishes the Python library to PyPI and the bridge image to Docker Hub. The integration takes its version from the same release.

## Authors

* **Robert Bradley** - _Initial work_ - [robbrad](https://github.com/robbrad)

## License

This project is licensed under the Apache License 2.0 - see the [LICENSE](LICENSE) file for details.

## Acknowledgments

* Miguel Angel García Grande
* Jaime Alemany
* [lunaticoastro.com](https://www.lunaticoastro.com)
