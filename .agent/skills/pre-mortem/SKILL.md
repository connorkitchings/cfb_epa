---
name: pre-mortem
description: "Imagine the project failed, work backwards to identify risks and design mitigations before implementation begins."
pack: planning
metadata:
  trigger-keywords: "pre-mortem, risk analysis, failure analysis, what could go wrong, devil's advocate"
  trigger-patterns: "^pre-mortem, ^risk analysis, ^what could go wrong"
---

# Pre-Mortem Skill

Before starting significant work, imagine it has already failed. Work backwards from failure to identify risks and bake mitigations into the plan.

---

## When to Use

- Before any feature with >5 implementation steps
- Before architectural decisions or new module creation
- Before high-risk changes (data migrations, auth changes, payment flows)
- When a task feels deceptively simple
- At the start of any new project or major phase

**Do NOT use when:**
- Fixing a typo or one-line change
- Task is truly trivial (1-2 steps, no ambiguity)
- Already in the middle of implementation (use Edge Case Challenger instead)

---

## Inputs

### Required
- Task description: What is being built or changed
- Requirements: What success looks like
- Constraints: Time, resources, technical limitations

### Optional
- Architecture doc: If one exists already
- Previous pre-mortems: To avoid repeating analysis
- Related session logs: Recent work context

---

## Steps

### Step 1: Define Failure

**What to do:**
Write a clear, specific description of what "failure" looks like for this task. Not vague — concrete outcomes.

**Prompt yourself:**
```
It is [date + estimated completion]. The task "[task name]" was completed,
but it is now considered a failure. What happened?
```

**Failure categories to consider:**
- The feature doesn't work correctly in production
- The feature works but nobody uses it
- The feature works but created technical debt that slowed future work
- The feature works but caused a security incident
- The feature was delivered too late to matter
- The feature broke something else

**Validation:**
- [ ] At least 3 concrete failure scenarios written down
- [ ] Failure scenarios are specific, not generic

### Step 2: Brainstorm Causes

**What to do:**
For each failure scenario, brainstorm all plausible causes. Be creative and adversarial.

**Techniques:**
- **5 Whys**: Ask "why?" five levels deep for each failure
- **Assumption reversal**: List every assumption, then imagine it's wrong
- **Stakeholder perspective**: What would frustrate users, developers, ops, security?
- **Historical patterns**: What went wrong in similar past work? Check `.agent/tasks/lessons.md`

**Common cause categories:**
```
Technical:     Performance, scaling, data corruption, integration failure
Process:       Scope creep, unclear requirements, missing dependencies
Human:         Misunderstanding, oversight, wrong assumptions
External:      API changes, service outages, data format changes
Timing:        Too slow, too late, wrong order of operations
```

**Validation:**
- [ ] At least 10 causes identified across failure scenarios
- [ ] Causes span multiple categories (not just technical)

### Step 3: Rank by Risk

**What to do:**
Score each cause on probability (1-5) × impact (1-5) to create a risk matrix.

**Scoring guide:**

| Score | Probability | Impact |
|-------|-------------|--------|
| 1 | Almost impossible | Negligible |
| 2 | Unlikely | Minor inconvenience |
| 3 | Possible | Moderate setback |
| 4 | Likely | Significant delay or rework |
| 5 | Almost certain | Project failure or data loss |

**Output: Risk Register**

```markdown
| # | Risk | Probability | Impact | Score | Category |
|---|------|-------------|--------|-------|----------|
| 1 | [Risk description] | P | I | P×I | [Category] |
```

Sort by score descending. Top 5 are your priority risks.

**Validation:**
- [ ] All causes scored and ranked
- [ ] Top 5 risks have score >= 9

### Step 4: Design Mitigations

**What to do:**
For each top-5 risk, design a specific, actionable mitigation.

**Mitigation types:**
- **Prevent**: Change the plan to avoid the risk entirely
- **Detect**: Add checkpoints that catch the risk early
- **Reduce**: Lower the probability or impact
- **Accept**: Acknowledge the risk, document why it's acceptable

**For each mitigation, specify:**
```markdown
### Risk [N]: [Description]
- **Mitigation**: [What to do]
- **Type**: Prevent / Detect / Reduce / Accept
- **When**: Before / During / After implementation
- **Blocking**: Yes (must do first) / No (can parallelize)
```

**Validation:**
- [ ] Every top-5 risk has a concrete mitigation
- [ ] At least one mitigation is "Prevent" type
- [ ] Blocking mitigations are identified

### Step 5: Update Plan

**What to do:**
Integrate mitigations into the implementation plan. The plan should now reflect risk awareness.

