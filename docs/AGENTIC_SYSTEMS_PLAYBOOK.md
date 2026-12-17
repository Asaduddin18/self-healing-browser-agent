# Agentic Systems Playbook

## Opening — The Physics of Any Agentic System

A **token** is a small piece of input or output, such as a word fragment. A language model predicts the next token, adds it to the sequence, and repeats. It is **stateless across independent calls**, meaning a new call has no automatic memory of your previous workflow. Its **context window** is the finite text and other inputs it can work with during a call. Think of it as the model's per-call RAM. Your application has to carry forward any facts the next call needs.

Instructions and outside content both influence the same prediction process. Message roles help the model distinguish them, but there is no native wall that prevents outside text from steering a prediction. The **harness** is the surrounding program that holds state, grants tools, and verifies results. It serves as the agent's operating system.

**Naive Builder →** Give the model a goal and let its reply drive the tools.
**What Breaks →** A plausible reply can produce an unauthorized action or a false success.

**Systems Builder → The Model proposes → The Harness authorizes & executes → The Verifier proves truth.** The verifier checks independent evidence and reports uncertainty when the outcome cannot be established.

| Loop | Question the system must answer | Output of this step |
|---|---|---|
| **Look** | What can I see about the world right now? | A fresh observation |
| **Filter** | Which facts could change the next decision? | A small, relevant view with source references |
| **Choose** | What's the next useful move? | A proposal or a stop |
| **Guard** | Is it allowed, and does it still refer to the intended thing? | A verified target and permission |
| **Act** | What operation did we attempt? | A record of the attempt |
| **Verify** | What evidence proves the goal happened? | Confirmed, Failed, or Inconclusive |
| **Recover** | Can I get better evidence, safely try again, or stop? | A bounded next step or handoff |

A **handle** is a reference the harness can turn back into a real object, such as an order, a file, or a table. The next five Acts give you one decision to make at each step of the Day-1 checklist. Act II previews the guard on a fresh choice. Act III asks who can authorize repeating that choice under uncertainty. Act IV keeps the truth that those decisions depend on.

The tracked baseline matches the measured fields in the original results, with **30/40** trials passing. The scenarios outside the browser are design applications.

### Cost & Latency Economics

In one live board turn, the model call took **2,966.243 ms** and the provider reported **459 input tokens**. Local observation took **31.675 ms**, and action execution took **67.141 ms**. In a separate large-table run, building and counting the index took **323.476 ms**. Start by reducing unnecessary model round-trips. A round-trip is one request to the model and its reply. Use ordinary code for known checks and group independent reads when the next decision doesn't depend on their order.

- **Route by difficulty.** Model routing means choosing a model based on the needs of a step. A cascade starts with a fast, low-cost model and calls a more capable model when an explicit trigger justifies the extra wait. Use fast selection for routine steps, deeper reasoning for hard or high-stakes choices, and vision when a stalled step lacks visual evidence. Keep permission and verification requirements the same across routes.
- **Keep the lead-in stable.** Prefix-stable prompt design means putting the same instructions, policy, and tool descriptions first in the request, with changing observations and user-specific state later. Prompt caching lets a provider reuse prior work on an identical beginning of the request. A key-value (KV) cache stores intermediate calculations that the model can reuse while reading context. Stable prefixes can improve reuse when provider rules allow it. Measure cache reuse separately. Compare model calls, provider tokens, and total time per confirmed outcome so fallbacks and failed attempts count toward the cost.

## Act I — Start With Outcome & Blast Radius
### 1. Universal Law & Day-1 Trigger

**Universal Law — Define the desired state and its independent proof before picking a tool.**\
**Day-1 Trigger — When the goal is phrased as a tool call, ask what the user needs to be true after it returns.**

### 2. Naive vs. Systems Contrast

