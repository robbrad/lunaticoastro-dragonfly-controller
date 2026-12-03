import pytest
from fastapi.testclient import TestClient

from tests.fake_dragonfly import FakeDragonfly

ROOF_OPEN_RELAY = 0
ROOF_CLOSE_RELAY = 1


@pytest.fixture
def dragonfly():
    fake = FakeDragonfly()
    yield fake
    fake.stop()


@pytest.fixture
def client(dragonfly):
    from server import Settings, create_app

    settings = Settings(
        dragonfly_ip="127.0.0.1",
        dragonfly_port=dragonfly.port,
        interlocked_relays=((ROOF_OPEN_RELAY, ROOF_CLOSE_RELAY),),
        reply_timeout_seconds=0.2,
    )
    return TestClient(create_app(settings))
