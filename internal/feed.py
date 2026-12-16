# Demo feed: stands in for the insurers' remittance files arriving. On its first start it sends one
# line of each kind in remittances.yaml, then the next kind (round-robin) every INTERVAL, numbering
# them line-1001, line-1002, ... In production, whatever receives the files (e.g. a message-queue
# subscription or webhook) starts the workflow the same way.
# Restate's cron pattern: a Virtual Object that schedules its next tick with a delayed send and
# keeps that invocation's id so `stop` can cancel it.
from datetime import timedelta

import restate

from claim_reconciliation import run
from internal import mocks

INTERVAL = timedelta(seconds=30)
FIRST_ID = 1001

feed = restate.VirtualObject("Feed")


async def send_lines(ctx: restate.ObjectContext, kinds: list) -> None:
    count = await ctx.get("count", type_hint=int) or 0
    recent = await ctx.get("lines", type_hint=list) or []
    for kind in kinds:
        line = {"id": f"line-{FIRST_ID + count}", **kind}
        ctx.workflow_send(run, key=line["id"], arg=line)
        recent.insert(0, line["id"])
        count += 1
    ctx.set("count", count)
    ctx.set("lines", recent[:25])


async def schedule_tick(ctx: restate.ObjectContext) -> None:
    handle = ctx.object_send(tick, key=ctx.key(), arg=None, send_delay=INTERVAL)
    ctx.set("next", await handle.invocation_id())


@feed.handler()
async def start(ctx: restate.ObjectContext) -> str:
    if await ctx.get("next", type_hint=str):
        return "already running"
    if await ctx.get("count", type_hint=int) is None:  # first start ever: one of each kind
        await send_lines(ctx, await ctx.run_typed("read lines", mocks.read, name="remittances.yaml"))
    await schedule_tick(ctx)
    return "started"


@feed.handler()
async def stop(ctx: restate.ObjectContext) -> str:
    next_tick = await ctx.get("next", type_hint=str)
    if not next_tick:
        return "not running"
    ctx.cancel_invocation(next_tick)
    ctx.clear("next")
    return "stopped"


@feed.handler()
async def tick(ctx: restate.ObjectContext) -> None:
    kinds = await ctx.run_typed("read lines", mocks.read, name="remittances.yaml")
    count = await ctx.get("count", type_hint=int) or 0
    await send_lines(ctx, [kinds[count % len(kinds)]])
    await schedule_tick(ctx)


@feed.handler("list", kind="shared")
async def list_lines(ctx: restate.ObjectSharedContext) -> list:
    """The 25 most recent lines, newest first (the UI's Recent lines tab)."""
    return await ctx.get("lines", type_hint=list) or []