**Naive Builder →** A successful tool response means the job is done.\
**What Breaks →** The tool can report that it ran while the outside system ignores the action, completes it later, or changes something else.\
**Systems Builder →** Write the success check first. Set the **blast radius**, meaning how much damage one wrong action could cause. Separate reads, reversible edits, and irreversible actions, which are changes the system cannot reliably undo. Require stronger evidence and tighter permissions as consequences grow.

### 3. Worked Proof From Our Build

**Worked Proof #1 — Browser.** The board run recorded that the click returned and independently verified that the board was confirmed. The lab also blocked three unapproved actions: Pay, Delete, and Submit.

### 4. Cross-Stack Translation Table

| Coding Agent | API/Ops Agent | Data/SQL Agent |
|---|---|---|
| Define the behavior change and a test that proves it. Treat editing a draft and merging shared code as separate permissions. | Define the desired service state and verify it from the service. Limit which environments the agent may change. | Define the correct rows and totals before querying. Separate read access from permission to change records. |

### 5. Trade-Off & When NOT to Over-Engineer

A reversible draft can use a simple check and human review. Build stronger proof and approval for money movement, deletion, and shared deployments, where undoing a mistake can be costly or impossible.

## Act II — Seeing Without Drowning & Acting Without Authority
### 1. Universal Law & Day-1 Trigger

**Universal Law — Give the model useful evidence and short-lived references, then resolve and authorize its choice in the harness.**\
**Day-1 Trigger — When you see a giant prompt or a tool accepting arbitrary targets, specify what the model needs to see and what its references may point to.**

### 2. Naive vs. Systems Contrast

**Naive Builder →** Send the entire environment and execute the target the model names.\
**What Breaks →** The useful fact can drown in noise. A smaller view can drop that fact entirely, and a page label can try to redirect the model's actions.\
**Systems Builder →** Use **context compression**, meaning keeping the useful parts of the input in a smaller view. Test that the answer survives and that the handle resolves to the intended, current object. Use **privilege separation**, meaning the part that reads outside content can suggest actions while a separate trusted part decides what is allowed. A well-formed suggestion still goes through Guard.

### 3. Worked Proof From Our Build

**Worked Proof #1 — Browser.** The same-load table prompt shrank from **48,791 to 78 tokens** and retained `42.37`, a value the fixture supplied up front, so discovery was untested. Four of five targets resolved, and Demo Login timed out before indexing. In a separate check, the misleading Reset label survived filtering, but Confirm-only permissions blocked a scripted Reset proposal.

### 4. Cross-Stack Translation Table

| Coding Agent | API/Ops Agent | Data/SQL Agent |
|---|---|---|
| Show the relevant files and callers. Resolve a chosen path in the current checkout and check that editing it is allowed. | Present permitted operations and known resource IDs. Resolve each ID inside the caller's account before dispatch. | Show relevant tables, units, and joins. Resolve requested fields against the user's permitted data. |

### 5. Trade-Off & When NOT to Over-Engineer

On the table fixture, building and counting the index took **323.476 ms**, versus **14.937 ms** for the raw view. The benchmark made no model call, so it measured input savings without measuring end-to-end speedups. For a small, useful input, start with the full view and a narrow tool contract. Add compression when it pays for itself and retains the evidence you need.

## Act III — The Gap Between “Dispatched” and “Succeeded”
### 1. Universal Law & Day-1 Trigger

**Universal Law — A timeout leaves permission to repeat undecided until the system checks what actually happened.**\
**Day-1 Trigger — Ask what you'll do if the service accepts the write and the response never reaches you.**

### 2. Naive vs. Systems Contrast

**Naive Builder →** Retry a timed-out write and trust a green success message.\
**What Breaks →** The first write may already exist, and the interface can show success before the service finishes.\
**Systems Builder →** Start with an approved operation and record it as pending before sending it. **Reconciliation** means checking the system's own records to settle what happened. **Idempotency** means repeating the same operation has the same intended effect as doing it once. An **idempotency key** is a stable label a service can use to recognize repeat requests for that operation. Read back the authoritative state and classify it as **Confirmed**, **Failed**, or **Inconclusive**. Allow another attempt only under the permission rules and with known safe repeat behavior. Otherwise stop and escalate.

