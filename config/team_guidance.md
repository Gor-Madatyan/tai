# Picking the specialists

The agent creator reads this file at every bootstrap, with the environment, the manager's prompt
and the team notes. It says which areas every team covers and how to choose the experts who cover
them. Edit it in plain markdown: the bullets under "Areas every team covers" are read by code, and
the creator must name, for each, the expert whose scope includes it (`coverage`). Each area is
written as `- **name**: what it covers`.

## Areas every team covers

- **raw material**: what the company's own material is and how its measured properties (composition, colour, purity, physical behaviour) compare with what the product needs; which properties are not measured.
- **process and equipment**: how the product would be made on the company's lines and machines, what each step needs, and which steps, machines or capacities the company lacks.
- **safety and regulation**: what the product must meet to be sold where the prompt aims it (mandatory standards, certification, registration, labelling, import rules), and whether it is safe for the people, animals, crops or surroundings that handle, breathe, eat or receive it: contaminants such as heavy metals, dust and microbiology, and claims the label may make.
- **market and pricing**: who buys the product and through which channel, the competing products and their prices, the price the company could get, and how much it could sell.
- **unit economics**: the cost per unit, the investment (CAPEX) the first line needs against any budget the manager states, and what the payback rests on (code works it out from the price, sales volume, cost and CAPEX).

## How to pick

- Start from what the product is, who uses it and how. A product that people or animals touch, breathe, eat or put on their skin, or that goes on fields or into water, needs safety and regulation most, also when the prompt names no rule or market: then the expert's job is to say what is not known.
- One expert may cover several areas when they are close (for example process and equipment with quality checks), but never safety and regulation together with market and pricing: a seller's view and a safety view must not be one agent.
- An expert the manager's notes ask for (a channel or customer specialist, for example) is added on top of the areas above; it never replaces one of them. If the team size leaves no room, give the requested expert a nearby area, not safety and regulation.
- Add an area the prompt raises that the list lacks (for example an agronomist for a fertilizer, a geotechnical engineer for a soil product, a formulation chemist for a cosmetic) when the team size allows.
- The expert who covers safety and regulation takes part in the screen when a law, a contaminant limit or a certification could stop the idea outright, and always in the debate.
- Name each area an expert covers in its `role` and its `system_prompt`, so it knows the area is its own.
