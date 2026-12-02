
import json
import logging
import os
import secrets
from pathlib import Path
from typing import Any

import requests
import xmltodict
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException
from netmiko import ConnectHandler
from ncclient import manager
from pydantic import BaseModel, Field

# Paths and configuration
ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
LOG_DIR = ROOT / "logs"
DATA_DIR.mkdir(exist_ok=True)
LOG_DIR.mkdir(exist_ok=True)

load_dotenv(ROOT / ".env")
WEBHOOK_TOKEN = os.getenv("WEBHOOK_TOKEN", "")

# Centralized logging
logging.basicConfig(
    filename=LOG_DIR / "lab6.log",
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger("lab6")


def log(marker: str, **fields: Any) -> None:
    details = " ".join(f"{key}={value}" for key, value in fields.items())
    logger.info("%s %s", marker, details)


app = FastAPI(title="Lab 6 Reverse APIs and Webhooks")


@app.on_event("startup")
def startup() -> None:
    log("SERVER_STARTED")


def require_token(x_webhook_token: str | None = Header(default=None, alias="X-Webhook-Token")):
    if not WEBHOOK_TOKEN or not x_webhook_token or not secrets.compare_digest(
        x_webhook_token, WEBHOOK_TOKEN
    ):
        log("SECURITY_VALIDATION=FAIL")
        raise HTTPException(status_code=401, detail="Invalid or missing webhook token")
    log("SECURITY_VALIDATION=PASS")


def save_json(filename: str, content: Any) -> None:
    (DATA_DIR / filename).write_text(
        json.dumps(content, indent=2), encoding="utf-8"
    )
    log(f"RAW_SAVED={filename}")


class DeviceCommand(BaseModel):
    command: str = Field(default="show version")


class RestconfRequest(BaseModel):
    host: str
    username: str
    password: str
    path: str = "/restconf/data/ietf-system:system-state"


class NetconfRequest(BaseModel):
    host: str
    username: str
    password: str
    port: int = 830


@app.get("/")
def health():
    return {"status": "ok", "service": "lab6"}


@app.post("/joke")
def joke(_: None = Depends(require_token)):
    log("WEBHOOK_RECEIVED=/joke")
    log("JOKE_API_CALLED")

    response = requests.get(
        "https://icanhazdadjoke.com/",
        headers={"Accept": "application/json"},
        timeout=15,
    )
    response.raise_for_status()
    result = response.json()

    save_json("joke.json", result)
    (DATA_DIR / "joke.txt").write_text(result["joke"], encoding="utf-8")
    return result


@app.post("/card/draw")
def draw_card(_: None = Depends(require_token)):
    log("WEBHOOK_RECEIVED=/card/draw")
    log("CARD_API_CALLED")

    base = "https://deckofcardsapi.com/api"
    deck_response = requests.get(f"{base}/deck/new/", timeout=15)
    deck_response.raise_for_status()
    deck = deck_response.json()

    draw_response = requests.get(
        f"{base}/deck/{deck['deck_id']}/draw/",
        params={"count": 1},
        timeout=15,
    )
    draw_response.raise_for_status()
    result = draw_response.json()

    save_json("card.json", result)
    card = result["cards"][0]
    summary = f"{card['value']} of {card['suit']}"
    (DATA_DIR / "card.txt").write_text(summary, encoding="utf-8")
    return {"deck_id": deck["deck_id"], "card": card, "summary": summary}


@app.post("/device/command")
def device_command(payload: DeviceCommand, _: None = Depends(require_token)):
    log("WEBHOOK_RECEIVED=/device/command")
    log("NETWORK_DEVICE_CALLED")

    if not payload.command.strip().lower().startswith("show "):
        raise HTTPException(status_code=400, detail="Only read-only show commands are allowed")

    device = {
        "device_type": "cisco_ios",
        "host": os.getenv("DEVICE_HOST"),
        "username": os.getenv("DEVICE_USERNAME"),
        "password": os.getenv("DEVICE_PASSWORD"),
        "port": int(os.getenv("DEVICE_SSH_PORT", "22")),
    }

    try:
        with ConnectHandler(**device) as connection:
            log("CONNECT_OK: NETMIKO")
            output = connection.send_command(payload.command)
    except Exception:
        logger.exception("NETMIKO_CONNECTION_FAILED")
        raise HTTPException(status_code=502, detail="Device command failed")

    (DATA_DIR / "device_cmd.txt").write_text(output, encoding="utf-8")
    return {"status": "success", "command": payload.command, "output_preview": output[:500]}


@app.post("/restconf/system")
def restconf_system(payload: RestconfRequest, _: None = Depends(require_token)):
    log("WEBHOOK_RECEIVED=/restconf/system")
    log("RESTCONF_CALLED")

    restconf_port = int(os.getenv("DEVICE_RESTCONF_PORT", "443"))
    url = f"https://{payload.host}:{restconf_port}{payload.path}"

    try:
        response = requests.get(
            url,
            auth=(payload.username, payload.password),
            headers={"Accept": "application/yang-data+json"},
            verify=False,
            timeout=20,
        )
        response.raise_for_status()
        result = response.json()
    except requests.RequestException:
        logger.exception("RESTCONF_REQUEST_FAILED")
        raise HTTPException(status_code=502, detail="RESTCONF request failed")

    save_json("restconf_system.json", result)
    return {"status": "success", "data": result}


@app.post("/netconf/system")
def netconf_system(payload: NetconfRequest, _: None = Depends(require_token)):
    log("WEBHOOK_RECEIVED=/netconf/system")
    log("NETCONF_CALLED")

    try:
        with manager.connect(
            host=payload.host,
            port=int(os.getenv("DEVICE_NETCONF_PORT", "830")),
            username=payload.username,
            password=payload.password,
            hostkey_verify=False,
            device_params={"name": "iosxe"},
            timeout=30,
        ) as connection:
            reply = connection.get_config(source="running")
            raw_xml = reply.xml

        (DATA_DIR / "netconf_system.xml").write_text(raw_xml, encoding="utf-8")
        log("RAW_SAVED=netconf_system.xml")
        summary = xmltodict.parse(raw_xml)
    except Exception:
        logger.exception("NETCONF_REQUEST_FAILED")
        raise HTTPException(status_code=502, detail="NETCONF request failed")

    (DATA_DIR / "netconf_system.txt").write_text(
        json.dumps(summary, indent=2), encoding="utf-8"
    )
    return {"status": "success", "data": summary}
