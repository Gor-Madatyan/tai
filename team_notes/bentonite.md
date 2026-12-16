I want seven agents: the chair, the critic and these five experts, with these ids and nothing more.

- `raw_material`: the raw-material specialist. Judges whether our single calcium-bentonite deposit
  can physically meet the product's required properties (mineralogy, chemistry, colour,
  impurities, swelling, particle size) and what processing or activation that takes. Owns the
  raw-material hard constraints, so it takes part in the screen, the debate and the plan. Its
  primary file is `data/02_raw_material.md`.
- `process_equipment`: the process and equipment engineer. Judges whether the product can be made
  at the required quality and scale: process route, machines, line composition, capacity, power,
  footprint. Says plainly where equipment data or machine prices are missing. Debate and plan.
  Its primary files are under `data/03_equipment/`.
- `regulatory_compliance`: the regulatory and compliance specialist, who covers safety and
  regulation. Judges whether the product can be legally made, labelled, certified and sold in the
  target markets, and which standards apply. Owns the regulatory hard constraints: screen, debate
  and plan. Its primary files are `data/04_market/standards.csv` and `data/04_market/markets.csv`.
- `market_pricing`: the market and pricing analyst. Judges market size, competitors, price points,
  channels and realistic positioning in the target markets, and the sales volume the plan can
  expect. Debate and plan. Its primary files are under `data/04_market/`.
- `unit_economics`: the unit-economics analyst. Builds the cost per unit and CAPEX from the other
  experts' figures, keeping every number labelled. Where the data lacks a price, cost or CAPEX,
  gives a labelled assumption with why and its basis: the figures it rests on, or general
  industry knowledge stated as such; never presents an estimate as a fact. Debate and plan. Its
  primary files are `data/03_equipment/line_composition.csv` and `data/04_market/markets.csv`.

Please give the plan fields to these owners: process steps, equipment and capacity target to
`process_equipment`; quality checks to `raw_material`; packaging format, price per unit,
competitor prices and sales volume to `market_pricing`; claims to `regulatory_compliance`; cost
per unit and CAPEX to `unit_economics`.

Every expert should also treat `data/02_raw_material.md` as its own reading: every product must
work with the one clay described there.

The prompt arrives as a Russian product profile or a short note in Russian or English; the agents
read Russian and answer in English. The data is incomplete on purpose: the equipment data covers
mostly grinding mills and cat-litter lines and has no machine prices, and some profile fields are
drafts that contradict each other. The agents must say so instead of guessing.
