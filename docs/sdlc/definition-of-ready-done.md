# Definition of Ready and Done

## Ready (before `/sdlc:build`)

Fast track: issue exists with type, priority, size and clear expected behaviour. There is no spec file: the expected behaviour is AC-1 (further ones AC-2 ...).

Standard and Full track, all of:

- [ ] Type, priority, size and track labels set; gate G1 passed
- [ ] Acceptance criteria numbered (AC-1, AC-2 ...), each testable
- [ ] Triggered NFRs listed with measurable targets and how each is verified
- [ ] Mockup approved if `mockup/required` (gate G2)
- [ ] Spec signed off (gate G3, Full only)
- [ ] `status/ready` set (Full: only after sign-off)
- [ ] Size M or smaller (L split into separate issues)

## Done (before merge)

- [ ] Branch and PR linked to the issue (`Closes #n`)
- [ ] Every AC has a passing test whose name includes its id (Fast track: ACs come from the issue)
- [ ] Every triggered NFR has evidence, or an approved waiver with a follow-up issue
- [ ] CI green; coverage not lower than main
- [ ] UI matches the approved mockup; screenshots in the PR
- [ ] Review approved (gate G4)
- [ ] Docs, changelog and `.env.example` updated where behaviour or config changed

## Status labels

`status/idea` → `status/parked` → `status/analysis` → `status/design` → `status/ready` → `status/in-progress` → `status/in-review` → closed.
An issue goes back to `status/analysis` when **build** or **review** finds an AC wrong, missing or untestable; the change is recorded and accepted before `status/ready`.
`status/blocked` at any point. Close reasons: completed, not planned (with reason), duplicate (link the original).
