# Fixes after the 13.12 runs

The fixes from the determinism review, the typed plan fields, the money estimates, the session close and the public-field validation (13.12). The smoke runs that led to them: [1312-runs.md](1312-runs.md).

## P0 fixes from the determinism review (13.12)

The six P0 reproductions and the P1 lint case of the [review](1312-retry-free-plan.md#risks-reproduced-offline) are fixed, each with a regression test (27 → 37 offline tests). No API calls were made.

| Bug | Fix | Code |
|---|---|---|
| Concurrent screeners checked against a state the other changes | `screen.parallel` is off by default (decision 1 again); screeners run in creator order | [phases.py](../../src/tai/orchestrator/phases.py) |
| A screener's `result: pass` hid a failed check | The reply has no `result`; code fails a screener on any `fail` check, and a `fail` check must cite a `fact` or `inference` | [schema.py](../../src/tai/run/schema.py), [state.py](../../src/tai/run/state.py), [orchestrator.py](../../src/tai/run/orchestrator.py) |
| The chair could mark an `infeasible` or `resolved` issue a data gap | Only an `open` or `answered` issue, and in the plan only a plan issue | [state.py](../../src/tai/run/state.py) |
| The answers to the final question changed issues after the critic's final review (sample A: I19, I20, I21 `open` → `answered`) | Their envelope (`no_issues`) has no issues | [schema.py](../../src/tai/run/schema.py) |
| The plan changed debate issues, so the verdict and the final state disagreed (18 changes in A, P01, P02) | Issues from before the plan are settled: a status change becomes a note, the plan's step texts say so, and nobody sets `infeasible` in the plan. `check_label` fails the run if the label recomputed at the end differs from the published one | [state.py](../../src/tai/run/state.py), [orchestrator.py](../../src/tai/run/orchestrator.py) |
| A failed economics draft still ended the run `done` | A planner with no section fails the run (no `plan.json`); the chair cannot skip an expert or end drafting before it has spoken; `brief.md` reads only a plan this run wrote | [orchestrator.py](../../src/tai/run/orchestrator.py), [outputs.py](../../src/tai/run/outputs.py) |
| Local ids `n1` and `t001.n1` in turn 1 collided in the ledger | Rejected | [state.py](../../src/tai/run/state.py) |
| `7 USD` and `25kg` passed the quantity check | A figure with a money or physical unit is never an exempt count | [lint.py](../../src/tai/run/lint.py) |

**Replayed on the five saved runs** (`outputs/dev/newfmt-1312/`): no reply would have been rejected and no run would have failed under the new rules. The lint change flags no accepted decision or plan text, both screen fails cite facts, and every chair data gap was on an `open` issue. So the fixes should add no retries. They change only the 18 plan-phase status changes and the three final-answer updates above. Still open from the review: evidence type of competitor prices, and record ids in the critic's opinion and issue details (to-do 1).

## Typed plan fields and labelled assumptions (13.12)

Proposals A, C, D and E, built after the P0 fixes. The 20 retries of the new-format run were mostly here: 9 over-long or id-carrying claims, 5 competitor prices that were `missing` numbers, and one pack form stuffed with an explanation. Every rejected price was a `missing` number used to say "there is no comparable price", because the schema had no other way to say it.

- **A. One rule per output text.** A text that reaches the outputs is declared with `text(what, Prose(max_words, hedges, quantities))` in [schema.py](../../src/tai/run/schema.py). The description the model sees and the check are both built from it; `prose_fields` finds every such text in a reply and `check_message` lints each against the numbers cited next to it. `MAX_WORDS` and the hand-written lint calls are gone. A step name is 8 words, as its description always said (the check allowed 12). A test asserts that every cap the checker enforces is in the schema the model gets. Caps: [turn-layer.md](../turn-layer.md).
- **C. One way to cite.** `RULES` no longer says "refer to issues by id": ids go in `issue_ids` and `number_ids`, and output texts never write one.
- **D. Typed claims and an honest empty case.** `allowed_claims[{claim, condition, number_ids}]` and `claims_to_avoid[{claim, why, number_ids}]`: the claim is at most 15 words, its condition or why at most 20. `competitor_prices {number_ids, gap}`: fact ids, or an empty list and a `gap` (which comparable price the data lacks and what would give it). plan.json keeps `finance.competitor_prices` as a list and adds `competitor_prices_gap`; the brief shows it.
- **E. Labelled assumptions.** `RULES`, the `drafts` task, the economics role in pack.yaml (removed; see git history) and the creator prompt now say: a fact comes only from a document or the idea; a figure the data lacks may be an `assumption` with why and, in `source`, the numbers it rests on; an assumption never stands in for a test result and never settles an issue; with no basis, the figure is `missing`. An assumed price, cost, CAPEX or payback whose `source` is empty or `none` is rejected.

Measured in the [smoke run of the typed plan fields](#smoke-run-of-the-typed-plan-fields-1312): retries fell from 20 to 4, but the plans still carry no money figures.

## Smoke run of the typed plan fields (13.12)

The user approved one bootstrap and runs of C, P01, P02, A and B on the smoke profile. The bootstrap ran with sample C and saved `outputs/dev/typed-1312/roster.json` (contract `2026-12-13.typed-plan`); its role prompts name no verdict label, and the economics prompt allows labelled assumptions. Then P01, P02 and A followed by B ran at the same time, with `--roster outputs/dev/typed-1312/roster.json --deliver --out outputs/dev/typed-1312`. No call stalled and no reply needed the last-attempt acceptance (`TurnRecord.warnings` empty in all five).

| Idea | Label (method) | Turns (chair) | Wall time | Cached prompt | Issues by status | Retries (new format before) | Brief words | Changes |
|---|---|---|---|---|---|---|---|---|
| sample C | **not_valid** (screen_fail) | 6 (3) | 92 s | 0% | 5 open, 1 data_gap | 0 (1) | 246 | 0 |
| P02 | **valid_with_changes** | 53 (25) | 625 s | 73% | 22 data_gap, 6 resolved, 4 open | 2 (4) | 498 | 10 |
| P01 | **valid_with_changes** | 60 (31) | 697 s | 75% | 25 data_gap, 5 resolved, 7 open | 0 (6) | 492 | 9 |
| sample A | **valid_with_changes** | 57 (27) | 585 s | 55% | 16 data_gap, 7 resolved, 7 open | 1 (5) | 489 | 6 |
| sample B | **valid_with_changes** | 58 (30) | 608 s | 79% | 16 data_gap, 8 resolved, 4 open | 1 (4) | 499 | 7 |

What it showed:

- **Retries fell from 20 to 4.** No retry for claims, ids or pack forms. The four left: P02 t009 (two numbers with no value but kind not `missing`), P02 t050 (a competitor price that is not a fact; fixed on the next attempt), A t036 (the chair's reasons over 40 words) and B t043 (quality checks over 25 words). Two are length retries, so the target "none for length" is not met yet.
- **The labels are as expected** and the same as the new-format run. Wall time fell 3–8% for the debated ideas (P01 733 → 697 s, A 634 → 585 s, B 620 → 608 s, P02 653 → 625 s).
- **`brief.md` fits one page:** 246–499 words.
- **The money figures are still `missing`** in all four plans (price, cost, CAPEX, payback). The assumptions are capacity targets (all four), A's 25 kg pack size and P02's drying-trial temperatures. The economics planner was not stopped by a check: it never tried. The chair's plan note told it "do not calculate cost per bag or payback from missing inputs", and the critic praised drafts that "correctly keep price, cost, CAPEX, payback … as missing". The pack has no machine prices, clay cost or tariffs, so under the rule "an assumption rests on numbers in the record" CAPEX and cost have no basis; only a price anchored on competitor prices does. Whether an assumption may rest on general industry knowledge is the user's decision (to-do 2).
- **A regression in P01's competitor prices.** The market planner drafted four competitor price facts with `gap: null`. The critic read the null gap as "no gap" while the own price was missing, raised an issue, and the planner dropped all four prices to write the own-price gap there. **Fixed after the run:** the critic's review, `revise` and `critic_rereview` now say that `competitor_prices` lists other products' prices, the own price is `price_per_unit`, and a null gap says nothing about the own price ([schema.py](../../src/tai/run/schema.py), `_PRICE_FIELDS`).
- **A mislabelled screen-fail reason in C.** The third reason ("EU placement is unknown from missing data, not proven impossible") was shown as "Rules it out" because it cited an inference (zero EU cosmetics standards counted in the data). The [determinism review](1312-retry-free-plan.md#evidence-from-the-five-runs) had flagged this rule. **Fixed after the run:** after a screen fail, a reason is `rules_out` only if it cites a fact or inference that a confirmed failed check rests on; anything else is `also_unknown`.
- **C's brief named `plan.json`,** which a screen-fail run does not write. Fixed: the footer names it only when there is a plan.
- **The free model reports no cost** ($0.0000), and C's prompt was not cached (a new roster, so the first run had no cache yet).

## Money estimates (13.12)

The user's decision after the typed-plan smoke run: where the data has nothing to build on, a money figure may be an assumption resting on general industry knowledge, labelled as such.

- **One text, everywhere in the plan.** `MONEY_ESTIMATES` in [phases.py](../../src/tai/orchestrator/phases.py): price, cost per unit, CAPEX and payback are estimated, not left missing; each is an `assumption` on cited numbers where the data has them, else on general industry knowledge (`source` "general industry knowledge, not in the data", `explanation` the reference used); payback is an `inference` from them; an estimate is challenged for a weak basis or an implausible size, never for being an assumption, and it never settles an issue. It is part of the plan phase's purpose (the chair and the critic read it every plan turn) and of the `drafts`, `revise`, `critic_review` and `critic_rereview` tasks. In the typed-plan run the chair's notes and the critic's review had pushed "keep it missing"; this gives them the same rule as the planners.
- **`RULES`, the creator prompt and the economics role** in pack.yaml (removed; see git history) allow the general-knowledge basis. `ROSTER_CONTRACT` is `2026-12-13.money-estimates`.
- **The brief** shows such an estimate as "assumption (general knowledge)" in the plan table. The existing check still rejects an assumed money figure whose `source` is empty or `none`.

## Smoke run of the money estimates (13.12)

Approved by the user. A new bootstrap with sample C saved `outputs/dev/money-1312/roster.json` (contract `2026-12-13.money-estimates`; the economics prompt allows a general-knowledge basis, no prompt names a label). Then P01, P02 and A followed by B ran at the same time, with `--roster outputs/dev/money-1312/roster.json --deliver --out outputs/dev/money-1312`. No call stalled; `TurnRecord.warnings` is empty in all five.

| Idea | Label (method) | Turns (chair) | Wall time | Cached prompt | Retries (typed-plan run) | Brief words | Price | Cost | CAPEX | Payback |
|---|---|---|---|---|---|---|---|---|---|---|
| sample C | **not_valid** (screen_fail) | 6 (3) | 73 s | 14% | 1 (0) | 124 | — | — | — | — |
| P02 | **valid_with_changes** | 58 (30) | 668 s | 75% | 1 (2) | 495 | 12.5 USD per 500 g (assumption, competitor retail) | 3.96 USD/pack (inference) | 250 000 USD (inference from itemised assumptions) | 29.3 months |
| P01 | **valid_with_changes** | 64 (33) | 777 s | 81% | 2 (0) | 497 | 1.25 USD per 100 g (assumption, half the lowest competitor retail price) | 0.28 USD/pack (inference) | 180 000 USD (assumption, general knowledge) | 14.9 months |
| sample A | **valid_with_changes** | 62 (32) | 618 s | 58% | 1 (1) | 490 | 75 RUB/kg (assumption, between the competitor's two prices) | 480 USD/t (inference) | 650 000 USD (assumption, general knowledge) | 18.4 months |
| sample B | **valid_with_changes** | 56 (29) | 613 s | 59% | 0 (1) | 500 | 6 USD per 5 kg bag (assumption, general knowledge) | 2.44 USD/bag (inference) | 350 000 USD (inference from itemised assumptions) | 22.6 months |

What it showed:

- **Every plan has all four money figures**, each labelled, and the costs are built from itemised components (clay, energy, packaging, labour, freight). The four paybacks recompute exactly from their cited inputs (e.g. B: 350 000 / 185 600 × 12 = 22.6; A converts 75 RUB/kg to 833 USD/t at a labelled exchange rate, margin 353 USD/t × 1 200 t/year). Not yet consistent across ideas: P01's price is a producer price, B's and P02's are retail prices (P02 puts a 20% channel fee into its cost).
- **The estimates surface a real problem in sample A.** The idea's CAPEX limit is 130 000 USD (fact); the general-knowledge estimate for an acid-activation line is 650 000 USD. The critic raised it as a blocking plan issue (I24, open). Because the estimate is an assumption it settles nothing, so the label stays `valid_with_changes`; A's experts were split (3 lean `not_valid`, 2 `valid_with_changes`). **Fixed after the run:** the brief's plan block now names the blocking issues the plan left open ("Open in the plan: …"); before, they were only in plan.json.
- **P01 kept its competitor prices** (2 facts), so the `_PRICE_FIELDS` note worked; C's reasons got the right effects (one `rules_out`, one `also_unknown`).
- **Retries: 5** (4 in the typed-plan run). Three were numbers with no value and a kind other than `missing` (C t003, P01 t004, A t015): a colour, a product form or a text field put into `numbers`. **Fixed after the run** (not yet run): the `value` description and the rejection message say a quality that is not a quantity is not a number and belongs in the text. The other two: P01 t007 cut off at `max_tokens` 10 000 (the budget doubled and the retry passed) and P02 t041 a figure ("500") in the competitor-price gap text that no cited number has.
- **Wall time rose 1–12%** (P01 697 → 777 s), with a few more turns in the plan phase spent on the estimates.

## Session close (13.12): what is done, what is left

Appended at the end of the 13.12 session; the sections above are unchanged. Last code commit: `db6c915` on `speaking-model`; `uv run pytest` gives 42 passing tests.

**Done on 13.12:**
- The speaking model is rebuilt (sequential, chair-led); smoke runs on the free profile work end to end.
- The output format follows the brief (four files, its fields). Code sets the label from the issue list, and the wording checks run on every output text.
- P0 fixes from the [determinism review](1312-retry-free-plan.md):
  - the screen result is derived from the checks;
  - plan-phase status changes to settled issues become notes;
  - chair data-gap rules;
  - a planner with no section fails the run;
  - the label is cross-checked at the end of the run.
- Typed plan fields (A, C, D). There is one word-cap rule per output text, typed claims, and competitor prices as facts or a stated gap. Retries fell from 20 to 4.
- `brief.md` is one page (at most 500 words). It now names the blocking issues the plan left open and marks general-knowledge estimates.
- Roster contract (B). Rosters carry `ROSTER_CONTRACT`, older ones are refused, and a role prompt that names a verdict label is rejected. The value was then `2026-12-13.money-estimates` (roster `outputs/dev/money-1312/roster.json`); it is now `2026-12-13.prompt-and-environment` and every run bootstraps its own roster (see [Environment and prompt split](1312-split.md#environment-and-prompt-split-1312)).
- Labelled assumptions (E) and money estimates on a general-knowledge basis (user decision). All four plans now have price, cost, CAPEX and payback, and the paybacks recompute from their inputs.
- Fixes made after the smoke runs:
  - after a screen fail, only the confirmed fail's evidence rules the idea out;
  - the critic is told what a null competitor-price `gap` means;
  - the brief footer names `plan.json` only when a plan exists;
  - the `value` field and its rejection message say that a quality is not a number.

**Left to do, in order:**
1. **Decisions for the user.**
   - Is `price_per_unit` a producer (ex-works) or a retail price? The suggestion is producer.
   - Should a plan-phase blocker, such as A's CAPEX estimate of 650 000 USD against its limit of 130 000 USD, affect the label? The suggestion is no; the brief shows it.
   - Repeatability with a seed (to-do 3).
   - The CLAUDE.md wording (to-do 9).
2. **Public-field validation:** no record ids in the critic's opinion or in issue details (to-do 1).
3. **One more smoke run.** It confirms the null-value hint and the price decision, and measures retries (target 0–1 per run; the last run gave 0–2). Then decide on dropping the turn-level retry (to-do 1). This needs the user's approval.
4. **README: how to add a new agent** (to-do 5). The brief requires it.
5. **Deliverable runs** of A, B, C and P01–P09 with `--deliver`, on a profile the user chooses (to-do 8). This needs approval.
6. **Merge** `speaking-model` into `main` (to-do 10).
7. **Optional, if time allows:**
   - code computes and checks numbers (to-do 4);
   - the dev-profile cache check (to-do 6, paid);
   - tuning (to-do 7);
   - a print-layout check of `brief.md`.

## Public-field validation, decisions and merge (13.12)

Appended after the session close above; the sections above are unchanged except for strike-throughs in the to-do list and the first "Start here" line.

**User decisions (13.12):**
- `price_per_unit` is a **producer (ex-works) price**, not a shelf price. The field description says so, and the critic's review, `revise` and `critic_rereview` repeat it (`_PRICE_FIELDS` in [schema.py](../../src/tai/run/schema.py)). Set against shelf prices, the planner allows for the trade margin and says so in the explanation.
- A plan-phase blocker (such as A's CAPEX estimate over the idea's limit) **does not affect the label**. No change: the brief already shows it under "Open in the plan".
- **No seed** for repeatability (to-do 3 closed).
- **No CLAUDE.md rewording** (to-do 9 closed).

**Public-field validation (to-do 1, built, no harness run):** text that reaches `verdict.json` names no internal ids, and the critic's opinion cites no record issue.
- The title and detail of an idea issue, a screen check's `evidence` and the texts of the critic's final opinion get the internal-id check (`lint.id_problems`: ledger, issue, question and expert ids). Problems are `wording:` problems, so on the last attempt they are accepted and kept in `TurnRecord.warnings`.
- A record issue's text may still name the number it is about, because record issues stay in the agent log.
- The critic's final opinion citing a record issue is rejected, as the chair's decision already was.
- The schema descriptions of `detail`, `evidence` and `final_opinion.reasons` tell the model this up front. No roster change is needed (`ROSTER_CONTRACT` unchanged).
- Test: `test_public_fields_name_no_record_ids`; `uv run pytest` gives 43 passing tests.
- **Replayed on the saved money-estimates runs** (`outputs/dev/money-1312/`): 22 of 93 idea issues name ids in their title or detail (A 9, B 5, P01 7, P02 1, C 0; 41 ledger ids, 18 expert ids, 3 issue ids), and the critic's opinion cited record issues in B (6) and P02 (1). No opinion text named an id. So the next run will likely show new first-attempt rejections until the model follows the descriptions; watch the retry count.

**Merge:** `speaking-model` was merged into `main` (fast-forward), the branch was deleted, and `main` was pushed.

**Left to do, in order:**
1. **One more smoke run (needs the user's approval).** It checks the null-value hint, the producer price and the new id checks, and measures retries. Drop the turn-level retry only if it shows about 0–1 per run (to-do 1).
2. **README: how to add a new agent** (to-do 5).
3. **Deliverable runs** of A, B, C and P01–P09 with `--deliver`, on a profile the user chooses (to-do 8; needs approval).
4. **Optional:** code computes and checks numbers (to-do 4), the dev-profile cache check (to-do 6, paid), tuning (to-do 7), a print-layout check of `brief.md`.

