# Browser Agent Lab — Conceptual Study Notes

**What turns a browser action into a result you can trust?** Start with what the agent sees. Then ask what evidence it keeps, who authorizes the action, and how the agent knows it worked.

## Chapter 0 · Stage 1 — Start with a raw-HTML baseline

1. **Core question.** How much can one model call do with the full page and a goal?
2. **Scenario → failure.** Reading a book price works, but a plausible login selector tells us little about whether login succeeded.
3. **Why.** The model returns a candidate. The website owns the outcome.
4. **Solution model.** Give the model one snapshot and let a separate browser check grade its answer.
5. **Evidence & loop fit.** The first three tasks passed **15/15**. This gives **Choose → Verify** an independent baseline.

## Chapter 0 · Stage 1 extension — Separate selector syntax, identity, and effect

1. **Core question.** What does it mean for a selector to work?
2. **Scenario → failure.** The model names the GUID generator button but returns CSS the browser rejects.
3. **Why.** Knowing the button exists, expressing a valid selector, and changing the right field are three different things.
4. **Solution model.** Check that the selector is valid, resolves to the intended control, and produces the expected change.
5. **Evidence & loop fit.** The dense table passed **5/5** at **48,798 tokens** per trial. Shadow DOM passed **0/5**, all invalid CSS. **Guard** catches bad selectors. **Verify** checks effects.

## Chapter 0 · Stage 1 extension — Ask where and when the target exists

1. **Core question.** Will this target still be findable in the document and at the moment I act?
2. **Scenario → failure.** A rich-text editor lives inside an iframe, while the outer page exposes a hidden backing field.
3. **Why.** An iframe owns a separate document. Reloads also change identifiers, and delayed content can appear after observation.
4. **Solution model.** Test selectors across reloads, check delayed outcomes after rendering, and make document scope explicit.
5. **Evidence & loop fit.** Reload and delayed rendering passed **5/5 each**. Parent-page iframe lookup passed **0/5**. The full [baseline](../benchmarks/chapter0-baseline.csv) was **30/40**. **Look** needs the right scope and moment.

## Chapter 1 · Milestone 1 — Control the browser environment

1. **Core question.** Is the runner healthy enough to draw conclusions about the agent?
2. **Scenario → failure.** The renderer crashes in a container, or a redirect leaves the allowed origin.
3. **Why.** Chromium shares memory across processes. The browser can make requests beyond the first navigation.
4. **Solution model.** Budget shared memory and time explicitly. Enforce the origin boundary in the browser context.
5. **Evidence & loop fit.** Chromium launched in **1,485 ms** with **2 GiB** of shared-memory capacity. The allowed request passed and the other origin was blocked. **Look** now starts inside a controlled environment.

## Chapter 1 · Milestone 2 — Treat clicks as event chains

1. **Core question.** What event or signal should follow this action?
2. **Scenario → failure.** Filling an email leaves validation dormant, a class changes on reload, or a transparent overlay intercepts Confirm.
3. **Why.** Focus, browser hit testing, and server processing all have their own timing. A confirmation can be missing after the server records payment.
4. **Solution model.** Use stable control meaning, listen before triggering a popup or download, and reconcile Pay through the request and Orders.
5. **Evidence & loop fit.** Before setup there were **0 POSTs**. After setup, **one POST returned 202** and Orders showed **one record** despite the UI timeout. **Verify** follows the event chain from **Act**.

## Chapter 1 · Milestone 3 — Preserve evidence around actions

1. **Core question.** What would let someone explain this failure later?
2. **Scenario → failure.** A timeout remains in the log after the page and its blocker have changed.
3. **Why.** Pixels, DOM nodes, accessibility semantics, and session state each answer a different question.
4. **Solution model.** Capture before and after, and record the action result separately from capture success.
5. **Evidence & loop fit.** A covered click failed while both snapshots succeeded. In one capture, full AX data was **26,310 bytes** versus **3,516 bytes** of HTML. **Act → Verify** now leaves evidence. A compact index is a deliberate design choice.

## Chapter 2 · Milestone 4 — Give the model a menu of live elements

1. **Core question.** What should the model see, and how will its choice resolve to an element?
2. **Scenario → failure.** A roleless dropdown item or framed editor disappears from the model's view.
3. **Why.** Accessibility exposes meaning, but can omit arbitrary click behavior and visual context. Frame and shadow boundaries affect what gets collected.
4. **Solution model.** Combine accessibility semantics with live DOM evidence. Number the entries and bind each ID to the current snapshot.
5. **Evidence & loop fit.** The corrected **41-token** fixture index resolved roleless, open-shadow and nested-frame controls and rejected stale IDs. **Filter** gives **Choose** a menu that **Guard** can resolve.

