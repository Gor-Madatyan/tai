_Archived proposal (13.12). Steps 1–6 are not built; the open items are tracked in [../handoff.md](../handoff.md)._

# Making the harness deterministic and removing retries

Implementation plan · 13 December 2026 · working tree on `speaking-model` above `2b4fe0c`

**Start with the plan fields and the state transitions.** Drafts and revisions accounted for 17 of the 20 retries across five smoke runs. More importantly, a reply can pass every check and still change the wrong issue, cite an unrelated fact as a price, or leave a required section undelivered. Fix those paths before removing the retry loops.

This is a proposal. The current [turn layer](../turn-layer.md) still retries. The evidence below comes from the saved runs, the local source, 27 passing offline tests and additional fake-provider probes. No new model calls were made.

**Status, 13.12.2026.** The six P0 reproductions and the P1 lint case below are fixed in the working tree, each with a regression test (37 offline tests; 40 with the typed plan fields). The fixes are in the table's last column. From step 3, the plan fields are typed (proposals A, C, D) and labelled assumptions are allowed (E): see the [handoff](1312-fixes.md#typed-plan-fields-and-labelled-assumptions-1312). From step 2, a roster records the contract it was made for and an older one is refused (B, code side); `brief.md` is rendered within 500 words (step 5). The rest of steps 1–6 of the [implementation order](#implementation-order) is still open, and the turn layer still retries. Replaying the five saved runs: none would have failed or been rejected under the new rules. 18 plan-phase status changes to earlier issues (A 5, P01 8, P02 5) would have been kept as notes, and the answers to the final question in sample A would have left I19, I20 and I21 `open` instead of `answered` after the critic's final review.