### 3. Worked Proof From Our Build

**Worked Proof #1 — Browser.** Pay sent **one request** and received **HTTP 202**, meaning the service accepted it for processing. The UI confirmation timed out, but Orders showed **one recorded order**, so the runner stopped. In a separate check, “Saved!” appeared before the matching request returned **HTTP 500 after 408.941 ms**, and verification marked it Failed.

### 4. Cross-Stack Translation Table

| Coding Agent | API/Ops Agent | Data/SQL Agent |
|---|---|---|
| When creating a pull request times out, look up the request for that branch before creating another. Verify the intended revision is attached. | Look up a refund or service change by its stable operation key. Reuse that key only where the service guarantees safe repeats. | After an interrupted write, read back the keyed rows and confirm the expected changes before repeating the transaction. |

### 5. Trade-Off & When NOT to Over-Engineer

A repeatable read can use bounded retries. A consequential write justifies an extra lookup and possibly a handoff. Our Orders lookup is fixture-specific. The lab has an in-process record of attempted effects, and it does not implement service-enforced deduplication across restarts.

#### Human Escalation & Resume Contract

- **Pause for review** when a high-impact action requires approval, a write stays Inconclusive after checking the service's records, or sign-in or a human-verification challenge blocks progress.
- **Package the decision** with the current goal, pending operation key and status, exact blocker, and latest evidence.
- **Save a checkpoint** with the last verified step and the specific approval, sign-in, or investigation needed from the human.
- **Resume from that checkpoint.** Refresh state, check pending effects, and validate approval for the exact next action before dispatch. Keep completed work and its proof.

## Act IV — Staying Alive Over 20 Turns
### 1. Universal Law & Day-1 Trigger

**Universal Law — Refresh observations as the world changes and protect facts that affect future actions.**\
**Day-1 Trigger — Picture the twentieth turn: what could have changed, what would count as a stall, and what would be dangerous to forget?**

### 2. Naive vs. Systems Contrast

**Naive Builder →** Keep using yesterday's reference, retry when there is no error, and summarize all history together.\
**What Breaks →** The same reference can now point to a different item. A successful tool call can leave the relevant state unchanged. A short summary may omit a pending write.\
**Systems Builder →** Reobserve after meaningful changes. A **state hash** is a short fingerprint of chosen observations that makes two views easy to compare. Use it to detect repeated unchanged state with an inconclusive result. A **stall** is a stretch where the agent keeps acting without visible progress. Escalate to a more expensive observation when a stall or a known evidence gap warrants it. **Compaction** means shrinking old working notes while keeping the facts later turns still need. Protect pending and confirmed effects, verified values, and unresolved blockers separately from routine notes.

### 3. Worked Proof From Our Build

**Worked Proof #1 — Browser.** Scrolling reused a reference for `Order 001` as `Order 075`, and the no-op test stopped after **two** unchanged clicks. A **24-turn** synthetic replay cut memory from **785 to 281 tokens** while keeping pending and confirmed effects. The healthy vision control made no escalation, and the stall and missing-evidence cases each escalated.

### 4. Cross-Stack Translation Table

| Coding Agent | API/Ops Agent | Data/SQL Agent |
|---|---|---|
| Refresh file references after edits. Detect repeated identical test failures and retain changed files, failures, and opened pull requests. | Refresh service state after changes. Preserve operation keys, confirmed effects, and unknown writes across retries. | Refresh the data definition or version when it moves. Keep verified units, active filters, and any outstanding writes. |

### 5. Trade-Off & When NOT to Over-Engineer

A fingerprint only covers the state you sampled. A hidden server-side effect may occur while it stays unchanged. The short browser suite stayed at **5/5** and went from **441 to 513 context tokens** after adding memory. On a short read-only task, keep a small history. For long or consequential tasks, protect critical facts and make them durable if the workflow can resume after a crash.