**Update the plan to include:**
- Blocking mitigations as prerequisites (before implementation)
- Parallel mitigations as concurrent tasks
- Detection checkpoints at appropriate milestones
- Any scope changes resulting from risk avoidance

**Validation:**
- [ ] Implementation plan includes mitigations
- [ ] Order of operations respects blocking mitigations
- [ ] Plan is still achievable within constraints

### Step 6: Capture Decisions

**What to do:**
Log any decisions made during pre-mortem analysis.

**Code:**
Add entries to `.agent/tasks/decision-log.md` for:
- Risks accepted and why
- Mitigations chosen over alternatives
- Scope changes resulting from risk analysis

**Validation:**
- [ ] Decisions logged in decision-log.md

---

## Validation

### Success Criteria
- [ ] At least 3 failure scenarios defined
- [ ] At least 10 causes brainstormed across categories
- [ ] Risk register with all causes scored and ranked
- [ ] Top 5 risks have concrete mitigations
- [ ] Implementation plan updated with mitigations
- [ ] Decisions captured in decision-log

### Verification
```
Review the updated plan and confirm:
1. Would the mitigations actually prevent or catch the identified failures?
2. Is the plan still realistic with mitigations included?
3. Are there any risks that feel unaddressed?
```

---

## Rollback

Pre-mortem produces no code changes. To undo:
- Discard the risk register
- Revert implementation plan to pre-analysis state
- Delete any decision-log entries added

---

## Common Mistakes

1. **Being too optimistic**: The whole point is adversarial thinking. If every risk feels manageable, you're not trying hard enough.
2. **Generic risks**: "Performance might be slow" is not useful. "The N+1 query in the user listing endpoint will cause 30s load times at 10k users" is useful.
3. **Mitigations that aren't actionable**: "Be more careful" is not a mitigation. "Add a load test that asserts <200ms at 10k users" is a mitigation.
4. **Skipping the ranking**: Without scoring, everything feels equally risky. The matrix forces prioritization.
5. **Not updating the plan**: Pre-mortem is useless if the implementation plan doesn't reflect the findings.

---

## Auto-Trigger Suggestions

- **Before**: Any feature with >5 steps should run pre-mortem first
- **Before**: Any new module, service, or architectural component
- **Before**: Any change touching authentication, payments, or user data
- **At project start**: Run pre-mortem on the entire project scope
- **After scope changes**: Re-run if requirements shift significantly

---

## Related Skills

- **start-session**: Pre-mortem feeds risk insights into session roadmap
- **component-design**: Pre-mortem risks inform component boundaries
- **error-handling**: Mitigations often involve error handling patterns
- **security-hardening**: Security risks identified in pre-mortem feed into hardening

---

## Links

- **Context**: `.agent/CONTEXT.md`
- **Principles**: `.agent/PRINCIPLES.md`
- **Decision Log**: `.agent/tasks/decision-log.md`
- **Lessons Learned**: `.agent/tasks/lessons.md`
- **Skills Catalog**: `.agent/skills/CATALOG.md`
- **Edge Case Challenger Agent**: `.agent/VIBE_CRITIQUE_PROMPTS.md` (Agent 5)

---

## Examples

### Example 1: Pre-Mortem for New API Endpoint

**Scenario:** Adding a public search endpoint that queries a database.

**Failure scenarios:**
1. Endpoint takes >5s under load, users abandon the app
2. SQL injection vulnerability leads to data breach
3. Rate limiting failure causes database overload

**Top risks and mitigations:**
- SQL injection (P:4 I:5 = 20): Use parameterized queries, add input validation skill
- Slow queries (P:3 I:4 = 12): Add query plan analysis before merge, set <200ms SLA
- Missing rate limit (P:3 I:4 = 12): Add rate limiter middleware as blocking prerequisite

**Result:** Plan updated to include rate limiter setup before endpoint implementation, parameterized query requirement in code review checklist, and performance SLA in tests.

### Example 2: Pre-Mortem for Data Migration

**Scenario:** Migrating user data to a new schema.

**Failure scenarios:**
1. Data lost during migration with no recovery path
2. Migration takes hours, blocking all users
3. Partial migration leaves data in inconsistent state

**Top risks and mitigations:**
- Data loss (P:2 I:5 = 10): Full backup before migration, dry-run mode, rollback script
- Long downtime (P:3 I:4 = 12): Batch migration with zero-downtime strategy
- Inconsistent state (P:3 I:5 = 15): Dual-write period, data validation checks post-migration

**Result:** Plan updated to include backup step, batch migration approach, and post-migration validation script.

---

**Think backwards from failure. Prevent forwards through design.**
