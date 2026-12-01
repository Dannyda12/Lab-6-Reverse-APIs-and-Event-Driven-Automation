import os
import sys
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

os.environ["WEBHOOK_TOKEN"] = "test-token"

from src.app import app

client = TestClient(app)


def test_health_endpoint():
    response = client.get("/")
    assert response.status_code == 200


def test_joke_requires_token():
    response = client.post("/joke")
    assert response.status_code == 401


def test_card_requires_token():
    response = client.post("/card/draw")
    assert response.status_code == 401


def test_device_command_requires_token():
    response = client.post(
        "/device/command",
        json={"command": "show version"},
    )
    assert response.status_code == 401


def test_restconf_requires_token():
    response = client.post(
        "/restconf/system",
        json={
            "host": "example.com",
            "username": "test",
            "password": "test",
        },
    )
    assert response.status_code == 401


def test_netconf_requires_token():
    response = client.post(
        "/netconf/system",
        json={
            "host": "example.com",
            "username": "test",
            "password": "test",
        },
    )
    assert response.status_code == 401

from fastapi import HTTPException
from src.app import require_token


def test_valid_webhook_token():
    assert require_token("test-token") is None


def test_invalid_webhook_token():
    try:
        require_token("wrong-token")
        assert False, "Expected HTTPException"
    except HTTPException as error:
        assert error.status_code == 401