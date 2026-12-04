---
name: code-review
description: "Structured review of code changes covering readability, complexity, correctness, and quality before merging."
pack: core
metadata:
  trigger-keywords: "review, code review, check code, review changes, review PR"
  trigger-patterns: "^review code, ^code review, ^review PR, ^check changes"
---

# Code Review Skill

Structured review of code changes that combines automated checks with manual quality assessment. Catches issues before they reach main.

---

## When to Use

- Before creating any PR
- After completing a feature branch
- During pair review with another developer
- When reviewing someone else's changes

**Do NOT use when:**
- Only documentation changes (visual review is sufficient)
- Trivial changes like typo fixes
- The changes are already merged (use refactoring instead)

---

## Inputs

### Required
- Changed files: List of modified files
- Branch diff: What actually changed
- PR/task description: What the changes intend to accomplish

### Optional
- Previous reviews: Earlier feedback on this branch
- Related issue: Issue number or task reference
- Review focus: Specific area of concern (security, performance, etc.)

---

## Steps

### Step 1: Run Automated Checks

**What to do:**
Run the full automated quality pipeline first. Fix any failures before manual review.

**Commands:**
```bash
# Format and lint
uv run ruff format . && uv run ruff check .

# Run tests
uv run pytest -q

# Type check (if configured)
uv run mypy src/ --ignore-missing-imports || true

# Security scan
uv run bandit -r src/ -q
```

**If any fail:**
- Fix before proceeding to manual review
- Automated failures are non-negotiable blockers

**Validation:**
- [ ] All automated checks pass
- [ ] No outstanding lint warnings
- [ ] All tests green

### Step 2: Understand Intent

**What to do:**
Read the PR/task description and understand what the changes are supposed to accomplish before looking at the code.

**Questions to answer:**
- What problem does this solve?
- What approach was chosen?
- What alternatives were considered?
- What's the scope of the change?

**Validation:**
- [ ] Purpose of changes is understood
- [ ] Scope is clear

### Step 3: Review Readability

**What to do:**
Assess whether the code is easy to understand for someone unfamiliar with the change.

**Checklist:**
- [ ] **Naming**: Variables, functions, and classes have clear, intention-revealing names
- [ ] **Function length**: Functions are <30 lines (with rare exceptions)
- [ ] **File length**: Files are <300 lines (with rare exceptions)
- [ ] **Nesting**: No more than 3 levels of indentation
- [ ] **Comments**: Comments explain "why", not "what" (code should explain "what")
- [ ] **Consistency**: Naming and style match the rest of the codebase
- [ ] **No clever code**: Readability > cleverness

**Validation:**
- [ ] All readability checks assessed

### Step 4: Review Complexity

**What to do:**
Assess whether the complexity is justified by the problem being solved.

**Metrics:**
```
Cyclomatic complexity (rough estimate):
- 1-5:  Low — Good
- 6-10: Medium — Acceptable
- 11+:  High — Needs justification or simplification
```

**Checklist:**
- [ ] **No unnecessary conditionals**: Each if/else is justified
- [ ] **No premature abstraction**: Abstractions serve current needs, not hypothetical ones
- [ ] **No speculative features**: Code solves the stated problem, not imagined future problems
- [ ] **No deep call chains**: Can you trace the logic without jumping through 5+ files?
- [ ] **No god objects**: No class/function trying to do everything

**If complexity is found:**
- Note it in the review
- Suggest a simpler alternative if one exists
- Reference the refactoring skill if restructuring is appropriate

**Validation:**
- [ ] Complexity assessed
- [ ] High-complexity areas have justification or simplification suggestions

### Step 5: Review Correctness

**What to do:**
Verify the code does what it claims to do.

**Checklist:**
- [ ] **Happy path**: Main use case works correctly
- [ ] **Error path**: Errors are handled appropriately
- [ ] **Edge cases**: Boundary conditions are covered (empty, null, max, zero)
- [ ] **Error messages**: User-facing errors are clear and safe (no internal details)
- [ ] **Resource cleanup**: Files, connections, and handles are properly closed
- [ ] **Side effects**: Intended side effects are documented; no unintended ones
- [ ] **Thread safety**: If applicable, concurrent access is safe

**Validation:**
- [ ] All correctness checks assessed

### Step 6: Review Tests

**What to do:**
Verify the changes have adequate test coverage.

**Checklist:**
- [ ] **New code has tests**: Every new function/class is tested
- [ ] **Bug fixes have regression tests**: The specific bug won't recur
- [ ] **Tests are meaningful**: Testing behavior, not implementation
- [ ] **Tests are isolated**: No test depends on another test
- [ ] **Tests are deterministic**: Same input → same output, every time
- [ ] **Edge cases tested**: Boundary and error conditions covered

**Validation:**
- [ ] Test coverage is adequate for the changes

### Step 7: Scan for Duplication

**What to do:**
Check whether the changes introduce duplicated logic that already exists elsewhere.

