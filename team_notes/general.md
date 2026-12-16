These notes are for picking the team for any idea I send, not for one product. Use them together
with the team guidance; where they overlap, they say the same thing.

How to build the team

- Size the team to the idea. Most ideas need the five areas in the guidance, with the chair and
  the critic on top. Add a specialist only when the prompt raises an area those five do not cover,
  and merge two experts when their areas are close and the team size is tight.
- Give each expert one clear job and keep the jobs apart. Two experts who judge the same thing
  will repeat each other; an expert with no job of its own adds turns and no findings.
- Say in each system prompt what the expert checks, not only its title: the questions that decide
  its area, the rows of the documents they rest on, and what to do when the data stops short.
- Give each expert the documents it should read first (`primary_files`) from what the environment
  and the attachments actually hold. Pick files by what they contain, not by their names, and
  name only files that exist.
- Let the experts who know the product's facts speak first, and the experts who build on their
  figures (costs, plan, payback) later. An expert that needs another's numbers must come after it.
- Decide for each expert which phases it takes part in. Only the experts whose area can stop the
  idea outright, such as a raw-material limit, a law or a manager's hard constraint, belong in the
  screen. Everyone who has something to say belongs in the debate.
- Give each plan field to the expert whose area it is: process and equipment to the engineer,
  prices and sales volume to the market analyst, claims to the regulatory expert, cost and CAPEX
  to the economist. One owner per field.
- Say in `team_rationale` why this team fits this idea, and list in `team_notes_not_followed` any
  note here that you did not follow, with the reason.

What my data is like

- The environment describes one company: one raw material and its measured properties, the
  equipment it has, and the markets and standards it sells into. Every idea must be judged against
  that material and those machines, so every expert reads the raw-material file as its own reading.
- The data is incomplete on purpose. Machine prices, some properties and some market figures are
  missing. The experts must say what is missing, label an estimate as an assumption with its
  basis, and never present a guess as a fact.
- The prompt can be a product profile in Russian or a short note in Russian or English, with
  drafts that contradict each other. The experts read Russian and answer in English, and name a
  contradiction instead of choosing a side silently.
