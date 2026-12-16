# Current state: what the runs show

**Label names:** these runs used `conditional`, which is now `valid_with_changes` (the brief's name), and their output files have the old format.

**These measurements are of the old speaking model** (concurrent steps, `needs`, votes, one shared transcript), which the sequential, chair-led model ([speaking-model.md](speaking-model.md)) has replaced. They are the baseline that the first runs of the new model were compared with (see [handoff.md](handoff-history.md#first-smoke-runs-1312) and [the analysis of those runs](handoff-history.md#output-format-and-the-verdict-rule-1312)). The runs in the new output format are measured in [handoff.md](handoff-history.md#smoke-run-of-the-new-format-1312).

Everything on this page is measured from the run dirs in `outputs/dev/` (gitignored) at commit `4db158a`. The runs used the **smoke profile**: one roster, every agent on `meta/muse-ember-1.1:free`, with deepseek as the creator. Numbers like these depend on the model, so recheck them on the dev or prod profile before acting on them. The measuring scripts read `state.json`, `roster.json` and the output files. Nothing on this page quotes the confidential data.

## Inventory of `outputs/dev/`

| Run dirs | What they are |
|----------|---------------|
| `20261213-084601`, `-084635`, `-084810` (sample C, 3 dirs) | Early partial runs (1–4 turns, intake and screen only) from before the issue-`title` fix. They have no `roster.json` and use an older state schema (no `status` field, so `RunState.load` would report them as `running`). Safe to delete. |
| `20261213-090503-sample-c` … `-092120-p09-…` (12) | The smoke acceptance set: samples A, B and C, and profiles P01–P09. All `done`. |

There are no deliverable runs yet: nothing in `outputs/` outside `dev/`.

## Results

| Idea | Verdict (method) | Turns | Prompt + completion tokens | Wall time | Issues (open blocking at end) | Ledger numbers (missing) | Requests |
|------|------------------|-------|----------------------------|-----------|-------------------------------|--------------------------|----------|
| sample C | not_valid (screen_fail) | 5 | 21K + 12K | 52 s | 4 (1) | 16 (7) | 0 |
| P02 | not_valid (screen_fail) | 5 | 40K + 16K | 70 s | 8 (2) | 36 (6) | 0 |
| P01 | not_valid (tally) | 39 | 1.17M + 90K | 223 s | 35 (13) | 113 (47) | 6 |
| sample A | conditional | 55 | 1.70M + 115K | 295 s | 35 (12) | 88 (48) | 10 |
| sample B | conditional | 50 | 1.50M + 105K | 257 s | 41 (14) | 88 (42) | 6 |
| P03 | conditional | 53 | 1.86M + 115K | 287 s | 43 (11) | 103 (54) | 9 |
| P04 | conditional | 54 | 1.94M + 125K | 269 s | 54 (16) | 136 (57) | 9 |
| P05 | conditional | 52 | 1.72M + 119K | 267 s | 47 (13) | 102 (71) | 7 |
| P06 | conditional | 50 | 1.48M + 108K | 239 s | 40 (14) | 92 (49) | 6 |
| P07 | conditional | 49 | 1.48M + 103K | 274 s | 34 (10) | 93 (53) | 6 |
| P08 | conditional | 50 | 1.72M + 114K | 290 s | 48 (14) | 129 (50) | 5 |
| P09 | conditional | 47 | 1.36M + 106K | 280 s | 38 (11) | 76 (41) | 4 |

The two screen fails:

- **Sample C:** `raw_material` failed the colour requirement, citing a ledger fact from `data/02_raw_material.md`. The critic confirmed it.
- **P02:** `regulatory_compliance` failed a particle-size requirement of a cosmetics standard, and the critic confirmed it.

P01 is the only tally `not_valid`: `market_pricing` and `unit_economics` voted `not_valid`, each citing 3 open blocking issues, which is a sourced veto.

Robustness:

- Every one of the 12 runs finished, with no failed turns, no skipped turns and no dropped requests.
- Turns needing more than one attempt: 0–3 per run. The causes were:
  - `needs` aimed at `chair` (sample A ×3, P01 ×2)
  - `against_agent` written as `"process_equipment and raw_material"` (P03)
  - a `missing` number with a value, or a value-less number not marked `missing` (P05, P08)
  - a cut-off at `max_tokens` of 6000 and 10000 (P06, P09), recovered by doubling the budget
- No cap was ever hit.

The cost recorded is $0 because the model is free. An **estimate** (inference from the token counts and the catalog prices):

- dev profile (deepseek, $0.02 per M input, $0.20 per M output): about $0.04 + $0.02, so roughly **$0.06 per full run**
- prod: if every prompt token were billed at $1.43–2.00 per M (qwen4-max to gpt-6.2-sol input), input alone would be **$2–4 per full run**

A real prod roster mixes tiers, so its cost falls between the two.

## Where the tokens go

Prompt tokens by phase, P04 (other full runs look the same):

| intake | screen | debate | verdict | plan |
|--------|--------|--------|---------|------|
| 3K (<1%) | 13K (<1%) | 932K (47%) | 36K (2%) | 959K (49%) |

How the prompt grows over the run (P04, prompt tokens per attempt):

| Turn | Step | Prompt tokens |
|------|------|---------------|
| t001 | intake/normalize | 3.0K |
| t008 | debate/openings | 9.9K |
| t012 | debate/rounds | 20.9K |
| t021 | debate/rounds | 41.9K |
| t031 | debate/votes | 36.3K |
| t039 | plan/drafts | 54.2K |
| t049 | plan/revise | 55.5K |

The largest single prompt in the 12 runs is 58–70K tokens. The previous handoff (`0ff5c39:docs/handoff.md`) quoted up to 86K from earlier runs. Completion tokens are about 6% of the total, so **cost and latency are dominated by input**.

### What a late prompt is made of

The user message was rebuilt with the real `build_user_message` from P04's final state (so it is slightly larger than any prompt actually sent):

| Section | market_pricing plan/revise | critic plan/critic_review | chair plan/assemble |
|---------|---------------------------|---------------------------|---------------------|
| Task, header, rules | 1.3K chars | 1.4K | 1.4K |
| The idea + brief | 11.9K (4%) | 11.9K (4%) | 11.9K (5%) |
| Documents | 50.3K (17%) | 60.2K (20%) | 3.4K (1%) |
| Number ledger (136 entries) | 28.5K (10%) | 28.5K (9%) | 28.5K (12%) |
| Open + resolved issues | 17.2K (6%) | 17.2K (6%) | 17.2K (7%) |
| **Earlier turns** | **180.9K (61%)** | **180.9K (59%)** | **180.9K (73%)** |
| Total | 293K chars ≈ 73K tokens | 303K ≈ 76K | 246K ≈ 62K |

The system prompt adds about 1.2K characters and the JSON schema 3–4K.

- One data file, `competitor_products.csv` at about 44K characters, is most of `market_pricing`'s documents. It is resent in each of that agent's ~11 turns, and also to the critic.
- The ledger has 136 entries with 128 distinct labels, so exact duplicates are rare. Most entries are `missing` placeholders that different agents raised separately.

## Time

- Full runs take 4–5 minutes. P04 split by phase: intake 12 s, screen 20 s, debate 135 s, verdict 10 s, plan 92 s.
- Mean turn latency is 9–15 s per agent, and the critic is the slowest (15–19 s; high effort, the largest prompt).
- The critical path is about 18 sequential model calls (critic and chair turns, and each concurrent expert wave waits for its slowest member), plus answer waves.

## Quality observations

1. **The verdict barely separates ideas.** 9 of 12 runs are `conditional`, and in each of them every expert voted `conditional`. Each run ended with 10–16 blocking issues open. Most are "data missing": no price, no lab test, no standard named. More data could fix them, but they are marked `blocking`, so the debate never closes them. Since 13.12 code sets the label from the issue list, and missing data that blocks the idea gives `valid_with_changes` with a change needed (see [handoff.md](handoff-history.md#output-format-and-the-verdict-rule-1312)).
2. **The debate never ends early.** In all 10 debated runs, all 3 rounds ran (18 round turns), because some blocking issue was always open. Every expert spoke in every round, whether or not an open issue concerned it.
3. **The ledger is mostly `missing`.** 41–71 of 76–136 numbers per run are `missing`, inference is rare (1–16), and assumptions are almost never used (1 in all 12 runs). The agents follow "invent nothing" so strictly that `unit_economics` has almost nothing to compute with, and its votes cite 3–6 blocking issues, usually the most of any expert.
4. **The critic is the most active issue opener** (9–18 issues per run), but in the debate it has no structured payload, and in the plan it gets one review pass with no re-review after `revise`.
5. **Chair wording.** In sample A, `plan.summary` begins "Assemble the sections as …". It describes the assembly instead of summarising the plan. The field description ("The plan in a few sentences.") does not stop this.
6. **The outputs are well-formed.** Every `verdict.json` and `plan.json` passed the bare-number guard. Every number in them is a full ledger entry, and the reasons cite ledger ids.