**Commands:**
```bash
# Search for similar patterns in the codebase
rg -i "similar_function_name" src/
rg -i "similar_logic_pattern" src/
```

**If duplication found:**
- Note the existing location
- Suggest extracting shared logic or importing from existing code
- Reference refactoring skill if extraction is warranted

**Validation:**
- [ ] No unjustified duplication

### Step 8: Produce Review

**What to do:**
Compile findings into a structured review.

**Output template:**
```markdown
# Code Review — [Branch Name]

## Summary
[1-2 sentence overall assessment]

## Automated Checks
- Format/Lint: Pass / Fail
- Tests: Pass / Fail
- Security: Pass / Fail

## Findings

### [CRITICAL] [Title]
- **File**: `path/to/file.py:line`
- **Issue**: [Description]
- **Suggestion**: [Specific fix or approach]

### [IMPORTANT] [Title]
- **File**: `path/to/file.py:line`
- **Issue**: [Description]
- **Suggestion**: [Specific fix or approach]

### [NITS] [Title]
- **File**: `path/to/file.py:line`
- **Issue**: [Description]
- **Suggestion**: [Quick fix]

## Assessment
- **Verdict**: Approve / Request Changes / Block
- **Critical issues**: [count]
- **Important issues**: [count]
- **Nits**: [count]

## Positives
- [What was done well — always include at least one]
```

**Severity guide:**
- **CRITICAL**: Must fix before merge (bugs, security, data loss)
- **IMPORTANT**: Should fix before merge (readability, maintainability, missing tests)
- **NITS**: Nice to fix, not blocking (style, naming preferences, minor improvements)

**Validation:**
- [ ] Review is complete with verdict
- [ ] Every finding has a file reference and suggestion
- [ ] At least one positive noted

---

## Validation

### Success Criteria
- [ ] All automated checks pass
- [ ] Readability, complexity, correctness, tests, and duplication reviewed
- [ ] Structured review produced
- [ ] Verdict assigned (Approve / Request Changes / Block)

### Verification Commands
```bash
uv run ruff format . --check && uv run ruff check .
uv run pytest -q
uv run bandit -r src/ -q
```

---

## Rollback

Code review doesn't change code. No rollback needed.

If review feedback is rejected:
- Document the disagreement in the review
- Note the rationale for accepting the risk
- Move on

---

## Common Mistakes

1. **Skipping automated checks**: Always run lint and tests first. Manual review is for things automation can't catch.
2. **Nitpicking style**: Let the linter handle formatting. Focus review on logic, correctness, and architecture.
3. **Not reviewing tests**: Tests are code too. Bad tests give false confidence.
4. **Vague feedback**: "This could be better" is not actionable. Show the specific improvement.
5. **Missing the positive**: Reviews should acknowledge what's done well, not just what's wrong.
6. **Reviewing too much at once**: If the diff is >500 lines, ask for it to be broken into smaller PRs.

---

## Auto-Trigger Suggestions

- **Before any PR**: Run code-review as the final check
- **After feature branch completion**: Full review before merging
- **After refactoring**: Verify refactoring didn't change behavior
- **After security-hardening**: Confirm security patches don't break functionality

---

## Related Skills

- **health-check**: Automated checks that run before this review
- **security-hardening**: Deeper security audit for security-sensitive changes
- **test-writer**: For adding missing tests identified during review
- **refactoring**: For restructuring code identified as overly complex

---

## Links

- **Context**: `.agent/CONTEXT.md`
- **Principles**: `.agent/PRINCIPLES.md`
- **Health Check Workflow**: `.agent/workflows/health-check.md`
- **Testing Reviewer Agent**: `.agent/VIBE_CRITIQUE_PROMPTS.md` (Agent 7)
- **Over-Engineering Detector Agent**: `.agent/VIBE_CRITIQUE_PROMPTS.md` (Agent 4)
- **Skills Catalog**: `.agent/skills/CATALOG.md`

---

## Examples

### Example 1: Reviewing a New Feature Branch

**Branch:** `feat/user-export`
**Changes:** 3 files, +150 lines, -10 lines

**Automated checks:** All pass
**Findings:**
- [CRITICAL] No authorization check on export endpoint — any user can export all data
- [IMPORTANT] Export function is 80 lines — suggest extracting CSV formatting into a helper
- [NITS] Variable `d` should be `user_data` for clarity

**Verdict:** Request Changes (critical finding blocks merge)

### Example 2: Reviewing a Bug Fix

**Branch:** `fix/null-pointer-search`
**Changes:** 1 file, +5 lines, -2 lines

**Automated checks:** All pass
**Findings:**
- [IMPORTANT] Missing regression test — the exact null case that caused the bug isn't tested
- [NITS] Comment could be more descriptive

**Verdict:** Request Changes (test needed before merge)

---

**Automated checks first. Manual review for what automation can't catch. Always find something good.**
