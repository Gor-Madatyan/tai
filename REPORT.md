# Report: an AI team that judges bentonite product ideas

## Design (current state)

A generic engine with two inputs: the **environment** (the company's reference documents, pushed once) and the manager's **prompt** (prose, with optional team notes and text attachments). The ideas to be judged never enter the environment, so the evaluation stays fair. All model calls go through OpenRouter.

- **Team per run.** A creator LLM reads both inputs and designs 4–7 experts for that idea (raw material, process and equipment, market and pricing, safety and regulation, and so on). Code fixes only the size, the chair and the critic. General notes on picking a team (`team_notes/general.md`) and a team guidance file steer the choice. There is no pack or team config file.
- **Process.** Code is a state machine: intake → screen → debate → verdict → plan. Agents speak one at a time. The chair moderates inside a phase, and code checks each of its choices. Experts know only the chair; the chair and critic see every turn.
- **Code decides what must not drift.** It sets the verdict label (`valid`, `valid_with_changes`, `not_valid`) from the issue list, and works out the payback from price, sales volume, cost and CAPEX. Every number is `{value, unit, kind, source}` (fact, inference, assumption, missing), and the writers refuse any bare number.
- **Output.** `verdict.json`, `plan.json` (not for `not_valid`), `agent_log.jsonl` and a one-page `brief.md`. It runs from a web interface, an HTTP API, a CLI or Docker.

## What worked

- **The snow-white trap.** Sample C asks for a snow-white powder from grey-beige clay. The team ends `not_valid` at the screen in 6 turns and under 2½ minutes, because the critic judged that nothing listed can remove the iron oxide.
- **A critic that tells a hard stop from a fixable gap.** A spec the company can change by buying or using listed equipment goes to the debate instead of ending the run.
- **Money worked out by code.** Agents had computed payback on full capacity instead of on demand (P01: 4.9 months, then 41.2 once demand was used). Code now works it out, and refuses a "sales volume" that merely repeats the capacity target.
- **Append-only message pools.** Each agent's prompt starts with its previous prompt, so the provider's cache stays valid across a 70-turn run. A test checks it after every turn.

## What didn't, and why

- **A good idea killed at the screen (P02, hair and scalp clay).** The profile asked for ≤ 90 µm, a standard row said ≤ 40 µm, and the critic confirmed `infeasible`, although nine listed Raymond mills grind to 40 µm. The same row had passed for P01: a gap between spec and standard is a change to make, not a flaw of the product. Fix: the critic now gives `fixable_by_change`, and code confirms a fail only when it is false. P02 then finished `valid_with_changes`.
- **Models that think and never answer.** Two reasoning models spent their whole output budget thinking and returned no text, even at 8K, 16K and 32K tokens. Doubling the budget did not help. The reasoning was thrown away, so we could not see why it looped. Now a retry also lowers the reasoning effort, and the reasoning text and every turn are kept. Not yet confirmed on a real run.
- **A plan lost to one planner (P01, dev).** A planner's section was rejected, its retry was cut off, and the next retry no longer saw why it had been rejected, so it repeated the mistake (prices it had worked out, listed as competitor prices; equipment ids like "not listed"). One missing section cancels the whole plan. Fix: retries keep the rejection's problems, and code fixes those slips itself. Not yet rerun.
- **Too many blocking issues.** A verdict lists 10–20, and several share one root cause ("no target market named" behind size, price and certification). Grouping by cause is still to do.
- **An unchallenged payback.** P06 showed a payback of 0.7 months, resting on a CAPEX one agent had assumed. Nobody questioned it, so code checking each number against its cited row is next.

## Cost per run

A large, successful run on the **dev** profile (about 70 turns, `valid_with_changes`) costs about **$0.17**. The **prod** profile has not been tested, so its cost is unknown.
