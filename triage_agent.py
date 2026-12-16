"""TriageAgent: drafts an appeal for a remittance line that didn't match the contract.

A plain Restate service the workflow calls. The model call runs in a named `ctx.run` step with
bounded retries, so its answer is journaled: a crash or replay never pays for (or gets a different)
completion. The model is mocked; swapping in a real LLM or an agent framework only changes
`internal/mock_llm.py`.
"""

import restate

from internal import mock_llm

triage_agent = restate.Service("TriageAgent")


@triage_agent.handler()
async def propose(ctx: restate.Context, req: dict) -> dict:
    """req: line, variance, round, and the reviewer's note when they rejected the previous
    proposal. Returns {rationale, letter}: why to appeal, and the appeal letter."""
    return await ctx.run_typed(
        "llm: propose fix",
        mock_llm.propose,
        restate.RunOptions(max_attempts=3),  # paid API: don't retry forever
        line=req["line"],
        variance=req["variance"],
        round=req["round"],
        note=req.get("note"),
    )
