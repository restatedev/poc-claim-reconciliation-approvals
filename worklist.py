"""Worklist: the open cases in one queue, keyed by queue name (the demo has one: "review").

Handlers can't query across workflows (Restate's SQL introspection can, but it is an admin
tool), so this Virtual Object is the index the UI lists. It
replaces the separate task database next to the current orchestrator. Workflows add and remove
their own case with one-way sends (never waiting on the object, so no lock cycles); `add` and
`remove` run one at a time per queue, `list` is a shared handler that reads without queueing.
"""

import restate

worklist = restate.VirtualObject("Worklist")


@worklist.handler()
async def add(ctx: restate.ObjectContext, case_id: str) -> None:
    cases = await ctx.get("cases", type_hint=list) or []
    if case_id not in cases:
        ctx.set("cases", sorted(cases + [case_id]))


@worklist.handler()
async def remove(ctx: restate.ObjectContext, case_id: str) -> None:
    cases = await ctx.get("cases", type_hint=list) or []
    if case_id in cases:
        ctx.set("cases", [c for c in cases if c != case_id])


@worklist.handler("list", kind="shared")
async def list_cases(ctx: restate.ObjectSharedContext) -> list:
    return await ctx.get("cases", type_hint=list) or []