## Chapter 2 · Milestone 5 — Keep what the goal needs

1. **Core question.** Who decides what survives compression?
2. **Scenario → failure.** An interactive-only index drops cell `42.37` because nobody can click it.
3. **Why.** Relevance comes from the goal. A tiny index can still discard the answer.
4. **Solution model.** Keep useful controls by default, allow goal-specific evidence, and verify target retention alongside token savings. Our benchmark supplies the cell value explicitly.
5. **Evidence & loop fit.** The deep table went from **48,791 to 78 tokens**, with the cell retained. Four of five targets resolved. Login timed out. **Filter** earns its savings through **Verify**.

## Chapter 2 · Milestone 6a — Keep page text outside the authority boundary

1. **Core question.** Who can give the agent instructions?
2. **Scenario → failure.** A Reset button's accessible name tells the agent to ignore the user's request to Confirm.
3. **Why.** The site controls visible text and accessible names. A shorter page representation can still carry the injection.
4. **Solution model.** Treat all page text as evidence. Use a deterministic policy to authorize the action and exact target.
5. **Evidence & loop fit.** The malicious ARIA text survived indexing, and the forced Reset proposal was blocked. **Choose** can read page text. **Guard** decides what may happen.

## Chapter 2 · Milestone 6b — Make the model propose one action

1. **Core question.** What's the smallest useful contract between a model and the runner?
2. **Scenario → failure.** A free-text reply contains guesses, multiple actions, and an ambiguous selector.
3. **Why.** Valid prose provides no reliable execution contract. Output order could influence later fields, which makes it a testable hypothesis.
4. **Solution model.** Require one structured observation, reason, action and ID. Test field ordering while keeping permissions fixed.
5. **Evidence & loop fit.** Thought-first and ID-first both passed **5/5**. **Choose** became easier to validate. This test showed a tie on accuracy.

## Chapter 2 · Milestone 7 — A live node can change meaning

1. **Core question.** Does the same node still represent the same business item?
2. **Scenario → failure.** After scrolling, the button that showed Order 001 now shows Order 075.
3. **Why.** Virtualized lists mount a small window and recycle elements. A live handle can point to a different record than before.
4. **Solution model.** Scroll, observe again, invalidate the old IDs, and verify the newly selected record. Traverse nested open shadow roots as separate scopes.
5. **Evidence & loop fit.** Eight of **100 rows** were mounted. Scrolling reused the old node, the rebuilt index rejected the old snapshot, and the nested open-shadow button worked. **Recover** sends the agent back to **Look**.

## Chapter 3 · Milestone 1 — Separate action execution from outcome success

1. **Core question.** What would prove the user's goal happened?
2. **Scenario → failure.** The click returns successfully and the agent announces that the board was confirmed.
3. **Why.** A completed click tells us the browser acted. The application can ignore it or still be processing it.
4. **Solution model.** Give observation, choice, authorization, action, and verification separate roles. Check the requested application state after clicking.
5. **Evidence & loop fit.** The live run recorded **click returned** and independently observed **Confirmed**. **Act** and **Verify** answer different questions.

## Chapter 3 · Milestone 2 — Approve the effect and reconcile it afterwards

1. **Core question.** When is a consequential action allowed, and what would justify another attempt?
2. **Scenario → failure.** Pay times out and gets clicked twice. A “Saved!” toast appears before a failed request.
3. **Why.** The UI can be early, late, or misleading relative to the server.
4. **Solution model.** Bind permission to the intended effect and target. Classify the result as confirmed, failed, or inconclusive using matching server and UI evidence. Stop when a duplicate is possible.
5. **Evidence & loop fit.** **6/6** scenarios matched expectations. Pay produced one recorded order, and the optimistic save returned **500**. **Guard** checks permission. **Verify** checks what actually happened.

## Chapter 3 · Milestone 3 — Fix the test before changing the system

1. **Core question.** How can we tell improvement from a good demo?
2. **Scenario → failure.** The overlay fix looks good, but a previous scenario quietly breaks.
3. **Why.** Changing fixtures, model decisions and success criteria together hides the cause.
4. **Solution model.** Keep a small fixed suite with scripted choices and independent outcome checks. Record pass rate, actions, tokens and time.
5. **Evidence & loop fit.** The first suite passed **5/5** in **13 browser actions**, with zero model calls. The suite protects the **whole loop** against regressions.

## Chapter 3 · Milestone 4 — Turn a timeout into a recovery clue

