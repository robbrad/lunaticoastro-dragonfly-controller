"""The bridge's HTTP API, exercised against a fake Dragonfly over real UDP.

Home Assistant reads GET /all every 10 s and presses/releases the roof buttons with
PUT /relay/{id}?state=closed|open, so those response shapes must not change.
"""
from tests.conftest import ROOF_CLOSE_RELAY, ROOF_OPEN_RELAY

ATTEMPTS = 3


def test_get_all_returns_sensors_and_relays_in_the_shape_home_assistant_reads(client):
    response = client.get("/all")

    assert response.status_code == 200
    body = response.json()
    assert body["relays"][0] == {"name": "roof_control_open", "is_active": False, "state": "open"}
    assert body["sensors"][1] == {"name": "closed_limiter", "value": "930", "active": True}
    assert body["sensors"][0] == {"name": "open_limiter", "value": "15", "active": False}


def test_get_sensor_returns_the_reading_and_the_dragonflys_own_on_off_state(client):
    response = client.get("/sensor/1")

    assert response.json() == {"sensor": {"name": "closed_limiter", "value": "930", "active": True}}


def test_put_relay_closed_energises_the_relay_and_returns_the_read_back_state(client, dragonfly):
    response = client.put("/relay/3?state=closed")

    assert response.status_code == 200
    assert response.json()["state"] == "closed"
    assert dragonfly.relays[3] == 1


def test_put_open_button_while_close_button_is_pressed_is_refused(client, dragonfly):
    dragonfly.relays[ROOF_CLOSE_RELAY] = 1

    response = client.put(f"/relay/{ROOF_OPEN_RELAY}?state=closed")

    assert response.status_code == 409
    assert dragonfly.relays[ROOF_OPEN_RELAY] == 0


def test_put_close_button_while_open_button_is_pressed_is_refused(client, dragonfly):
    dragonfly.relays[ROOF_OPEN_RELAY] = 1

    response = client.put(f"/relay/{ROOF_CLOSE_RELAY}?state=closed")

    assert response.status_code == 409
    assert dragonfly.relays[ROOF_CLOSE_RELAY] == 0


def test_put_release_is_allowed_while_the_partner_button_is_pressed(client, dragonfly):
    dragonfly.relays[ROOF_OPEN_RELAY] = 1
    dragonfly.relays[ROOF_CLOSE_RELAY] = 1

    response = client.put(f"/relay/{ROOF_OPEN_RELAY}?state=open")

    assert response.status_code == 200
    assert dragonfly.relays[ROOF_OPEN_RELAY] == 0


def test_put_press_is_refused_when_the_partner_state_cannot_be_read(client, dragonfly):
    dragonfly.faults = ["silent"] * ATTEMPTS

    response = client.put(f"/relay/{ROOF_OPEN_RELAY}?state=closed")

    assert response.status_code == 504
    assert dragonfly.relays[ROOF_OPEN_RELAY] == 0


def test_put_relay_that_does_not_change_returns_bad_gateway(client, dragonfly):
    dragonfly.faults = [None, "ignore_set"]

    response = client.put(f"/relay/{ROOF_OPEN_RELAY}?state=closed")

    assert response.status_code == 502
    assert "still open" in response.json()["detail"]


def test_get_relay_ignores_a_stale_reply_to_another_command(client, dragonfly):
    dragonfly.faults = ["stale"]

    response = client.get(f"/relay/{ROOF_CLOSE_RELAY}")

    assert response.status_code == 200
    assert response.json()["relay"]["state"] == "open"


def test_get_relay_retries_after_a_garbage_reply(client, dragonfly):
    dragonfly.faults = ["garbage"]

    response = client.get(f"/relay/{ROOF_OPEN_RELAY}")

    assert response.status_code == 200
    assert response.json()["relay"]["name"] == "roof_control_open"


def test_get_all_when_the_dragonfly_does_not_answer_returns_gateway_timeout(client, dragonfly):
    dragonfly.faults = ["silent"] * ATTEMPTS

    response = client.get("/all")

    assert response.status_code == 504


def test_relay_id_outside_the_dragonflys_eight_relays_is_rejected(client):
    response = client.put("/relay/8?state=closed")

    assert response.status_code == 422


def test_health_reports_the_dragonfly_firmware(client):
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"bridge": "ok", "dragonfly": "Dragonfly fwv 6.27"}


def test_health_when_the_dragonfly_does_not_answer_returns_service_unavailable(client, dragonfly):
    dragonfly.faults = ["silent"] * ATTEMPTS

    response = client.get("/health")

    assert response.status_code == 503
