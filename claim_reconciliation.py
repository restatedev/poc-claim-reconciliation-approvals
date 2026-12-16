"""ClaimReconciliation: one durable workflow per remittance line (keyed by claim line id).

Replaces the per-line workflow on the current orchestrator, and the separate task store next to
it: the workflow itself holds the case. A reviewer acts through its shared handlers (`approve`,
`reject`), the insurer answers through `insurer_decision`; each resolves a durable promise the
workflow is suspended on. The UI reads `status`. Every step is journaled: if the service crashes
mid-way, Restate replays the journal and carries on from the last finished step, so nothing is
posted, proposed, submitted or decided twice. The review SLA timer is durable too: a restart
doesn't reset it. The journal is also the audit trail: the Restate UI shows every step, timer and
decision of a case, with times.
"""

from datetime import timedelta

import restate

from internal import mocks
from triage_agent import propose
from worklist import add, remove

logger = restate.getLogger(__name__)

# Auto-match tolerance in dollars: a paid amount this close to the contracted amount posts on its own.
TOLERANCE = 1.00
# Time a reviewer has to decide before the case is flagged as escalated.
REVIEW_SLA = timedelta(seconds=45)  # production: e.g. timedelta(days=2)

claim_reconciliation = restate.Workflow("ClaimReconciliation")


def decision(ctx, review_round: int) -> restate.DurablePromise:
    # One promise per review round: a workflow promise resolves only once, so each
    # reject -> re-triage cycle waits on a fresh one.
    return ctx.promise(f"decision-{review_round}", type_hint=dict)


@claim_reconciliation.main()
async def run(ctx: restate.WorkflowContext, line: dict) -> str:
    """line: one remittance line the insurer sent back (parsed upstream from the remittance file),
    started by whatever receives those files (here the demo feed)."""
    ctx.set("invocation", ctx.request().id)  # for the UI's link to this case's journal
    ctx.set("line", line)

    # Match what we were paid against what the contract says we should have been paid.
    variance = round(line["paid"] - line["contracted"], 2)
    if abs(variance) <= TOLERANCE:
        await post(ctx, "payment", line["paid"])
        return close(ctx, "auto_posted")

    # A mismatch: the agent drafts an appeal and a person approves it before anything goes out.
    ctx.object_send(add, key="review", arg=ctx.key())  # one-way: never waits on the Worklist
    proposal = await review(ctx, line, variance)
    ctx.object_send(remove, key="review", arg=ctx.key())

    # Submit inside a journaled step with an idempotency key: if the service dies right after the
    # call, the retry carries the same key and the clearinghouse doesn't file it twice.
    claim = {"line_id": ctx.key(), "payer": line["payer"], "letter": proposal["letter"], "amount": -variance}
    await ctx.run_typed("submit appeal", mocks.submit_appeal, idempotency_key=f"{ctx.key()}:appeal", claim=claim)

    # Wait for the insurer's callback: weeks in production, at no cost while suspended.
    ctx.set("status", "awaiting_insurer")
    answer = await ctx.promise("insurer", type_hint=dict).value()
    logger.info("line %s: insurer paid %s", ctx.key(), answer["paid"])
    await post(ctx, "recovery", answer["paid"])
    return close(ctx, "recovered")


async def review(ctx: restate.WorkflowContext, line: dict, variance: float) -> dict:
    """Agent proposes, a person approves or rejects with a note (back to the agent). Returns the
    approved proposal."""
    review_round, note = 0, None
    while True:
        review_round += 1
        ctx.set("status", "triage")
        proposal = await ctx.service_call(
            propose, arg={"line": line, "variance": variance, "round": review_round, "note": note}
        )
        ctx.set("proposal", proposal)
        ctx.set("round", review_round)
        ctx.set("status", "awaiting_review")

        # The decision, raced against the SLA timer. Both are durable; the invocation suspends and
        # holds no compute while it waits. Unlike the docs' approval-with-timeout pattern, a missed
        # SLA doesn't end the wait: the case is flagged and keeps waiting (in production, notify
        # someone here).
        promise = decision(ctx, review_round)
        winner, value = await restate.select(
            decided=promise.value(), sla=ctx.sleep(REVIEW_SLA, name="review SLA")
        )
        if winner == "sla":
            ctx.set("status", "escalated")
            logger.info("line %s: round %d, SLA missed, escalated", ctx.key(), review_round)
            value = await promise.value()

        if value["decision"] == "approved":
            logger.info("line %s: approved by %s in round %d", ctx.key(), value["by"], review_round)
            return proposal
        note = value["note"]
        logger.info("line %s: rejected by %s: %s", ctx.key(), value["by"], note)


async def post(ctx: restate.WorkflowContext, kind: str, amount: float) -> None:
    # The idempotency key makes a retried post land once in the ledger.
    entry = {"type": kind, "amount": round(amount, 2)}
    await ctx.run_typed("post to ledger", mocks.post_to_ledger, idempotency_key=f"{ctx.key()}:{kind}", entry=entry)


def close(ctx: restate.WorkflowContext, outcome: str) -> str:
    ctx.set("outcome", outcome)
    ctx.set("status", "closed")
    logger.info("line %s: closed, %s", ctx.key(), outcome)
    return outcome


async def resolve_decision(ctx: restate.WorkflowSharedContext, req: dict, value: dict) -> dict:
    # The caller names the round it is deciding (what the UI was showing), so a stale click can't
    # decide a newer proposal. The promise resolves once: of two concurrent clicks, exactly one
    # counts.
    review_round = req.get("round")
    status = await ctx.get("status", type_hint=str)
    if status not in ("awaiting_review", "escalated") or await ctx.get("round", type_hint=int) != review_round:
        return {"accepted": False, "reason": f"not waiting on a decision for round {review_round}"}
    try:
        await decision(ctx, review_round).resolve({**value, "by": req["by"]})
    except restate.TerminalError as e:
        return {"accepted": False, "reason": f"already decided ({e.message})"}
    return {"accepted": True}


@claim_reconciliation.handler()
async def approve(ctx: restate.WorkflowSharedContext, req: dict) -> dict:
    """req: {round, by}"""
    return await resolve_decision(ctx, req, {"decision": "approved"})


@claim_reconciliation.handler()
async def reject(ctx: restate.WorkflowSharedContext, req: dict) -> dict:
    """req: {round, by, note}: the agent re-triages with the note as extra context."""
    if not req.get("note"):
        raise restate.TerminalError("a rejection needs a note for the agent", status_code=400)
    return await resolve_decision(ctx, req, {"decision": "rejected", "note": req["note"]})


@claim_reconciliation.handler()
async def insurer_decision(ctx: restate.WorkflowSharedContext, answer: dict) -> dict:
    """The clearinghouse's callback: {paid: amount}. Replaces the insurer webhook -> signal
    plumbing. Resolves once; a duplicate callback is ignored."""
    try:
        await ctx.promise("insurer", type_hint=dict).resolve(answer)
    except restate.TerminalError:
        return {"accepted": False, "reason": "already answered"}
    return {"accepted": True}


@claim_reconciliation.handler()
async def status(ctx: restate.WorkflowSharedContext) -> dict:
    """Everything the worklist UI shows for one case."""
    keys = ["status", "outcome", "line", "round", "proposal", "invocation"]
    return {k: await ctx.get(k) for k in keys}