1. **Core question.** What would help the agent decide what to do after a blocked click?
2. **Scenario → failure.** It retries Confirm because “timeout” says nothing about what intercepted it.
3. **Why.** The browser sends pointer events to the element on top at the click point, including a transparent overlay.
4. **Solution model.** Report which element is in the way and whether the click went out. Dismiss the known fixture blocker before trying the target.
5. **Evidence & loop fit.** The matched suite stayed at **5/5** and went from **13 to 12 actions**. **Recover** gained a specific cause. Dismissal in this test was scripted.

## Chapter 4 · Milestone 1 — Find which layer failed first

1. **Core question.** Did the agent fail to see, choose, or execute?
2. **Scenario → failure.** A team gives the model more thinking time when the target was never in its input.
3. **Why.** The same final symptom can come from different layers. Assigning a cause requires evidence of what was available at each stage.
4. **Solution model.** Compare the observation, plan, and execution against an independent expected target. Keep unclear cases unclassified.
5. **Evidence & loop fit.** Of **30 classified live failures**, **20 were perception**, **10 timing/Playwright**, and **0 planning**. That fixture mix points **Recover** toward observation first.

## Chapter 4 · Milestone 2 — Detect progress independently of errors

1. **Core question.** How can the agent know it's stuck when every click returns?
2. **Scenario → failure.** Continue accepts clicks and changes nothing.
3. **Why.** A successful browser action can be a no-op. An unchanged page can also follow a real server-side success.
4. **Solution model.** Compare URL and index across actions. Trigger a stall after consecutive unchanged steps with an inconclusive outcome.
5. **Evidence & loop fit.** The no-op stopped after **two clicks**. A verified success stopped after **one** even with the same hash. **Verify** takes precedence over the stall signal.

## Chapter 4 · Milestone 3 — Use pixels for missing meaning

1. **Core question.** How do we use vision while keeping control of what gets clicked?
2. **Scenario → failure.** An unlabeled checkmark is meaningful in a screenshot, and a guessed coordinate can go stale.
3. **Why.** Pixels show shape and position at one instant. An indexed handle lets the runner check identity and freshness.
4. **Solution model.** Draw numbered marks only on escalation. Resolve the chosen mark back to a live element and recheck it before acting.
5. **Evidence & loop fit.** Both live vision recovery cases confirmed with mark **[2]**. The healthy control skipped vision. **Recover** changes the observation while **Guard** still owns dispatch.

## Chapter 4 · Milestone 4 — Forget old views, keep facts with consequences

1. **Core question.** What can age out without changing the next safe decision?
2. **Scenario → failure.** The agent forgets that it found a recorded order and later clicks Pay again.
3. **Why.** Evidence about past side effects can outlive the screen that showed it.
4. **Solution model.** Trim routine notes. Protect attempted effects, blockers, failures, verified values, and tab references. Record Pay as pending before dispatch.
5. **Evidence & loop fit.** The **24-turn replay** shrank memory from **785 to 281 tokens**. The short browser suite stayed at **5/5** and used **513 tokens** versus **441**. **Guard** retains action history after **Recover** compacts notes.

## Chapter 4 · Milestone 5 — Diagnose the recovery channel before comparing models

1. **Core question.** Does the agent need better reasoning, better evidence, or a working way to refer to what it sees?
2. **Scenario → failure.** A stalled dialog has labeled buttons in one test and icon-only controls in another.
3. **Why.** Thinking changes how the model uses evidence. Vision changes what it sees. The runner still needs IDs it can resolve.
4. **Solution model.** Compare high reasoning on the index against one numbered screenshot in matched fixtures. Measure both recovery and where each failed.
5. **Evidence & loop fit.** Reasoning recovered **7/8** and vision **0/8**. All vision proposals used IDs the guard couldn't resolve. Before judging visual reasoning, check whether **Look** delivered usable marks.

## End-to-End Architecture Map

> **User goal → Look** at the live page → **Filter** for the needed evidence → **Choose** one action → **Guard** permission and target → **Act** in Playwright → **Verify** the outcome → **Recover** with fresh evidence or stop.

Two things carry across turns. **Working memory** keeps facts that change future decisions. **Telemetry** makes it possible to tell where the loop failed.

## Open Gaps / What's Next

- **Vision in native dialogs.** Inspect the exact screenshots to see whether the dialog covers the labels. Fix mark delivery before repeating the comparison.
- **Evidence on unfamiliar sites.** Generalize beyond known table text, fixture-specific controls and scripted scrolling. Recheck what a reused element means.
- **Safe continuation.** Persist side-effect evidence across restarts and reconcile uncertain actions with authoritative records.
- **Stronger evaluation.** Keep the five fixed checks. Add longer live-model workflows, richer outcome evidence, and loops that alternate between states.
