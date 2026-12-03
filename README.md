# Lunaticoastro Dragonfly Controller

A small HTTP bridge, plus the Python client library behind it, for a [Lunatico](https://www.lunaticoastro.com) **Dragonfly** dome/relay controller. The Dragonfly speaks a UDP text protocol; the bridge turns that into a REST API (read sensors and relays, set relays) that Home Assistant or anything else can call.

Once the container is running, the interactive API docs are at `http://<host>:8080/docs`.

```text
Home Assistant / scripts ──HTTP──▶ bridge (this repo, port 8080) ──UDP :10000──▶ Dragonfly ──▶ relays (roof motor buttons, lights) and sensors
```

## Safety features

The Dragonfly can drive a roll-off roof, so the bridge errs on the side of refusing:

- **Relay interlock.** `RELAY_INTERLOCK` lists relay pairs that must never be energised together, such as a roof's open and close buttons. Energising one while its partner is energised returns **409**. If the partner's state can't be read, the request is refused (504/502) rather than assumed safe. Releasing a relay is always allowed. Relay changes are handled one at a time.
- **Confirmed changes.** After setting a relay, the bridge reads it back and returns **502** if it didn't change.
- **Strict replies.** The Dragonfly echoes each command in its reply. The client discards replies to other commands (such as a late reply to an earlier one) and raises an error for anything unexpected, instead of guessing a relay is released.
- **No retried toggles.** Commands that set a state are retried on silence; a toggle is sent once, because repeating it would toggle it back.

The API has **no authentication**. Run it on a network only trusted devices can reach, or firewall the port.

## Running it

The image is on Docker Hub as [robbrad182/dragonfly-dome-controller](https://hub.docker.com/r/robbrad182/dragonfly-dome-controller). Each release is tagged with its version (e.g. `0.15.0`) as well as `latest`. Pin a version in production so you can roll back.

```bash
docker run -d --name dragonfly-bridge --restart always -p 8080:8080 \
  -e DRAGONFLY_IP=192.168.x.x -e DRAGONFLY_PORT=10000 -e RELAY_INTERLOCK=0:1 \
  robbrad182/dragonfly-dome-controller:latest
```

Or use [docker-compose.yml](docker-compose.yml). To build the image yourself: `docker build -t dragonfly-bridge .`

### Configuration

| Variable | Default | Meaning |
|---|---|---|
| `DRAGONFLY_IP` | `127.0.0.1` | Dragonfly's IP address |
| `DRAGONFLY_PORT` | `10000` | Dragonfly's UDP port |
| `RELAY_INTERLOCK` | *(none)* | Relay pairs never energised together, `a:b`, comma-separated, e.g. `0:1` |
| `DRAGONFLY_TIMEOUT_SECONDS` | `2.0` | How long to wait for each reply (3 attempts for reads and sets) |

Invalid settings stop the container at startup.

## API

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

```bash
pip install -r requirements.txt pytest httpx
python -m pytest -q
```

The tests run against a fake Dragonfly over real UDP ([tests/fake_dragonfly.py](tests/fake_dragonfly.py)), with reply formats captured from real hardware, and can inject silence, stale replies and garbage. CI runs them on every pull request. Merging to `master` bumps the version with commitizen (from the Conventional Commit messages), and the tag push publishes to PyPI and Docker Hub.

## Authors

* **Robert Bradley** - _Initial work_ - [robbrad](https://github.com/robbrad)

## License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

## Acknowledgments

* Miguel Angel García Grande
* Jaime Alemany
* [lunaticoastro.com](https://www.lunaticoastro.com)