[Evidence](#evidence-from-the-five-runs) · [Reproductions](#risks-reproduced-offline) · [Build sequence](#implementation-order) · [Cost](#cost-and-latency-priorities) · [A–G review](#disposition-of-the-existing-proposals) · [Release checks](#release-checklist)

## What success means

1. **One submission per decision.** A creator request, a scheduled turn and a routing decision each get at most one application-issued POST. No HTTP resend, format repair, larger-budget retry, second model or automatic run restart. A failed submission still counts. OpenRouter's internal behavior is outside this guarantee.
2. **Deterministic execution.** Given the same pack, roster, input, policy and recorded replies, changing network completion order must produce the same accepted events, issue IDs, evidence, label and substantive files. Fresh model judgments can vary. Test their stability separately.
3. **Complete or explicitly failed.** A successful run meets all required coverage, grounding and output checks. A failure leaves a private diagnostic trace and preserves the previous deliverable. An unavailable market price and a crashed planner are different outcomes.
4. **Lower cost per usable judgment.** Count rejected work, failed runs, routing and bootstrap. A cheaper run that omits the difficult cases fails the quality test.

Keep the [agreed design](1312-design.md#decisions) including OpenRouter only, a generic engine with pack-owned domain rules, fixed experts, creator order, chair moderation, expert isolation, append-only pools with all documents, critic review, code-derived labels and no resume. Keep the existing screen and final-answer concurrency exceptions. Preserve the labelled-number rule, data confidentiality and no supplier contact. Never edit a generated result to make it pass.

## Evidence from the five runs

The baseline is `outputs/dev/newfmt-1312/<input_id>/trace/state.json` with the adjacent deliverables. It uses the same stale smoke roster throughout. The raw files are private and gitignored. For the timeline see the [handoff](1312-runs.md#smoke-run-of-the-new-format-1312).

| Input | Verdict | Turns | Extra attempts | Prompt tokens less cache reads | Completion tokens | Brief words |
|---|---|---:|---:|---:|---:|---:|
| IDEA-C | not_valid | 6 | 1 | 179,660 | 14,050 | 436 |
| P01 | valid_with_changes | 60 | 6 | 914,596 | 113,991 | 1,111 |
| P02 | valid_with_changes | 56 | 4 | 981,737 | 98,898 | 1,078 |
| IDEA-A | valid_with_changes | 63 | 5 | 1,625,478 | 100,945 | 1,279 |
| IDEA-B | valid_with_changes | 58 | 4 | 561,643 | 96,970 | 1,328 |
| **Total** | | **243** | **20** | **4,263,114** | **424,854** | |

224 turns succeeded first time, 18 took two attempts and one took three. All five runs needed another attempt somewhere. Reusing the accepted replies alone would hide this dependency. Eliminating the 20 extra attempts from the same schedule would remove 7.6% of 263 chat attempts. That is a call-count comparison only. Usage is summed per turn, so the actual retry cost and latency cannot be isolated. HTTP attempts, nine routing decisions and the original bootstrap are outside that count.

### Where prevention pays

Each row counts a rejected attempt once. An attempt with several errors counts under the first matching row.

| Failure | Count | Mechanism to remove it |
|---|---:|---|
| Word cap, alone or combined with another error | 9 | Seven involve packaging claims, one the pack form and one a quality check. Separate claim, condition and evidence. Give the form a short controlled name. |
| Non-fact competitor references without a length error | 5 | Give the planner only eligible price references and a separate way to report a gap. A sixth instance overlaps length at A t058. |
| IDs or verdict words without a length error | 3 | Put references and conditions in typed fields. P01 t039 traded a verdict word for an ID on its second attempt. |
| C t003, P01 t002, P02 t019 | 3 | Remove updates to nonexistent issues, expose only existing citations to the chair, and separate known values from missing values in the schema. |

**16 of 33 draft or revision turns needed a retry.** Start there. Tightening all prose rules globally would affect many unrelated steps.

Even a 99% success rate per required call gives only about a 55% chance of finishing 60 independent calls without a failure (`0.99^60`). This illustration assumes identical, independent risks. Real failures cluster by field and provider. Measure completion per run and reduce how often a required decision depends on perfect free-form prose.

### What the handoff understates

| Finding | Evidence and consequence |
|---|---|
| The price rule already reaches the model | The emitted [section schema](../../src/tai/run/schema.py) says “Competitor prices from the data, each a fact with its row.” The inner list accepts arbitrary strings. All six price rejections included a `missing` reference. More instructions alone leave this invalid choice available. |
| Empty prices can be correct | P02 t045 delivered seven fact references. At t049 the critic challenged their comparability. The planner removed them at t053 and the critic accepted that at t055. Preserve the reason for exclusion. A quota for prices would reward a worse answer. |
| Clean reasons hide other output problems | All five warning lists were empty. Yet P01's `critic_final_opinion` cites eight distinct record issues and P02's cites one. Ledger IDs occur in issue details in A, B and P01. The [decision checks](../../src/tai/run/state.py) cover only some paths into [the writers](../../src/tai/run/outputs.py). |
| The verdict and the final state describe different moments | P02 I12 is open in the verdict and resolved in the final trace. P01 I24 goes from open to data gap. Both were minor. The labels stayed the same in these runs. The same mutation path can affect blockers. |
| The first screen fix is useful but incomplete | Replaying C through the current `_effect` produces three `rules_out` and two `also_unknown`. The saved files predate the fix. Any cited fact or inference still suffices for `rules_out`, even if unrelated to the confirmed failure. **Fixed 13.12** after the typed-plan smoke run showed it in C: only a fact or inference a confirmed failed check rests on rules the idea out. |

## Risks reproduced offline

The following are synthetic counterexamples using [the test doubles](../../tests/test_orchestrator.py), the turn checker or the linter. They are regression cases to add. They do not establish how often the models make these errors.

| Priority | Reproduction on the audited code | Required result | Fixed (13.12) |
|---|---|---|---|
| P0 | Both screeners open a minor issue. One also updates unseen I1. Delay that screener and it marks the other's I1 a data gap. Delay the other and the identical reply fails three times. B and C actually finished t004 before t003. | Check against the state each saw, commit in scheduled order and reject the invisible reference in both schedules. | `screen.parallel` is off by default, so the screeners run in creator order. The final answers stay concurrent but open and update no issues. |
| P0 | Send `result=pass` with a failed subcheck. The fake run finishes `valid`. | Derive the aggregate in code. Every failed constraint goes to review. | The reply has no `result`; any `fail` check fails the screener, and a `fail` check must cite a fact or inference. |
| P0 | Let an expert mark a blocking issue infeasible with a fact. The next chair moderation marks it a data gap. Both pass. | Enforce the same transition table for the chair and experts. Only explicit critic review may overturn infeasibility. | The chair may mark only an `open` or `answered` issue as a data gap. |
| P0 | Open a blocking idea issue during planning. The run finishes `valid` while recomputing the label from final state gives `valid_with_changes`. | Freeze the decision record and gate publication on any new material contradiction. | Issues from before the plan are settled (status changes become notes; no `infeasible` in the plan). `check_label` fails the run if the label recomputed at the end differs. |
| P0 | Return broken JSON for the economics draft. The run finishes `done` with the owner's three fields listed as undelivered. | Record an execution failure. No success or publication without the required owner. | A planner with no section fails the run, and no `plan.json` is written. The chair cannot skip or end drafting before a planner has drafted. `brief.md` reads only a plan this run wrote. |
| P0 | Give a competitor field two percentage “facts” from a file with no figures. Use local IDs `n1` and `t001.n1` in turn 1. The checker accepts both and application stores only the second value under one ID. | Check evidence type and canonical uniqueness before mutating state. | Colliding local ids are rejected. Evidence type of competitor prices: open (step 3). |
| P1 | `lint("Cost is 7 USD.", …)` and `lint("Cost is 25kg.", …)` pass without citations. Counts up to ten are exempt and adjoining units evade the regex. | Put quantities in typed references. Render the value and unit together. | A figure with a money or physical unit is never an exempt count, and units written straight after the figure are caught. Typed references: open (step 3). |

## Implementation order

### 1. Establish a baseline and a single request boundary

Change [OpenRouter](../../src/tai/inference/openrouter.py), [turns](../../src/tai/run/turn.py), [bootstrap](../../src/tai/bootstrap/creator.py), [routing](../../src/tai/run/router.py) and both reporting paths. Instrument first, then switch the loops off in step 6.

- Give every scheduled operation a unique key such as `(run_id, turn_number, purpose)`. Reserve it before dispatch. Use separate keys for bootstrap and each question. Enforce one submission per key at the transport boundary, including simultaneous requests. Never mint a new key to repeat a failed task.
- Record requested and returned model, schema and policy hashes, effective parameters, phase, step, parent question or review issue, duration, result category, usage, cache reads/writes and reported cost. Count actual outbound requests even on exceptions. Keep raw replies and errors private. Log only a safe failure code in public artifacts.
- Include `ChoiceResult.usage` and creator usage. Today routing discards it, and the CLI and brief sum only turn usage, treating unknown cost as zero. Report unknown separately from an explicit zero. Show the one-time bootstrap charge and its amortized share.
- Add an offline report over old and new traces. For old runs count `sum(attempts - 1)`, sum `usage` once per turn, divide summed cached by summed prompt tokens, and measure elapsed time from earliest start to latest finish. Skip multi-attempt turns when looking for the largest individual prompt. Keep cold and warm runs separate.

**Exit test.** The offline report reproduces the table above. A mock HTTP transport counts every POST independently of `TurnRecord.attempts`. A fresh retry after broken JSON currently escapes the test fake's feedback-text detector.

### 2. Compile the team and the rules before the run

Work in [bootstrap](../../src/tai/bootstrap/), [phase settings](../../src/tai/orchestrator/phases.py), [the catalog](../../config/model_catalog.yaml) and [the team guidance](../../config/team_guidance.md). (The domain pack this plan named was removed on 16.12; its content is now the optional [bentonite team notes](../../team_notes/bentonite.md).)

1. Let the creator supply role focus, expertise, model choice and order. Build the system message in code from that data and the current policy. Remove process instructions from generated role text and the old 50-word minimum. Reconcile `CHAIR_DESCRIPTION`, `CREATOR_SYSTEM`, `EXPERT_PHASE_TEXT`, `HOW_*` and the economics wording of the team notes. The chair explains a computed label. It never chooses one.
2. Bind the saved roster to pack hash, contract version, catalog/profile hash and creator configuration. Hash the effective roster separately. Run the same validator after pinning phases and attaching owners on both create and load. Today `assemble_pack` can add a planner after order validation, and [the CLI loader](../../scripts/run_turn.py) discards wrapper metadata. Reject stale or incompatible rosters before inference. Allow private reuse of an exact match. Avoid a second creator call on identical pack activation.
3. Check complete, unique owner coverage for the deliverable profile, exact order permutations, primary sources, catalog eligibility, model context, family separation where required, and configured strong-tier limits. The smoke family waiver stays explicit. Budget calls and spend separately from the number of agents. Remove misleading automatic fallback instructions from catalog text.
4. Check capacity for all required turns, including moderation and reviews. Before dispatch reserve closing turns and the rest of any admitted question chain. Disable asking when an answer, moderation and continuation will not fit. A skipped owner must already have delivered. Fail preflight if the minimum schedule cannot fit.

**Exit test.** An outdated roster, missing field owner, duplicated speaker, wrong profile or impossible cap causes zero model submissions. Test with synthetic rosters. A real bootstrap still needs approval.

### 3. Make the legal reply small

Use [StepSpec and the Pydantic models](../../src/tai/run/schema.py) as the starting point. Put field constraints next to their types. A field specification owns its public path, owner, allowed kinds and units, required evidence, empty case, text policy and size. Generate the schema descriptions, a short step-specific instruction and local checks from it. Delete the parallel cap table in [state.py](../../src/tai/run/state.py). Today `ProcessStep.step` says eight words and accepts twelve. Use eight consistently unless the product requirement changes.

Keep schemas stable per step, role, question permission and owner fields. Use fixed enums for closed choices. Put changing candidate lists in the final user message and validate selections against that exact snapshot. Test schema variants with per-turn enums only if the reduction in invalid choices warrants measuring cache loss. Strict JSON shape cannot prove evidence or meaning.

| Field or step | Model supplies | Code supplies or checks |
|---|---|---|
| Packaging claims | Short claim, disposition, qualification or reason, supporting references | Separate the 20-word claim from its condition. Require evidence for an allowed claim. Keep a pending test attached when rendering. Never shorten away a restriction. |
| Process, packaging, quality | Process name, operation, machine reference, pack form, test and stage | Separate size, limits and conditions. Give the form its 12-word limit and the check its 25-word limit. Validate equipment against an exact pack index, replacing the current substring search across all data. |
| Competitor prices | Selected candidate IDs or an explicit gap with reason and evidence needed | Restrict candidates to price facts with row, currency and basis. Check comparability criteria defined in the environment's documents. Keep indirect benchmarks separate. A missing number cannot enter a fact list. |
| Numbers | A known value with its kind and basis, or a missing value with the evidence needed | Use disjoint variants. Require finite values, nonblank units, source and kind-specific explanation. Reject coercion, duplicate keys and collisions after ID expansion. Allocate IDs in code or permit only short local IDs. |
| Openings, routes and answers | Relevant note, eligible choice or answer | Bind recipients and question IDs from the schedule where fixed. Remove unavailable actions and unused payloads. Forward answer citations through the inbox alongside the text. |
| Decision | Findings and typed actions linked to the required issues | Derive label, effect, required coverage and speaker list. Copy stance from the latest accepted final answer or position. A chair must never invent a stance for someone who only answered a routed question. |

For example, give the price planner one of these two internal shapes. Preserve the public `finance.competitor_prices` list through the writer. Store the gap in a documented companion field or the audit record.

```json
{"mode":"selected","price_refs":["p1"]}
```

```json
{"mode":"unavailable","reason":"no_comparable_row","needed":"A dated price for the same application and pack basis."}
```

When there are no eligible rows, code can supply the empty list directly. If there are candidates, the planner decides relevance and the critic can dispute it. Never silently filter a mixed reply into an apparently complete comparison.

#### Remove the dependence on perfect prose

Use an environment document (markdown or CSV) to define common constraint IDs, evidence types, permitted actions and short, reviewed display text. Add a generic engine rule for each recurring pattern. The model selects what applies. Code can then render the exact wording without editing an agent's answer. For example, for a missing test the model selects a test reference, stage and affected issue. The renderer uses the test's display name, the stage and the existing action frame. It never has to extract a condition from a sentence.

| Situation | Deterministic behavior |
|---|---|
| One legal value, recipient or action | Fill it in code. Omit the choice from the response schema. |
| A required set, such as openings or dispositions | Supply keyed slots in a fixed order. Require one value per slot. Derive recipient and citation IDs from the keys. |
| A recurring issue raised again | Match exact subject, constraint, scope and evidence keys. Attach the new observation to the existing issue. Preserve disagreements and do not merge on similar wording alone. |
| A genuinely new finding | Allow a bounded original statement with linked evidence. Require review before it becomes decisive. Preserve the original text. |
| Optional explanation fails lint | Use a predeclared rendering from complete structured evidence only when the field is explicitly optional. Record the omission. A failed required finding stops publication. |

For stable live comparisons, pin the effective model configuration and canonical ordering of files, candidates and fields. The turn temperature is currently 0.3 and only the creator supplies a seed. Test lower temperature and a fixed seed where supported after approval. Record whether each setting was actually sent. Neither guarantees repeatability.

**Exit test.** For each step and owner, validate an example and a failing boundary case against the actual outgoing schema, prompt and runtime checker. Include `drafts` and `revise`. Exercise zero, one and many candidates. Assert that invalid replies leave the ledger, issue list, inbox and accepted pool untouched.

### 4. Separate proposing a change from committing it

Refactor [run_turn](../../src/tai/run/turn.py), [RunState](../../src/tai/run/state.py), [context delivery](../../src/tai/run/context.py) and [the phase runners](../../src/tai/run/orchestrator.py) around one operation that validates a proposed event and applies it once.

1. Reserve turn numbers and budgets in creator order. Capture each viewer's allowed references, inbox length and issue versions. For concurrent groups, build all requests from the same pre-group state.
2. Collect replies without touching shared domain state. Validate shape, actor, phase, evidence, references and permitted transitions against the snapshot. A global ledger hit alone grants no access. Record raw input and the accepted representation separately in the private trace.
3. Check for conflicting writes before applying a batch. Make screen checks append-only and final answers read-only with respect to the reviewed issue list. If independent updates are ever allowed, require the same prior version and reject conflicting proposals explicitly. Sorting after mutation is too late.
4. Commit in scheduled order. Allocate canonical IDs, store evidence references on issue events, append the applied reply to the pool and consume exactly the captured inbox items. Record failed turns and spend without applying domain changes. Keep only unambiguous representational normalization such as expanding a verified input alias. Never quietly change a requested resolution into a different decision.
5. Replay the ordered events through the same reducer. Use stable ordering for ties. Compare semantic outputs excluding run IDs, time and billing metadata. Byte-compare files when replaying with identical metadata.

#### Encode authority in one table

| Actor or phase | Rule to enforce |
|---|---|
| Screeners | Return a nonempty set of required constraint checks. Derive the aggregate. Unknown evidence cannot establish failure. Review each failed check by ID, since one screener can report several. Link any decisive reason to the specific confirmed check and supporting evidence. |
| Expert | Update visible, relevant issues only. An expert may answer, flag a gap or resolve its own eligible issue. A proposed infeasibility needs a blocking idea issue, linked fact and explanation of why no remedy works. |
| Chair | Assign unassigned issues to eligible members. Permit a gap annotation only on an eligible standing issue. Forbid changing resolved or infeasible issues. Validate `route` only for a pending question and reject a stray route. Apply the stop rule to the proposed state after all valid changes. |
| Critic | Require an explicit disposition for every answered or provisionally infeasible idea issue at final review. Only the critic may overturn infeasibility. A failed required review cannot count as approval. Reject duplicate updates for the same issue in a turn. |
| Final answers and decision | Retain expert positions and supporting evidence. Freeze reviewed issues. A genuinely new contradiction requires review before publication. Derive the label and required reasons and actions from this frozen set. Exclude record references from every public verdict field, including positions, screen explanations and critic opinion. |
| Plan | New issues belong to the plan. Earlier issues are read-only evidence. Only an open plan issue can trigger a revision. Require the target field, reason and prior version. Apply a patch to those fields and run the scheduled critic re-review. If a new blocker undermines the frozen verdict, withhold the deliverable and record the conflict. |

Keep the label precedence exactly as agreed. Confirmed screen failure or reviewed infeasible blocking idea issue gives `not_valid`. Otherwise any standing blocking idea issue gives `valid_with_changes`. Everything else gives `valid` **only after** required evidence and reviews are present. A missing review is a run failure, never evidence against the product.

The current phase stop rule checks for `open` blockers. The label also considers `answered` and `data_gap`. Keep that distinction so the team can stop discussing evidence it cannot obtain. Track substantive opening coverage separately from generic `ok_turns`. An answer to a question must not qualify as an opening.

**Exit test.** Reverse the completion order and inject delays in both concurrent groups. Assert equal results and identical failure categories. Run every actor × prior status × proposed status through the table, including an action duplicated in the same reply. Recompute the published label only from the saved decision snapshot.

### 5. Protect evidence and the published files

**Grounding.** The current `_fact_errors` checks a filename or an idea-text prefix. A model can cite a real file containing no relevant value. Bind facts to the input or a document location with a stable reference, measure and unit. Keep the generic resolver in code and the meaning of columns and comparable product groups in the environment's documents. Model-selected references need both existence and type checks. Mark verification depth in the trace.

**Pending decisions.** The handoff deferred automated row/value verification and financial calculations. Keep them separate from retry removal. Until approved, require manual evidence checks for delivery where the source content is unverified. Do not describe a path check as proof. With approval, resolve CSV values and units from exact rows, verify text spans, and derive conversions and payback only from compatible, available inputs. Cover absent exchange rates, mixed pack bases and nonpositive contribution margins. Record the inputs and derivation.

**Economics.** All four plans lack price, cost, CAPEX and payback. The current `drafts` task explicitly forbids assumed prices and costs. Removing “do not invent” from a role prompt alone cannot fix that. Keep the existing policy by default. If the user approves scenario estimates, allow only specified fields with linked comparable evidence, a stated rationale and clear scenario labelling. Never infer supplier quotes, lab results or competitor facts from an assumption. Require a specific missing input and resolution when no defensible basis exists. Do not set a price or CAPEX fill quota. Validate units across owners and preserve the original basis when flattening `capacity_target.why`.

**Publication.** In [outputs.py](../../src/tai/run/outputs.py), [the CLI](../../scripts/run_idea.py) and [the API](../../src/tai/api/runs.py) make publication a separate final operation.

- Validate typed public models after reference expansion and flattening. Keep `check_no_bare_numbers` as a structural guard. Check nonempty required fields, evidence, allowed reference kinds, wording and coverage on every public path. Keep audit IDs in structured citations and the agent log. Never strip IDs, truncate claims or use a summarizer to salvage rejected prose.
- Validate the log against accepted events, including question recipients, issue updates and evidence. Keep public diagnostics free of raw provider errors and private documents. Preserve the private trace on validation or write failure.
- Render the brief from a deterministic priority list. Reserve space for the label, decisive evidence, top actions, a compact plan if applicable, unknowns and a pointer to the full records. Add whole entries while they fit. Show omitted counts. Keep full teams and issue lists in JSON. Target at most 500 words and verify one page with a fixed print layout. Word count alone cannot establish pagination.
- Stage a complete set in a fresh directory. Today `--deliver` unlinks old files before inference and `write_brief` reads any existing plan. Publish only the validated set under a per-input lock with a recoverable directory swap. Read the plan only from the current run. Keep traces gitignored. Set `done` only after successful finalization. A `not_valid` run has verdict, log and brief only.

**Exit test.** Poison each public path independently with a record issue, unrelated number, malformed object or forbidden text. Simulate an interrupted write and replacing an older plan with a screen failure. No mixed outputs, leaked trace or lost previous delivery.

### 6. Switch off every retry together

Setting `MAX_ATTEMPTS = 1` alone would immediately accept wording violations on the first attempt and still allow HTTP retries.

| Location | Current behavior | Required behavior |
|---|---|---|
| [OpenRouterProvider.post](../../src/tai/inference/openrouter.py) | Up to four HTTP tries for selected statuses and transport errors. A run turn can reach 3 × 4 POSTs. | One POST. Bound discovery, chat, creator and decision calls with explicit deadlines. Cache the result of capability discovery, including an unavailable result for this run. |
| [create_roster](../../src/tai/bootstrap/creator.py) | Up to three generations with changing seeds or feedback | Validate a compatible cached roster or submit once. Reject a bad proposal and keep the previous active pack. |
| [run_turn](../../src/tai/run/turn.py) | Retries on inference, cutoff, JSON and validation failures. Last wording-only failure is accepted. | Remove the loop, feedback messages, token doubling and warning escape. Reject an incomplete or invalid reply once, with path and rule code. |
| [Router.route](../../src/tai/run/router.py) | Shared HTTP retries, then the chair can route | One decision request at most. On refusal, low confidence or non-auth failure, route within the already scheduled moderation. Validate finite scores and eligible targets. Authentication failure stops the run. |

A planned continuation consumes an actual answer or an explicit unanswered notice. A revision addresses a new critic finding against a previously accepted field. Neither may be scheduled by a parse error, failed check, timeout or empty completion. Record the triggering event. Never use a second debate pass to recover a required failed opening.

**Recommended delivery policy, subject to agreement.** Keep the existing hard stop on a failed chair. Continue past optional expert or critic failures only when required coverage is still possible. Fail early when a required screener, reviewer, opening or owner is lost. This tightens today's skip policy. If exploratory runs still allow partial work, keep them in dev and visibly mark them incomplete. A deterministic fallback may render an already validated fact or omit an optional section only where the contract expressly allows it.

**Exit test.** Mock 401, 429, 503, timeout, error inside HTTP 200, empty response, length cutoff, invalid JSON, invalid reference and wording-only rejection. Assert one actual submission, no repair request, no invalid pool append, correct failure handling and no promotion. Replace existing tests that expect a retry or last-attempt acceptance. Keep the tests for routing, critic re-review, prefix preservation and the screen trap.

## Cost and latency priorities

The five traces report 16,070,846 prompt tokens including 11,807,732 cache reads. Smoke reported zero dollars for turn usage. Paid savings remain unmeasured.

| Priority | Measurement | Action and guardrail |
|---|---|---|
| 1. Bound context before every call | P01 t059 used 125,416 prompt tokens in one request. A 12,000-token high-effort allowance would exceed a 128,000-token window. The smoke model has a larger window. | Check estimated prompt including schema + reserved completion + safety margin against the actual model window. Size by step and effort from successful single attempts. Reject an impossible configuration early. Preserve the pool prefix. A smaller ceiling alone does not reduce billed output. |
| 2. Reduce repetitive generation | 92 moderations used 6,600,127 prompt and 85,323 completion tokens. 94.9% of those prompt tokens were cached. They represent 41.1% of raw prompt, 7.9% of prompt less reads and 20.1% of completion. | Start with short notes and typed references. Avoid re-explaining issues already delivered at the same version. 21 of 326 moderation notes remained in inboxes at the end. Track delivery before suppressing any note. |
| 3. Avoid repeating accepted work | 12 revision turns consumed 27,864 completion tokens including retries. B t053 returned the entire previous section unchanged. Seven opening turns asked a question. | Patch only disputed fields. Let a planner or debater preserve accepted work through a continuation. Require an answered question or new evidence for a substantive change. Keep critic re-review. |
| 4. Budget the whole run | The chair took 123 of 243 turns. Moderation alone took 617 seconds across the four debates and plans, about 23% of their combined wall time. | Limit concurrent runs and provider requests. Reserve required closing work before optional calls. Enforce a per-run token budget and, with reliable rates, a spend ceiling. Use conservative uncached estimates for admission. |
| 5. Test further changes separately | 83 of 92 moderations chose `continue`. Every one of the 92 had some note, assignment, update, route or non-default action. | Do not equate `continue` with “no work.” Skipping moderation, changing who sees documents or altering the stopping policy needs a separate design decision and a matched comparison. |

Keep `session_id` and stable prefixes. Measure cache reads and writes by model, step, schema hash and time since the last turn. Compare cached and uncached **cost** using reported usage. Test schema changes and long pauses independently before attributing cache misses to either.

## Disposition of the existing proposals

| [Handoff item](1312-runs.md#harness-contract-proposal-1312) | Recommendation |
|---|---|
| A · one field specification | **Build first.** Test actual emitted instructions and accepted values, including hidden and conflicting caps. |
| B · role and process separation | **Build.** Compose process rules in code and validate every loaded roster. A keyword blacklist alone misses paraphrases. |
| C · citations | **Build.** Use typed references throughout. Preserve structured IDs in the audit log and source records. |
| D · honest empty cases | **Build with limits.** Permit genuine evidence gaps. A failed owner cannot use the same representation. |
| E · financial assumptions | **Decision pending.** Separate optional scenarios from observed facts. Preserve missing values when unjustified. |
| F · worked examples | **Test offline first.** Add compact examples only where they resolve ambiguity. Measure the token overhead. |
| G · field repair calls | **Drop.** A smaller repair is still another generation. Keep field patches for genuine critic-led revisions only. |

For the older optimization list (removed; see git history), implement measurement (10) first. Retain per-agent views and caching (2–3), validate stops, issue semantics and reviews (5, 6, 8), and handle assumptions (7) as above. Avoid transcript windows or document trimming (1, 4) under the current agreement. Take budgets, timeouts and concurrency limits from operations (9). Drop model fallback and resume. Keep the rejected summarizer out.

## Release checklist

1. **Offline on every change.** Run `uv run pytest -q`. Add the probes above as regression tests, mock transport counters and synthetic replay fixtures. Use private historical traces locally only. Old accepted messages already contain assigned IDs and adjustments. They cannot establish first-attempt success under a new schema.
2. **Before real calls.** Require zero duplicate submissions across the fault suite, deterministic replay across completion orders, no warning-based acceptance, complete output validation and safe failure publication. Use a new compatible roster after approval. Never use the old smoke roster for delivery.
3. **Approved smoke comparison.** Run C, P01, P02, A and B with a pinned roster and pack. Require five complete runs, zero retries at every layer, no waived violations, no lost required speakers or owners and no stale files. Expect C to fail the screen with no plan. Investigate any departure from the four previous `valid_with_changes` labels against the evidence. Never hard-code an input ID or force a verdict distribution.
4. **Approved stability check.** Repeat each input independently with unchanged configuration. Record model, effective temperature and seed if supported. Compare labels, confirmed constraints, blocking issues by subject and evidence, typed changes and finance coverage. Ignore numbering and phrasing differences. Require label agreement on the paired sample and review every material discrepancy. Two runs can catch regressions. They cannot establish a reliable failure rate.
5. **Approved paid comparison.** Use the same profile and roster for each compatible variant. Record roster changes as confounders. Report total spend across all starts divided by complete, quality-passing runs, completion rate, median and worst elapsed time, tokens by phase and cache behavior. Require lower cost per usable run with no loss of coverage or evidence quality before claiming savings. If no runs pass, the variant fails.

**First implementation milestone.** Add the offline report, counterexamples and request counters. Then fix plan fields, state isolation and publication before activating single submission. If a check fails, keep the candidate out of delivery and fix the responsible rule. Keep retries disabled.

## Status at session close (13.12, appended)

- **Done:**
  - the P0 fixes;
  - typed plan fields (A, C, D);
  - the roster contract (B);
  - labelled assumptions (E), extended to money estimates on a general-knowledge basis;
  - the one-page brief;
  - the stricter screen-fail reason effect (the "first screen fix is incomplete" finding above).
- **Retries per run** in the last two smoke runs: 0–2 (4 and 5 in all, against 20 before).
- **Not done:**
  - public-field validation (no record ids in the critic's opinion or in issue details);
  - dropping the turn-level retry, which waits until a run shows 0–1 retries.

See [handoff.md](1312-fixes.md#session-close-1312-what-is-done-what-is-left).

**Update (13.12, after session close):** public-field validation is built: idea-issue titles and details, screen evidence and the critic's opinion name no internal ids, and the opinion cites no record issue. The work is merged into `main`. Still open: dropping the turn-level retry. See [handoff.md](1312-fixes.md#public-field-validation-decisions-and-merge-1312).
