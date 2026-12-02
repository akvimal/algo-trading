# Discovery interview guide

Used by `/sdlc:discover`. One question at a time; real past events; no leading questions; turn vague answers into numbers.

## Stop criteria

- Top 1-3 bottlenecks named, each with frequency and cost (time or errors)
- Root cause of the costliest one
- A measurable outcome
- Enough to write testable acceptance criteria
- NFR inputs: volumes, peaks, sensitivity of data, availability need, speed expectation

Lite mode (Standard track): 3-5 questions from phases 2, 3 and 5.

## Question bank

**1. Context**
- Who does this task? Which role(s)?
- How often - per day, per week?
- Where in the system do they start?

**2. Current workflow**
- Walk me through the last time you did this, step by step.
- What did you have open on screen? What did you copy from where?
- Who else was involved, and when did it pass to them?

**3. Bottlenecks**
- Which step takes the longest? About how long?
- Where do you wait - for whom or what?
- What do you type in more than once?
- What do you check by hand?
- What do you keep outside the system (spreadsheet, chat, paper)? Why?
- What goes wrong most often? What does fixing it cost?

**4. Root cause**
- Why does that step take so long? (repeat "why" up to five times)

**5. Outcome**
- If this worked perfectly, what would be different?
- How would you measure it - minutes saved, errors avoided, clicks?
- What is the smallest change that would help most?

**6. Constraints and NFRs**
- How many users, how many records? Busiest time of day/month?
- What happens if this is unavailable for an hour?
- Who must not see this data? Any audit or regulatory requirement?
- How fast must it feel?
- Which other systems does it touch?
- Any deadline or dependency?

## Avoid

- "Would it help if...?" (leading)
- "Usually / generally..." (ask for the last real instance)
- Accepting "slow", "often", "lots" without a number
