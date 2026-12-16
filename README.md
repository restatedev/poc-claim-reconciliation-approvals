# Claim payment reconciliation with human approval, on Restate

Each payment line an insurer sends back (a *remittance line*) runs as one durable
[Restate](https://restate.dev) workflow:

```mermaid
flowchart TD
    A(["Remittance line arrives"]) --> B{"Paid matches<br/>contracted?"}
    B -- yes --> L1["Post to ledger"] --> C1(["Closed: auto posted"])
    B -- no --> D["Agent drafts an appeal<br/>(LLM, mocked)"]
    D --> E{{"Wait for a reviewer<br/>(durable promise)"}}
    E -. "SLA timer fires" .-> X["Flag as escalated,<br/>keep waiting"] -.-> E
    E -- "reject + note" --> D
    E -- approve --> F["Submit appeal to the insurer<br/>(idempotency key)"]
    F --> G{{"Wait for the insurer's answer<br/>(durable promise)"}}
    G --> L2["Post to ledger"] --> C2(["Closed: recovered"])
```

Every wait (the reviewer, the SLA timer, an insurer that takes weeks) is a durable promise or
timer. The case holds no compute while it waits, and survives crashes and restarts. If the service
dies mid-way, Restate replays the case's journal and carries on from the last finished step:
nothing is posted, drafted, submitted or decided twice. The worklist UI reads and acts on the
workflows directly. There is no separate task database.

## Run it

Needs Docker.

```bash
docker compose up -d --build
```

- Worklist UI: http://localhost:3000
- Restate UI: http://localhost:9070 (invocations, journals, state)

A demo feed starts one line of each kind right away (`line-1001` to `line-1005`), then another
every 30 seconds. Most lines match and close on their own; about 2 in 5 need review.

```bash
docker compose down        # stop; this also wipes all state
```

## Demo script

1. **Most lines close on their own.** In the UI, *Recent lines* shows the matched lines as
   `closed · auto posted`. Open one in the Restate UI to see its short journal.
2. **Review.** *To review* lists the mismatches. Open `line-1004` and read the agent's appeal.
   **Journal in the Restate UI ↗** shows the same case as a journal: every step, the pending
   decision promise, and the SLA timer counting down. This is the audit trail.
3. **Reject with a note.** Type a note and click **Reject**. The agent drafts round 2, quoting the
   note. The first draft isn't redone or paid for again: its LLM call is in the journal.
4. **Two reviewers at once.** Send two approvals for the same case at the same moment (use the
   round shown in the UI):
   ```bash
   for who in alice bob; do
     curl -s localhost:8080/ClaimReconciliation/line-1009/approve --json "{\"round\":1,\"by\":\"$who\"}" &
   done; wait
   ```
   One gets `"accepted": true`; the other gets "already decided". The decision is a durable promise
   and can only resolve once. (A slower second click, e.g. from another browser tab, is refused
   too: the case has already moved on.)
5. **Nobody acts.** Leave a case alone for 45 seconds: the SLA timer fires and the case is flagged
   `escalated`. It keeps waiting for a decision.
6. **Crash while waiting.**
   ```bash
   docker compose stop service
   ```
   Click **Approve** on a case waiting for review (not a `payer-c` one, see 7). The UI says Restate has accepted the click and is holding it.
   ```bash
   docker compose start service
   ```
   The approval applies, the appeal is submitted, and about 20 seconds later the insurer pays
   and the case closes `recovered`. Timers that came due during the outage fire on restart.
7. **An insurer that never answers.** `payer-c` never answers appeals (`line-1005`, `line-1010`,
   ...). After approval the case sits in `awaiting insurer`, costing nothing, for as long as it
   takes. Answer for the insurer by hand:
   ```bash
   curl -s localhost:8080/ClaimReconciliation/line-1005/insurer_decision --json '{"paid":850}'
   ```

Pause or resume the feed:

```bash
curl -s -X POST localhost:8080/Feed/main/stop
curl -s -X POST localhost:8080/Feed/main/start
```

## The code

The Restate code is at the top level. Everything under `internal/` is mocks and demo tooling.

| File | What it is |
|---|---|
| `claim_reconciliation.py` | The `ClaimReconciliation` **Workflow**, one per line. `run` is the flow above. `approve` / `reject` / `insurer_decision` are shared handlers that resolve the durable promises `run` waits on. `status` is what the UI reads. |
| `triage_agent.py` | `TriageAgent` **Service**: the LLM call in a journaled `ctx.run` step with bounded retries. This is where a real model or agent framework would plug in. |
| `worklist.py` | `Worklist` **Virtual Object**: the list of open cases the UI shows. The workflow adds and removes itself with one-way messages. |
| `app.py` | Entry point. |
| `internal/feed.py` | Demo feed: a Virtual Object that reschedules itself (Restate's cron pattern) and starts a new line every 30 seconds. |
| `internal/clearinghouse.py` | Mock insurer: accepts an appeal (deduplicated by idempotency key) and calls back later with a delayed message. |
| `internal/mock_llm.py`, `internal/mocks.py` | Mock LLM answers, ledger, appeal submission. |
| `internal/mockdata/*.yaml` | Demo data: the kinds of line, canned agent answers, insurer behaviour. Mounted into the containers and re-read live, so you can change the demo without rebuilding. |
| `internal/ui/` | The worklist page, plus a small server that passes requests through to Restate. |

## Demo timings

Timings are shortened so the demo moves. Production values are in comments next to each constant.

| Setting | Demo | Production (e.g.) |
|---|---|---|
| Review SLA (`REVIEW_SLA` in `claim_reconciliation.py`) | 45 s | 2 days |
| Insurer answer (`answer_after_seconds` in `insurer.yaml`) | 20 s | weeks |
| Feed interval (`INTERVAL` in `internal/feed.py`) | 30 s | as remittance files arrive |

Built with the Restate Python SDK 1.6.0 and Restate server 1.8.1.
