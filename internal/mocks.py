import json
import logging
import os
import urllib.request
from pathlib import Path

import yaml

DATA = Path(__file__).parent / "mockdata"
INGRESS = os.environ.get("RESTATE_INGRESS", "http://localhost:8080")
log = logging.getLogger("mocks")


def read(name: str):
    return yaml.safe_load((DATA / name).read_text())


def post_to_ledger(idempotency_key: str, entry: dict) -> str:
    log.info("LEDGER %s: %s", idempotency_key, entry)
    return f"gl-{idempotency_key}"


def submit_appeal(idempotency_key: str, claim: dict) -> str:
    # An HTTP call to the clearinghouse API. The mock clearinghouse happens to be a Restate
    # service, so Restate's ingress dedups on the Idempotency-Key header like a real API would.
    req = urllib.request.Request(
        f"{INGRESS}/Clearinghouse/submit/send",
        json.dumps(claim).encode(),
        {"Content-Type": "application/json", "idempotency-key": idempotency_key},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.loads(resp.read())["status"]  # Accepted, or PreviouslyAccepted on a retry
