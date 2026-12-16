"""Entry point: serves the Restate services over HTTP/2 with hypercorn (see Dockerfile)."""

import logging

import restate

from claim_reconciliation import claim_reconciliation
from internal.clearinghouse import clearinghouse
from internal.feed import feed
from triage_agent import triage_agent
from worklist import worklist

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

app = restate.app([claim_reconciliation, triage_agent, worklist, clearinghouse, feed])