## Act V — Auditing Which Layer Broke Before Tuning
### 1. Universal Law & Day-1 Trigger

**Universal Law — Find the first broken handoff before changing the model or prompt.**\
**Day-1 Trigger — When an evaluation score drops, trace one failed run from the actual input to the first point where it could no longer succeed.**

### 2. Naive vs. Systems Contrast

**Naive Builder →** Call every failure a model failure and change the prompt.\
**What Breaks →** The required fact may be missing, the environment may block the action, or the system may fail to translate a sound proposal into a usable tool request.\
**Systems Builder →** Distinguish **perception** (what the agent could see), **environment** (what the outside system allowed or was ready to do), **reasoning** (the choice made from available evidence), and **plumbing** (whether the observation and action reached the right places in usable form). **Observability** means keeping enough evidence to tell what happened inside a system after the fact. Save the exact input, proposal, resolution result, and outcome. Run a known correct proposal through the same path before tuning the model.

### 3. Worked Proof From Our Build

**Worked Proof #1 — Browser.** Of **30 classified failures** in the live audit, **20** were perception, **10** were timing or browser execution, and **0** were planning in that selected test mix. In the modal experiment, high reasoning recovered **7/8**, and numbered vision recovered **0/8**, with all eight visual choices blocked during reference resolution. The log omitted the exact image, returned number, and map from numbers to targets, so it could not establish why the IDs failed.

### 4. Cross-Stack Translation Table

| Coding Agent | API/Ops Agent | Data/SQL Agent |
|---|---|---|
| Check whether the model saw the changed interface, proposed a viable edit, and tested the intended checkout. | Compare the returned operation with what was dispatched. Check account and permissions before judging the plan. | Compare the supplied schema, proposed query, and database that received it. Run a known correct query through the same path. |

### 5. Trade-Off & When NOT to Over-Engineer

Start with one replayable failure and the smallest trace that distinguishes its layers. Add richer capture when cases stay ambiguous. The modal test changed both the input view and the reasoning setting. Repair and verify the image-to-target path, then change one variable at a time to compare capability.

## Finale — Muscle-Memory Drills & Operational Lookup

**Naive Builder →** Start with a model and a tool list. **What Breaks →** Nobody can explain how the system proves an outcome or recovers from an uncertain action. **Systems Builder →** Answer the same five questions for every new agent.

### 1. The 5-Step Tackle Framework — 1-Minute Whiteboard Checklist

1. **Outcome & Blast Radius.** What exact state must be true, what independent evidence proves it, and how much can one bad action change?
2. **Observation & Handle Contract.** What does the model need to see, and how will the harness resolve its choice to the same current object?
3. **Authority Boundary.** Who grants permission, and which rules does Guard enforce before the first action or a retry?
4. **Truth & Consequence-Preserving Memory.** How do we verify the effect, handle uncertainty, and preserve the facts that future turns need?
5. **Layer Audit & Plumbing Check.** What can we inspect to locate the first failure, and can a known correct proposal reach the intended tool and outcome?

### 2. Two 60-Second Non-Browser Whiteboard Walkthroughs

