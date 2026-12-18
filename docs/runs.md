# Runs so far

All runs are dev runs under `outputs/dev/` (`outputs/` is gitignored). Each directory holds the four outputs (no `plan.json` after a screen fail), `roster.json` and `state.json`. **No deliverable run exists yet.**

Every run up to 16.12 used the free **smoke** profile: agents on `meta/muse-ember-1.1:free` (since 16.12 the free Meta model is gone: see the [handoff](handoff.md) for the current models; no run has used them yet), with `deepseek/deepseek-v4.1-flash-1017` as the creator. The paid dev and prod profiles have not been run with the current code. Results from before the environment split (13.12 evening) are a baseline only, because every agent could see the sample answer key.

The analysis of each run, and the fixes it led to, are in [history/](history/README.md). Bench folders are named by date and letter (`bench-1512c` is the third bench of 15.12).

## Dev runs (18.12)

From the local web server on the dev profile, on code older than 16.12's cut-off change (see [history/1812.md](history/1812.md)).

| Run | Input | Result |
|---|---|---|
| `20261218-114738-p01-face-clay-mask-md` | P01 face clay mask | **Failed in the plan**: `process_equipment`'s section rejected three times; verdict `valid_with_changes` written, no `plan.json`. Fixed 18.12, not yet rerun. |
| `20261218-121433-p01-face-clay-mask-md` | P01 face clay mask | **Failed in the plan**: `market_pricing`'s section rejected three times (57 turns); verdict `valid_with_changes` written, no `plan.json`. Fixed 18.12, not yet rerun. |

## Latest runs, current code (15.12)

All are documents only (no team notes) unless noted.

| Run | Input | Result |
|---|---|---|
| `bench-1512j/…-sample-c` | sample C, the trap: snow-white powder from grey-beige clay | `not_valid` by screen fail. The critic gave `fixable_by_change` false: the iron oxide is a property of the clay and nothing listed whitens it. **Correct.** |
| `bench-1512j/…-p02-…` | P02 hair and scalp clay | `valid_with_changes`, 58 turns, 13 blocking. The 40 µm fail went to the debate, and the plan uses the listed Raymond mill. Sales volume 60 000 packs/year, payback 15.6 months worked out by code. **Fixed** (1512i was wrongly `not_valid`). |
| `bench-1512j/…-p01-…` | P01 face clay mask | `valid_with_changes`, 69 turns, 16 blocking. Sales volume 24 000 packs/year (0.1 % of the market), payback 41.2 months by code. |
| `bench-1512j/…-p05-…` | P05 biodegradable seedling cups | `valid_with_changes`, 77 turns, 20 blocking. Payback 99 months by code. One assumption (40 g per cup) still recorded twice. |
| `bench-1512h/…-sample-b` | sample B + first-line note + team note "pet-retail channel expert" | `valid_with_changes`, 57 turns, 637 s, 9 retries, 11 blocking + 1 from the plan (CAPEX 72 000 USD over the 60 000 budget). Every listed machine carries its id, and no id is unresolved. Payback 13.1 months. |
| `bench-1512g/…-sample-a` | sample A | `valid_with_changes`, 67 turns, 723 s, 6 retries, 14 blocking + 1 from the plan (CAPEX 280 000 USD over the 130 000 limit). A safety and regulation expert covered heavy metals, acid residue, microbiology and dust. Payback 19.4 months. |

## Bench 1512i: six profiles, before the 1512i fixes

| Run | Input | Result |
|---|---|---|
| `bench-1512i/…-p01-…` | P01 face clay mask | `valid_with_changes`, 69 turns, 10 blocking. Payback 4.9 months at full capacity while the sales volume was missing (fixed: code now works the payback out from demand). |
| `bench-1512i/…-p02-…` | P02 hair and scalp clay | `not_valid` by screen fail on ≤ 90 µm against a 40 µm standard the listed mills reach. **Wrong** (fixed in 1512j). |
| `bench-1512i/…-p03-…` | P03 coir mats with bentonite and humate | `valid_with_changes`, 67 turns, 16 blocking. All 8 plan machines unlisted. Payback 21.6 months. |
| `bench-1512i/…-p05-…` | P05 seedling cups | `valid_with_changes`, 60 turns, 18 blocking. A superseded payback was left in the outputs (fixed). |
| `bench-1512i/…-p08-…` | P08 bentonite-perlite filter aid | `valid_with_changes`, 62 turns, 18 blocking + 4 from the plan. One finding recorded twice across debate and plan (fixed: the plan critic merges). |
| `bench-1512i/…-p09-…` | P09 HVAC filter with Al-PILC | `valid_with_changes`, 62 turns, 11 blocking. 6 unlisted machines. Payback 45.5 months. |

## Earlier runs on 15.12, with attachments

| Run | Input | Result |
|---|---|---|
| `bench-1512/…-sample-c` | sample C + a buyer brief | `not_valid` by screen fail (iron oxide 4.5 % against snow-white), 6 turns. Correct. |
| `bench-1512/…-sample-b` | sample B + a first-line note + a team note | `valid_with_changes`, 64 turns, 15 blocking. Target 300 t/year read from the attachment. |
| `bench-1512/…-p06-…` | P06 road-soil stabilizer + a site plan | `valid_with_changes`, 69 turns, 18 blocking. Payback at full capacity, not demand. |
| `bench-1512/…-p07-…` | P07 pillared-clay catalyst + a board note (budget 400 000 USD, no wet chemistry before 2028) | `valid_with_changes`, 71 turns. CAPEX cut to fit the budget (since refused). |
| `bench-1512b/…-p07-…` | the same, after the bench fixes | **`not_valid` by screen fail** on the board's no-wet-chemistry limit. Open decision 0 in the [handoff](handoff.md#decisions-waiting-for-the-user). |
| `bench-1512b/…-p06-…` | P06 + site plan | `valid_with_changes`, 57 turns, 16 blocking. Payback 0.7 months on an assumed 60 000 USD CAPEX, not challenged. |
| `bench-1512b` … `bench-1512f` | sample B, rerun after each round of fixes | All `valid_with_changes`, 53–73 turns, 11–16 blocking. See history for what each round fixed. |

## 13.–14.12

| Run | Input | Result |
|---|---|---|
| `split-1312/20261213-235935-sample-c` | sample C, with the old `pack.yaml` | `not_valid` by screen fail, 6 turns. Correct. |
| `bench-1412/…-p04-…`, `-p06-…`, `-p07-…` | P04, P06, P07, with `pack.yaml` | All `valid_with_changes`, 60–73 turns. Rated 7.5, 5.5 and 6 out of 10. |
| `bench-1412/20261214-004334-p06-…` | P06, documents only | `valid_with_changes`, 62 turns, 11 blocking. The creator added a geotechnical expert. Rated 7.5 out of 10. |

## Typical numbers

- **Turns and time.** A debated run takes 53–77 turns and 10–14 minutes on the free profile. About a third of the turns are chair moderations. A screen fail ends in 6 turns, in under 2½ minutes.
- **Retries.** 3–11 per debated run.
- **Blocking issues.** 10–20 per `valid_with_changes` verdict.
- **Cost.** Shows as `$0.0000` on the free profile. A large successful dev-profile run (about 70 turns) costs about $0.17 (the user's figure, quoted in [REPORT.md](../REPORT.md)); the prod profile has not been tested.
