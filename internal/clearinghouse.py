# Mock insurer behind a clearinghouse. In production this is an external system that calls our
# webhook back days or weeks later; here a durable delayed send plays that part.
from datetime import timedelta

import restate

from claim_reconciliation import insurer_decision
from internal import mocks

clearinghouse = restate.Service("Clearinghouse")
log = restate.getLogger("clearinghouse")


@clearinghouse.handler()
async def submit(ctx: restate.Context, claim: dict) -> None:
    cfg = await ctx.run_typed("read insurer config", mocks.read, name="insurer.yaml")
    if claim["payer"] in cfg["never_answers"]:
        log.info("insurer %s will never answer %s", claim["payer"], claim["line_id"])
        return
    log.info("insurer will pay %s for %s in %ss", claim["amount"], claim["line_id"], cfg["answer_after_seconds"])
    ctx.workflow_send(
        insurer_decision, key=claim["line_id"], arg={"paid": claim["amount"]},
        send_delay=timedelta(seconds=cfg["answer_after_seconds"]),
    )
