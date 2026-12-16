# Handoff

Status as of **16.12.2026**. Deadline **16.12.2026** (we aim for 15.12). Written for whoever works on the system next, a person or a new session.

This page is the starting point: where the work stands, what is done, what still has to be checked, and what should be optimized. The full log of 12.–14.12, with every run, finding and fix and the reasons behind each decision, is in [handoff-history.md](handoff-history.md). How the system works is in the other [docs](README.md).

For a plain-language review of the benchmark and the decisions it raises, see [What is holding back the harness?](harness-problems.md), dated 15 December.

Read [CLAUDE.md](../CLAUDE.md) first: its hard rules apply to everything below.

## Where we are

**The engine works end to end and passes 72 offline tests (`uv run pytest`). No deliverable has been produced yet**: the four files per idea in `outputs/<input_id>/` are still to be generated and committed (see [Still to do](#still-to-do)).

- **The interface is the agreed one.** Two inputs:
  - the **environment**, the company's reference documents, pushed once with `PUT /environment`;
  - the **manager's prompt**: the idea in prose, plus optional team notes and text attachments, sent with `POST /runs`.

  People write markdown or CSV only; JSON is only the HTTP envelope. **There is no team configuration file any more** (16.12, see [Domain packs removed](#domain-packs-removed-1612)): the team is shaped only by the manager's team notes (prose) and the attachments. The bentonite pack's content survives as optional team notes, [team_notes/bentonite.md](../team_notes/bentonite.md).
- **Every run bootstraps its own team** from the environment and the prompt. The inputs to be judged (the product profiles, `data/05_sample_inputs.md`, `data/README.md`) never enter the environment, and the server refuses a run whose prompt is inside an environment document.
- **Code runs the process.** Agents speak one at a time, in phases: intake, screen, debate, verdict, plan. The chair moderates and code checks each of its choices. **Code sets the verdict label from the issue list**; the chair writes the reasons and changes around it.
- **The models.** All runs so far used the free *smoke* profile (`AGENT_MODEL_PROFILE=smoke`, model `meta/muse-ember-1.1:free`; the creator is `deepseek/deepseek-v4.1-flash-1017`). The paid *dev* profile has not been run with the current code.

### Commit state

Everything after `02d2c03` (13.12) was committed on 16.12, in the commit after it:
- the environment and prompt split;
- one record per finding and the duplicate merge;
- the number rule;
- the benchmark fixes;
- this handoff, with the old log moved to `handoff-history.md`.

The removal of the domain packs (16.12, below) is committed on the branch `remove-domain-packs`.

The user asks before every commit, so ask before committing.

### Domain packs removed (16.12)

The user decided that the team is shaped through the prompt and the attachments only, so the guided `pack.yaml` and `domain_packs/` are gone:

- **Removed from the code:** `PACK_ENTRY`, `parse_pack`, `TeamHints`, `RequiredRole`, `parse_team_hints`, `parse_phase_settings`, the pinned phases, the pack's sources and shared sources, the pack's `instructions` and the plan owners a pack fixed (`fixed_owners`). `Environment` holds only its files; `GET /environment` returns `environment_id`, `name` and `paths`, and `PUT /environment` no longer returns `guided`. A `pack.yaml` pushed now is refused like any non-text file (422). The `--pack` option of the three scripts is gone.
- **Fixed in code instead:** 4 to 7 agents (`MIN_AGENTS`, `MAX_AGENTS`), `chair` and `critic` always required (`BUILTIN_ROLES`), the caps at their `PhaseSettings` defaults, the plan owners from the roster only.
- **The bentonite pack's content** is now prose in [team_notes/bentonite.md](../team_notes/bentonite.md): the five experts with their ids, phases and primary files, every plan owner, and the old `instructions`. Pass it with `--team-notes @team_notes/bentonite.md`. Code no longer enforces any of it; the creator follows it where the rules allow and reports what it did not follow.
- **Not changed:** the run's bundle is still called `Pack` (`pack_id`, `pack.py`), because the name is in state.json and the outputs; it is no longer a file anyone writes.
- Tests: 72 offline tests pass (the pack tests were rewritten for the new behaviour). Not run with real models yet (see [Still to do](#still-to-do)).

### Latest runs (gitignored, under `outputs/dev/`)

| Run | Input | Setup | Result | Rating |
|---|---|---|---|---|
| `split-1312/20261213-235935-sample-c` | sample C (the trap: snow-white powder from grey-beige clay) | `pack.yaml` | `not_valid` by screen fail (iron oxide 4.5 % against the snow-white must-have), 6 turns | correct |
| `bench-1412/20261214-002011-p04-…` | P04 sulfur-bentonite fertilizer | `pack.yaml` | `valid_with_changes`, 60 turns, 732 s | 7.5 / 10 |
| `bench-1412/20261214-002011-p06-…` | P06 road-soil stabilizer | `pack.yaml` | `valid_with_changes`, 70 turns; one issue list had repeats (since fixed) | 5.5 / 10 |
| `bench-1412/20261214-002011-p07-…` | P07 pillared-clay catalyst | `pack.yaml` | `valid_with_changes`, 73 turns, payback 74 months | 6 / 10 |
| `bench-1412/20261214-004334-p06-…` | P06, after the fixes | **documents only** | `valid_with_changes`, 62 turns, 751 s, 11 distinct blocking issues; the creator added a geotechnical expert | 7.5 / 10 |
| `bench-1512/20261215-130439-sample-c` | sample C + a buyer brief | documents only | `not_valid` by screen fail (iron oxide 4.5 % against snow-white), 6 turns, 89 s | correct |
| `bench-1512/20261215-130438-sample-b` | sample B + a first-line note + team note "pet-retail channel expert" | documents only | `valid_with_changes`, 64 turns, 680 s, 15 blocking; target 300 t/year read from the attachment | 7 / 10 |
| `bench-1512/20261215-130503-p06-…` | P06 + a site plan | documents only | `valid_with_changes`, 69 turns, 836 s, 18 blocking; payback "2.9 operating months" at full capacity, not demand | 6 / 10 |
| `bench-1512/20261215-130503-p07-…` | P07 + a board note (budget 400 000 USD, no wet chemistry before 2028) | documents only | `valid_with_changes`, 71 turns, 786 s, 19 blocking; the board limit became a data gap and CAPEX was cut to 390 000 USD to fit it; payback 11.1 months (74 on 14.12) | 5.5 / 10 |

| `bench-1512b/20261215-134301-p07-…` | P07 + board note, after the bench fixes | documents only | **`not_valid` by screen fail**: the board's no-wet-chemistry-before-2028 limit, with no reactor, washing or calcination equipment listed; 6 turns, 136 s | user to judge (see decision below) |
| `bench-1512b/20261215-134304-p06-…` | P06 + site plan, after the bench fixes | documents only | `valid_with_changes`, 57 turns, 778 s, 16 blocking; one unlisted machine (big-bag filler); payback **0.7 months** on a 60 000 USD assumed CAPEX, not challenged | – |
| `bench-1512b/20261215-134253-sample-b` | sample B + first-line note + team note, after the bench fixes | documents only | `valid_with_changes`, 60 turns, 810 s, 14 blocking; CAPEX 110 000 USD built from items, over the 60 000 budget and raised as a blocking plan issue; payback "not settled" | – |
| `bench-1512d/20261215-164501-sample-b` | the same, after the 1512c leftovers | documents only | `valid_with_changes`, 67 turns, 813 s, 10 retries (5 for the agent id `market`, fixed after), 13 blocking + 2 from the plan (CAPEX 95 000 USD over the 60 000 budget; price left missing while payback assumes one); 63 numbers, each once; payback 12.3 months | see history |
| `bench-1512e/20261215-174119-sample-b` | the same, after the repeat fixes | documents only | `valid_with_changes`, 53 turns, 731 s, 11 retries, no warnings, 11 blocking + 3 from the plan; ledger 93 numbers, none recorded twice; verdict.json 904 lines, 50 numbers; payback 19.1 months (checked). No regulatory expert in the team: heavy metals not examined | see history |
| `bench-1512f/20261215-181621-sample-b` | the same, after the team guidance and the manager's-figure rule | documents only | `valid_with_changes`, 73 turns, 1164 s, 11 retries (none for "5 kg"; 4 for one dust-collection number the expert could not correct), 14 blocking + 1 from the plan; a safety and regulation expert in the team: heavy metals, microbiology and dust each a blocking data gap; plan mixes the two listed lines (PL-0002 machines at PL-0001's 1 t/h) and leaves two listed machines without their ids; payback 23.2 months (checked) | see history |
| `bench-1512g/20261215-192936-sample-a` | sample A, after the two 1512f fixes | documents only, no attachment or notes | `valid_with_changes`, 67 turns, 723 s, 6 retries, 14 blocking + 1 from the plan (CAPEX 280 000 USD, built from 7 parts, over the 130 000 USD limit); a safety and regulation expert covered food-contact heavy metals, acid residue, microbiology, the Russia and CIS standard and dust; payback 19.4 months (checked). verdict.json names 7 number ids it does not hold (the CAPEX parts) | see history |
| `bench-1512h/20261215-195209-sample-b` | sample B + first-line note + team note, after the 1512f and 1512g fixes | documents only | `valid_with_changes`, 57 turns, 637 s, 9 retries (2 for a capacity target in `t`, as in 1512f), 11 blocking + 1 from the plan (CAPEX 72 000 USD over the 60 000 budget); one line: PL-0001 with PL-0002's mill, mixer and sieve, every listed machine with its id, the packer named as a substitute; no id left unresolved in either file; payback 13.1 months (checked) | see history |
| `bench-1512c/20261215-152900-sample-b` | the same, after the verdict record clean-up | documents only | `valid_with_changes`, 60 turns, 695 s, 5 retries, 16 blocking + 1 from the plan (`plan_blocking_issues`); verdict.json 985 lines, 61 numbers each once; CAPEX 57 000 USD (assumed 45 000 + 12 000 for a packer), payback 1.19 years | see history |
| `bench-1512i/…-p01-…` | P01 face clay mask, no notes or attachments | documents only | `valid_with_changes`, 69 turns, 665 s, 4 retries, 10 blocking; powder route via the listed Raymond mill (40 µm); payback **4.9 months** at full capacity (1.2 million packs/year) while "sales volume missing" is a blocking reason; the capacity mismatch is only a minor plan issue | – |
| `bench-1512i/…-p02-…` | P02 hair and scalp clay | documents only | **`not_valid` by screen fail**, 6 turns, 102 s: the profile's ≤ 90 µm against the GOST 33487-2015 row's ≤ 40 µm (a row for P01) was confirmed `infeasible`, although nine listed Raymond mills grind to 40 µm. **Wrong**: a finer grind is a change, and P01 with the same row passed | wrong |
| `bench-1512i/…-p03-…` | P03 coir mats with bentonite and humate | documents only | `valid_with_changes`, 67 turns, 636 s, 5 retries (one premature `end_phase`), 16 blocking; all 8 plan machines unlisted; payback 21.6 months at full capacity (checked) | – |
| `bench-1512i/…-p05-…` | P05 biodegradable seedling cups | documents only | `valid_with_changes`, 60 turns, 552 s, 4 retries, 18 blocking + 1 from the plan; payback 58.4 months (checked) on 150 000 packs/year against a 1400 t/year (875 000 packs) target; the cost 78.72 RUB/pack recorded twice (t049.n8, t057.n9) and the superseded payback 31.4 months left in `named_numbers` (the correction was written in text, not in `replaces`) | – |
| `bench-1512i/…-p08-…` | P08 bentonite-perlite filter aid | documents only | `valid_with_changes`, 62 turns, 610 s, 6 retries, 18 blocking + 4 from the plan, 21 changes; payback 14.0 months (checked); one finding twice ("Grinding sequence for expanded perlite undefined" and the plan's "Perlite grinding step asserted without a grinding-sequence trial") | – |
| `bench-1512i/…-p09-…` | P09 HVAC filter with Al-PILC | documents only | `valid_with_changes`, 62 turns, 620 s, 3 retries, 11 blocking; 6 unlisted machines; payback 45.5 months on 8 USD/filter net and 70 % of capacity sold (checked) | – |
| `bench-1512j/…-sample-c` | sample C, after the bench-1512i fixes | documents only, no attachment | `not_valid` by screen fail: the critic gave `fixable_by_change` false (iron oxide is a property of the clay, nothing listed whitens it, snow-white is the brief's must-have) | correct |
| `bench-1512j/…-p02-…` | P02, after the fixes | documents only | **`valid_with_changes`**, 58 turns, 605 s, 6 retries, 13 blocking: the screener marked the 40 µm fail `would_stop_idea` false, so it went to the debate; plan on the listed Raymond mill, sales volume 60 000 packs/year (1 % of the stated market) against 36 t/year capacity, payback 15.6 months worked out by code (checked) | fixed |
| `bench-1512j/…-p01-…` | P01, after the fixes | documents only | `valid_with_changes`, 69 turns, 611 s, 3 retries, 16 blocking; sales volume 24 000 packs/year from 0.1 % of the market, the capacity sized to it (2.4 t/year), payback 41.2 months by code (4.9 on full capacity before); cost and CAPEX corrected in the plan, only the new ones in plan.json | fixed |
| `bench-1512j/…-p05-…` | P05, after the fixes | documents only | `valid_with_changes`, 77 turns, 598 s, 5 retries, 20 blocking; sales volume 1 000 000 cups/year from a 2 % share against 60 t/year capacity, payback 99 months by code (checked); 4 plan figures corrected, none of the old ones in plan.json; one assumption (40 g per cup) still recorded twice, in the debate and the plan | fixed |

The 15.12 runs used the `smoke` profile (agents on the free model) and a manager's attachment written for the test; the attachments are described in [handoff-history.md](handoff-history.md#bench-with-attachments-1512). Each run directory holds `verdict.json`, `plan.json` (none after a screen fail), `agent_log.jsonl`, `brief.md`, `roster.json` and `state.json`. The full analysis of each run is in [handoff-history.md](handoff-history.md#benchmark-of-untested-profiles-1412).

## What is done

| Area | State | Where |
|---|---|---|
| Speaking model | Sequential and chair-led, with questions routed by a decision model (the chair routes when unsure) and caps per phase | [speaking-model.md](speaking-model.md), [run-lifecycle.md](run-lifecycle.md) |
| Inputs | `PUT /environment`, `POST /runs` with prompt, team notes and attachments; leak guard; no team configuration file (removed 16.12) | [environment-and-prompt.md](environment-and-prompt.md) |
| Bootstrap | One team per run; speaking order, plan owners and sources set by the creator and checked by code; the creator reads the team guidance ([config/team_guidance.md](../config/team_guidance.md)) and must name an expert for each area it lists, safety and regulation included (`coverage`); `ROSTER_CONTRACT = 2026-12-15.sales-volume` | [bootstrap.md](bootstrap.md) |
| Screen | Checks per expert, each in its own area, one check per constraint. Code opens one issue per failed or unknown check (blocking or minor by the expert's `would_stop_idea`, which counts only properties the use depends on). The critic confirms fails and merges one finding seen by two screeners | [run-lifecycle.md](run-lifecycle.md#screen) |
| Debate and verdict | Issues with statuses. The critic's final review settles them, merges repeats (`duplicates`) and must give at least one reason. Code sets the label. The chair's reasons cite each issue once; a reason that rules the idea out rests on a fact or inference | [run-lifecycle.md](run-lifecycle.md), [turn-layer.md](turn-layer.md) |
| Plan | Typed plan fields with owners; money estimates may rest on general industry knowledge, labelled as such; every figure is a labelled number | [run-lifecycle.md](run-lifecycle.md#plan) |
| Outputs | The brief's four files; no bare numbers (code guard); verdict.json writes each number once (`numbers`) and cites it by id elsewhere, a repeated figure under its earliest id and a corrected one as its correction; positions name no issues (the reasons do); what the plan left blocking is in verdict.json too; a one-page `brief.md` with a short title | [run-lifecycle.md](run-lifecycle.md#outputs) |
| Checks on agent replies | Units in words, no internal ids or team words ("pack") in public texts, figures in texts must be cited numbers, no counting of names into numbers, word caps. Slips with a clear intent are fixed in code (`normalize_message`) instead of costing a retry, for example an issue opened twice by one agent becomes a note. An issue carries the numbers its detail states; a data gap cites its missing value; near-duplicate issues and missing numbers are sent back (`soft:` problems, accepted on the last attempt). The ledger keeps a figure recorded again under its first id, and a number can correct another (`replaces`). Experts see the numbers and other areas' issues recorded since their last turn | [turn-layer.md](turn-layer.md) |
| Tests | 72 offline tests with a fake provider: phases, checks, merges, the money chain, outputs, API | [tests/test_orchestrator.py](../tests/test_orchestrator.py) |

### Fixed on 13.–15.12 (details in the history)

- **The leak.** Before the split, every agent saw `05_sample_inputs.md`, which says Idea C is a trap. Every result from before 13.12 evening is a baseline only.
- **Repeated findings.**
  - One finding used to be stored several times: as a screen check, as an issue, as each expert's copy of a number. Now there is one record per finding.
  - Two experts recording the same finding: the critic merges them in the screen and in its final review.
  - One expert opening its issues again after a question: the repeat is folded into a note.
- **Format problems the user found.** Units written as "1"; ids inside texts; the internal word "pack"; names counted into numbers ("1 market"); a paragraph as the brief's title.
- **Title and plan choices (15.12, offline only).** The intake rejects a brief title that names the input id or a file name, and the heading drops one wherever it stands. A capacity target must be an output per day, week, month or year, and neither it nor `price_per_unit` can be a `fact` unless the prompt or an attachment gives it (P06 had PL-0002's 10 t/h as a `fact` target). See [handoff-history.md](handoff-history.md#brief-title-and-plan-choices-1512).
- **"Not for this company" (decided 15.12: option C).** The label keeps its rule: `not_valid` only when a fact rules the idea out. Instead, the brief says under the verdict how far the company is from making the product: the new capabilities it must add (a new change type, `new_capability`), the other work counted by type, and the plan's payback. Rejected: mapping "not for us" to `not_valid` (option A) and a fourth label (option B). See [handoff-history.md](handoff-history.md#how-far-the-company-is-1512).

## Decisions waiting for the user

0. **A manager's limit at the screen (15.12).** With the new rule that the manager's limits are given, P07 with the board note ends `not_valid` at the screen: the critic confirmed "no wet chemistry before 2028" as a hard constraint. Option C said the label should not say "not for this company". Either accept it (a limit the manager states is a hard constraint, like sample C's snow-white must-have) or keep such limits out of the screen, as standing issues the "how far" line shows.

1. **Deliverable setup:**
   - which model profile to use (smoke is free but weak; dev is paid);
   - whether to pass the bentonite team notes ([team_notes/bentonite.md](../team_notes/bentonite.md)) or run on the documents only. (Decided 16.12: no `pack.yaml`; it was removed.)
2. **Plan money questions** (open since 13.12):
   - whether `price_per_unit` must always be the producer (ex-works) price;
   - whether a plan-phase problem, such as CAPEX over the idea's own limit, may change the label (today it cannot).
3. **Skipping the chair's moderation after a quiet turn** (a wall-time saving). This changes the design: the chair would no longer see every turn as it happens.
4. **Commit** the working tree.

## Checks still to make

Every check below needs a real run, and **every run needs the user's approval**: runs make API calls.

### Checks of things built but not yet seen working

- [x] **Sample C without `pack.yaml`** (15.12): `not_valid` by screen fail in 6 turns, with a buyer brief attached.
- [x] **The brief title** (15.12): four clean headings, no title retries, no warnings.
- [x] **Capacity target and price as choices** (15.12): P06 121.6 t/day and P07 12.8 t/day as inferences from a line's rate, hours and utilisation; sample B 300 t/year as a `fact` read from the attachment. Three retries in all: one unit (`t`), two because the planner wrote the hours and utilisation into `why` instead of the number's explanation.
- [x] **Team notes and attachments** through the CLI (15.12): figures from the attachments are cited as `attachments/<name>` facts; the "pet-retail channel" note became the market expert's role, and `team_notes_not_followed` is empty. Not yet through `POST /runs`.
- [x] **The "how far the company is" line, after the 15.12 fixes** (bench-1512b). Sample B: CAPEX 110 000 USD built from items, the overrun a blocking plan issue, payback "not settled". P06: one unlisted machine counted; its payback of 0.7 months on an assumed 60 000 USD CAPEX went unchallenged (still open, see below). P07 ended at the screen on the board's limit (decision 0).
- [x] **The verdict record clean-up** (bench-1512c, sample B). Numbers once, every id resolves; `against_agent`; the plan's blocking issue in `plan_blocking_issues`; every issue carries numbers, every data gap a missing one; the proven packaging bottleneck stays `open`; no warnings, 5 retries (2 turns had `soft:` problems). It also showed three faults, fixed after the run (offline, 61 tests): a screen check repeating check 0 was never flagged (the Armenia and Georgia regulation issues stayed two), the missing-number repeat check called retail and wholesale prices one value, and the budget, bag size and volume were listed twice (prompt and attachment). See [handoff-history.md](handoff-history.md#rerun-after-the-verdict-record-clean-up-1512).
- [x] **The leftovers of bench 1512c, fixed after it** (checked in bench-1512d, see the history): an update adds to its issue only the numbers its status rests on; identical inferences are one figure; a missing number held whole in another's label is a repeat; issue texts are checked for hedges and for bookkeeping words; positions and the critic's opinion list only numbers their issues lack; a number's label names what it measures (instruction only).
- [x] **The repeat fixes, built after bench-1512d** (bench-1512e, sample B): 18 expert turns got the list of numbers recorded by others and 14 the other areas' issues; no figure was recorded twice (93 numbers, 107 in 1512d), so the ledger's reuse rule never had to act; no issue repeats another (the critic merged none); 6 corrections, 5 of them the cost expert revising its own cost chain in the plan, and verdict.json cites only the corrections; no "data missing" and no ids in the brief's texts. 20 % fewer prompt tokens than 1512d. See [handoff-history.md](handoff-history.md#rerun-after-the-repeat-fixes-1512).
- [x] **A team without a safety or regulatory expert** (bench-1512e). Built after: the team guidance file and its `coverage` check. Seen in bench-1512f: the creator named a `safety_regulation` expert (screen, debate, plan); heavy metals and microbiology, the cat-litter standard and certification in Armenia and Georgia, and dust for cats and handlers each became a blocking data gap with a lab test or a regulatory step. Its first roster reply was a 1-agent stub, rejected and retried.
- [x] **A manager's figure written with its unit needs no citation** (built after bench-1512e). Seen in bench-1512f: no retry for "5 kg" (5 of 11 in 1512e); still 11 retries, see the two items below.
- [x] **A missing number could not be corrected** (bench-1512f): the duplicate-missing check ran even on a number that sets `replaces`, so the expert was sent back 4 times to "cite t021.n1". Built after (offline): a correction is not a repeat, a corrected gap no longer counts, and the message names `replaces`. Seen in bench-1512g and 1512h: no retry of this kind (no gap needed correcting).
- [x] **A listed machine named in the plan without its id** (bench-1512f): the plan listed the disc pelletizer and the automatic packaging machine with `data_id` null although the documents list them. Built after (offline): such a machine is sent back (`soft:`) with the row ids. Seen in bench-1512h: every listed machine carries its id and the packer the documents lack is named as a different machine ("Packaging Machine 5 kg PE"), with no retry; in 1512g the four machines without an id are in no document.
- [x] **Number ids an output names but does not hold** (seen in bench-1512e, 1512f and 1512g): a number's `source` or explanation named other ledger ids (the CAPEX's parts, an exchange rate) that verdict.json's `numbers` list and plan.json's embedded numbers did not hold (1512g: 7 in verdict.json, 20 in plan.json). Fixed (offline, 66 tests): verdict.json lists them after the cited numbers, plan.json in `named_numbers`, and a corrected id in those texts is written as its correction; applied to the saved outputs of 1512e, 1512f and 1512g, it leaves no id unresolved. Seen in bench-1512h: verdict.json holds 44 numbers and plan.json 2 in `named_numbers`, with no id left unresolved.
- [ ] **P06's payback of 0.7 months** (bench-1512b) rests on a CAPEX assumed for a big-bag filler alone; nobody challenged it. Not fixed.
- [ ] **The screen merge on an idea that passes the screen,** and the final-review merge on a second idea. Only P06 has shown the final-review merge.

### Built after the 15.12 bench (run in bench-1512b)

All five proposals, approved by the user, are built and were rerun on three prompts (bench-1512b, see the run table); see [handoff-history.md](handoff-history.md#fixes-after-the-1512-bench).

1. The "how far" line counts the plan's machines that no document lists (`data_id` null) and says "no new capability named" instead of "the work uses what the company has".
2. While a blocking plan issue stands, the line says "Payback in the plan: not settled"; otherwise it names the assumed inputs the payback rests on.
3. A CAPEX `assumption` whose `source` cites the manager's spending limit (a `fact` from the prompt or an attachment labelled budget, limit, ceiling, maximum or up to) is refused.
4. A shared rule: what the manager states about the company (a budget, a date, a process it will not add) is given, and a machine or process the company's equipment documents do not list is one it lacks, not missing data.
5. The per-period target error says the hours and utilisation go in the number's explanation, not in `why`.

### Built after bench 1512i

The user asked for general fixes to the four problems bench 1512i showed, then approved them. Tested offline (72 tests) and rerun on sample C, P02, P01 and P05 (bench-1512j in the run table): C still ends at the screen, P02 reaches the debate and a plan, every payback is worked out by code from a demand-based volume, and no superseded number reaches the outputs. The plan critic merged no issue in these runs, so fix 4 is tested offline only.

1. **A spec the company can change does not end the run at the screen.** Code fails the screen only on a `fail` check whose `would_stop_idea` is true (P02's own screener had marked its 90 µm against 40 µm fail false); any other fail stays a blocking issue for the debate. The critic's fail review has a new field, `fixable_by_change`, and code confirms a fail only when `confirmed` is true and `fixable_by_change` is false. The critic's task says that a gap between the product's own specification and a standard is met by changing the specification when the listed or buyable equipment can make it.
2. **Code works out the money.** A new plan field, `sales_volume` (units sold per year or month: demand, never the capacity target), replaces `payback_months`. Code computes the payback as CAPEX / ((price − cost) × sales volume) × 12 ([money.py](../src/tai/run/money.py)), or writes it `missing` with the reason. Before that, code checks that the cost is per the price's unit and in its currency, that the volume counts the price's unit per year or month (`t/year` converts against a price per kg), and that CAPEX is in the price's currency. A sales volume that cites the capacity target or equals it is sent back. These are `soft:` problems, reported to whoever sets either field. The brief's table has a sales-volume row, and the "how far" line says "not worked out (…)" when code could not compute the payback. `ROSTER_CONTRACT` is now `2026-12-15.sales-volume`, and the bentonite pack (removed 16.12; now the team notes) gives `sales_volume` to `market_pricing`.
3. **A plan field set again supersedes its old number.** Code keeps each plan field's latest value (`RunState.plan_fields`). When a revision puts a new number in a field, the old number is corrected by it (`replaced_by`), within one unit, and a fact only by a fact. P05's superseded payback and its cost recorded twice would no longer reach plan.json.
4. **The plan critic merges repeats.** Both plan reviews get the issues still standing from before the plan, with the rule to cite them rather than open them again, and may give `duplicates`. Only an issue opened in the plan can be merged, into the earlier one, which keeps its severity.
5. **Small:** the brief writes "1 mat/pack" (a count of one in the singular) and large values with thousands separators.

### Built after reading the rerun's sample B verdict.json (offline only)

The user asked for inconsistencies, repeats, wrong fields and meaningless content in `bench-1512b/…-sample-b/verdict.json`; all the fixes were approved. Tested offline (61 tests at the time) and run in bench-1512c. Details in [handoff-history.md](handoff-history.md#verdict-record-clean-up-1512).

1. verdict.json writes each number once, in a top-level `numbers` list, and cites it by id everywhere else; id lists are on one line. Re-rendered from the saved state, that verdict went from 1706 lines (133 number objects for 37 numbers) to 744; brief.md is unchanged.
2. Issue entries say `against_agent` (the expert whose work it concerns) instead of `area`, which read as the topic.
3. `plan_blocking_issues`: verdict.json is written again after the plan, with the blocking issues the plan left standing (sample B's CAPEX over the budget was only in plan.json).
4. Issues carry numbers: `issues_opened` has `number_ids`, a figure in an issue's detail (or a screen check's evidence) must be one of them, and `data_gap`/`infeasible` updates add theirs to the issue.
5. A data gap cites its `missing` number (an unknown screen check too); a problem the figures already show stays open or answered.
6. Repeats are sent back: an idea issue whose title shares two thirds of its words with another's, a missing number whose label is that close to one in the ledger.
7. Words about the team's procedure ("invented", "suitability pass", "screen check") are refused in public texts.
8. Code fixes: a number's source or explanation naming its neighbour by short id (`n3`) gets the ledger id; `t per year` becomes `t/year`; "Data missing —" is dropped from a missing number's explanation.
9. Instructions only: one kind of work per change (a quote, a lab test and a survey are three changes), one topic per reason, no colour acceptability in "index points".

Problems 5 and 6 are `soft:` problems: retried, and accepted on the last attempt like wording problems, so they cannot fail a chair turn.

### Built after bench 1512d: where the repeats come from (run in bench-1512e)

The user asked why the repeats in 1512d's records appear at harness level, then approved the fixes. Tested offline (62 tests) and checked in bench-1512e (see the checklist above). Details in [handoff-history.md](handoff-history.md#where-the-repeats-come-from-1512).

1. **Experts see what the others recorded.** Each expert's turn lists the numbers other agents added since its last turn and the titles of the other areas' idea issues it has not seen ("do not raise these again"); its first message gives the brief's numbers with their values. Before, an expert saw only what the chair cited, and the rules asked it to reuse ids it could not see.
2. **The ledger reuses ids.** A number recorded again keeps the first id: a manager's figure, a document fact from the same row (`PL-0001`), or an inference with the same value from the same numbers. Replayed on 1512d's ledger: 6 of 107 numbers, all the real repeats; different figures of one value stay apart.
3. **Corrections.** A number with `replaces` corrects an earlier one (same unit; a fact only by a fact): issues and later citations move to it, and the outputs cite it. 1512d's cost of 1.4 USD/bag (its parts add up to 1.253) stayed on three issues after the critic recorded the right sum.
4. **Smaller:** positions in verdict.json name no issues (the reasons do); a screen check's evidence loses "data missing —" (it became I2's and I3's detail); the brief's texts name no number ids ("Bag size is stated in numbers n2").

Not changed, by design: the reasons, the changes and the critic's opinion still group the same blocking issues for their own questions; the critic gives its opinion before the chair decides, so it stays whole. Missing values still cannot be compared by code; the repeat check on their labels stays lexical.

### Checks of ideas not yet run with the current code

- [x] Samples A and B (bench-1512g, 1512h) and profiles P01, P02, P03, P05, P08 and P09 (bench-1512i, documents only, smoke profile, run in parallel). P04 and P07 were run with `pack.yaml` before the latest fixes.
- [ ] One full set on the **deliverable profile** (dev or prod), once the user picks it. The free endpoint stalls at times. Expect skipped expert turns there, not on a paid model.

### Checks of output quality after every run

- [ ] `TurnRecord.warnings` in `state.json`. A wording problem is accepted on the last attempt and kept there, so it can reach the outputs.
- [ ] `blocking_issues` and `minor_issues` for findings that are still the same. The critic merges only what it notices.
- [ ] Number kinds in fields code does not check. Code now refuses a `fact` capacity target or price unless the prompt or an attachment gives it (15.12); other plan figures, such as the cost per unit or a step's temperature, can still be mislabelled.
- [ ] Hand-check the payback arithmetic. It was correct in all four 14.12 plans, but code does not compute it yet.
- [ ] `brief.md` fits one page when printed (never checked on paper).
- [ ] The roster: read the role prompts of a new team once. Paraphrased process rules can slip into them.

### Checks of the brief's requirements before delivery

- [ ] The README explains **how to add a new agent** (required by the brief; not written yet).
- [ ] **Repeatability.** Run one idea twice and list what differs (label, blocking issues, change types). The brief asks the report to explain the difference. No seed is used (the user's decision of 13.12).
- [ ] No input file is in the environment (`GET /environment` lists the files), and `data/` is not committed.

## Optimizations to make

Ordered by value for the deadline.

1. **Verdict discrimination.** The label still cannot separate "fix a few gaps" from "a different business"; by the user's decision of 15.12 it does not have to, and the brief's "how far the company is" line carries the difference. Left: check on P07 that the chair types missing processes as `new_capability`.
2. **Fewer blocking issues per verdict.** The latest runs list 11–13: "valid only after 13 blocking issues are settled" reads badly, and several are one root cause, such as "no target market named" behind market size, price and certification. Options:
   - group the issues by root cause in `brief.md` (code only);
   - ask the critic to fold consequences into their cause in its final review;
   - tighten `would_stop_idea` and the debate's severity rule.
3. **Retries.** There were 3–7 extra attempts per debated run (5–10 % of turns). The causes seen in the 14.12 runs:
   - **"in the pack":** the data itself says "this pack". A rule now tells agents to say "the documents", but it still happened once.
   - **Ids written into texts.**
   - **Figures in texts that are not cited numbers.**
   - **An invented equipment `data_id`.**
   - **A premature `end_phase`.**
   - **One reply cut off at 8000 tokens** (a plan draft).

   Most of these could be normalized in code instead of retried. The [retry-free harness plan](harness-determinism.md#implementation-order) has the full design; its steps 1–6 are not built. Drop the turn retry only once runs show 0–1 retries.
4. **Code computes and checks numbers** (not started). Payback, price per kg and currency conversion done by code; competitor prices read from the cited CSV rows; each `fact` value checked against the cited file.
5. **Wall time.** A debated run takes 12–14 minutes on the free profile, with 60–73 turns, about a third of them chair moderations. Options:
   - skip moderation after a quiet turn (decision 4);
   - measure prompt-cache hits on the dev profile (does a step change drop the cache?);
   - revisit the caps.
6. **Cost reporting.** The brief shows `$0.0000` on the free profile. Unknown cost should be reported as unknown, and the bootstrap and routing calls should be counted (harness plan, step 1).
7. **Roster hygiene** (harness plan, step 2). Bind a saved roster to the environment hash and the catalog, and check owners, order and capacity before the first model call.
8. **Smaller leftovers:**
   - `missing_data` in `verdict.json` lists only the missing numbers that reasons cite; the rest sit inside the issues;
   - `brief.md` has no section for open minor issues;
   - binary attachments (PDF, xlsx) are not supported;
   - the leak guard finds only the prompt itself, not a paraphrase.

## Still to do

In order:

1. Get the user's decisions above, at least 0 and 1.
2. Done on 15.12: samples A (bench-1512g) and B (bench-1512h) ran with all fixes. Left from them: a capacity target first given in `t` (2 retries in each of 1512f and 1512h), a consequence raised as its own blocking issue ("Payback and margin cannot be assessed" next to the cost and line-price gaps), cost per unit in `USD/bag` next to a price in `USD/5 kg bag`.
3. Write the README section on adding an agent. The bench-1512i problems are fixed (offline, 72 tests; see [Built after bench 1512i](#built-after-bench-1512i)); left from that bench: the brief's cost and price may still name the unit differently (`USD/pack` against `USD/100 g pack`; code accepts the same last word), and an expert may lean `not_valid` on missing data alone (not checked).
4. **One real-model run with the team notes** (since the domain packs were removed, 16.12): bootstrap with `--team-notes @team_notes/bentonite.md` and check that the creator gives the five experts, their phases, sources and plan owners, or reports in `team_notes_not_followed` why not.
5. **Deliverable runs:** ideas A, B, C and P01–P09 with `--deliver`, on the profile the user picks. Commit the four files in each `outputs/<input_id>/`; `trace/` stays gitignored because `state.json` quotes the confidential data.
6. Run the repeatability check and write its explanation. Without the pack, nothing in code keeps the team the same between runs; only the team notes do.
7. If time allows: optimizations 2–4.

## How to run

```bash
set -a; source .env; set +a      # OPENROUTER_API_KEY, AGENT_CREATOR_MODEL, AGENT_MODEL_PROFILE (smoke | dev | prod)
uv run pytest                    # offline, no API calls

# CLI. The environment defaults to data/02_raw_material.md, data/03_equipment, data/04_market.
# Add --team-notes @team_notes/bentonite.md for the five usual bentonite experts.
uv run python scripts/run_idea.py --idea sample:C
uv run python scripts/run_idea.py --idea sample:B --team-notes "I want a pet-retail channel expert"
uv run python scripts/run_idea.py --idea P01 --deliver   # writes outputs/P01/ (+ trace/, gitignored)

# Server. Runs go to TAI_RUNS_DIR (default outputs/dev).
TAI_RUNS_DIR=outputs/dev/<folder> uv run uvicorn tai.api.app:app --port 8000
uv run python scripts/push_environment.py --name bentonite  # the documents only
curl -X POST localhost:8000/runs -H 'content-type: application/json' -d '{"prompt": "...", "input_id": "P06"}'
curl localhost:8000/runs/<run_id>                        # status; the files are in the run directory
```

`TAI_ROUTER_MODEL` (default `perplexity/pplx-decider-v1.3:free`; `off` disables it) and `TAI_ROUTER_THRESHOLD` (default 0.6) control question routing. API reference: the root [README](../README.md).

## Gotchas

- **Never put the inputs into the environment:** `data/01_product_profiles/`, `data/05_sample_inputs.md`, `data/README.md`. The server catches the prompt itself but not another input next to it.
- **A failing chair turn fails the run.** A failing expert or critic turn is skipped. Watch the chair's rejected attempts in `TurnRecord.errors`.
- **Bump `ROSTER_CONTRACT`** in [roster.py](../src/tai/bootstrap/roster.py) when a process change makes older role prompts wrong. Older rosters are then refused.
- **Message pools only grow.** Editing an earlier message breaks prompt caching.
- **The free endpoint stalls.** It can hold a call for minutes and then return a 504 inside a 200. The 180 s deadline bounds this.
- **Old `state.json` files** (before 13.12) do not load. Read them as plain JSON.
- **Never hand-edit `outputs/`.** Fix the system and run again.
- **No bare numbers in `verdict.json` or `plan.json`.**
- **OpenRouter only.** Never contact the companies or suppliers named in the data.