| Step | Autonomous Customer-Refund Agent | Multi-Repo Code-Migration Agent |
|---|---|---|
| **1. Outcome & Blast Radius** | Refund the authorized amount once to the intended customer. Verify the amount, currency, status, and payment record. Limit automated refunds to policy-approved cases. | Migrate the approved repositories to the new interface with agreed checks passing. Produce reviewable changes. Treat merging or deployment as a separate grant. |
| **2. Observation & Handle Contract** | Show verified order and payment records, prior refunds, and the trusted eligibility policy. Resolve the proposed payment reference within the customer's account. | Show the dependency map, affected code, and relevant tests. Resolve each change against a specific repository, base revision, and file or symbol. |
| **3. Authority Boundary** | Enforce account, payment, amount, and eligibility rules before a write. Customer text may explain the request while policy grants permission. | Restrict repositories and branches, block changes outside approved scope, and leave protected merges behind review. |
| **4. Truth & Memory** | Record pending before dispatch. Verify via the authoritative refund record. Retain the operation key and stop for review if the result stays uncertain. | Check that the expected changes and revisions exist and that cross-repo checks pass. Retain completed repositories, pending pull requests, and blockers so resuming avoids duplicate work. |
| **5. Audit & Plumbing** | Replay a known eligible proposal and a simulated timeout. Inspect the policy decision, submitted operation, and refund lookup to locate the failure. | Replay one known change on a fixed checkout. Inspect the observed dependency, proposed edit, resolved file, and test run before increasing model effort. |

### 3. Rapid-Fire Interview Q&As

**“Tell me about a time your eval or benchmark misled you.”**

> High reasoning recovered **7/8** on our dialog test and numbered vision recovered **0/8**, so the score looked like a model comparison. All eight vision attempts were blocked when the runner tried to resolve the selected number to a live target. I'd first capture the exact image, returned number, and lookup table, then pass a known valid choice through that path before comparing models.

**“How do you handle a timed-out write or payment in an agent?”**

> I record the operation as pending before dispatch and check the service's own records if confirmation times out. In our Pay fixture, **HTTP 202** showed acceptance and Orders confirmed one recorded order, so the runner stopped. If the outcome stays uncertain, I pause unless policy allows a retry and the service guarantees safe repeats under the same idempotency key.

**“Why isn't strict JSON Schema / Structured Outputs enough for agent safety?”**

> A strict output schema makes the model's reply follow a defined shape. In our test, Reset could fit the same action and target fields as Confirm, but the runner blocked the scripted Reset proposal. I use privilege separation so trusted policy authorizes the exact action and target after the reply is parsed.

### 4. Universal Debug Matrix

| Symptom | Suspected layer | First artifact to inspect | Fix |
|---|---|---|---|
| Correct answer or target never becomes a candidate | Perception | Exact model input alongside the source observation | Repair what the model sees and test that the required evidence survives filtering. |
| Correct choice is blocked or state changes before execution | Environment | Before/after state and the tool's response | Wait for the specific ready state, refresh the target, and check whether a repeat is safe. |
| Evidence is present and the target resolves, but the model chooses the wrong move | Reasoning | Exact input, proposal, and independently expected decision | Pass a known correct proposal through the same path, then test a focused model or prompt change. |
| Proposal is valid but points nowhere or goes to the wrong account | Plumbing | Proposal, handle map, and dispatched request | Validate the reference and destination together. Block invalid mappings before acting. |
| A write timed out or a success message conflicts with the record | Plumbing / Environment | Operation key and authoritative read-back | Reconcile. Preserve Inconclusive and block unsafe repeats while evidence is missing. |
| The agent repeats actions without achieving its goal | Environment / Plumbing | Recent actions, state fingerprints, and independent outcome evidence | Stop the loop, check for hidden effects, and escalate only if a new observation could help. |

### Evidence Index

- **Baseline and observation** — [Tracked baseline](../benchmarks/chapter0-baseline.csv), original `../results.csv`, and early `../outputs/chapter1.jsonl` (`indexer_benchmark`, `dom_security`, `pay_confirmation`, `virtual_scroll`).
- **Live turn and verification** — `outputs/chapter1.jsonl` (`raw_observe` through `raw_verify`, plus `evidence_case)) and `outputs/mini-eval.jsonl` for the fixed suite.
- **Memory, stalls, and audit** — `outputs/memory-lab.jsonl`, `outputs/stall-lab.jsonl`, `outputs/vision-lab.jsonl`, `outputs/error-audit.jsonl`, and `outputs/modal-lab.jsonl` (`modal_comparison`, `modal_recovery`).
