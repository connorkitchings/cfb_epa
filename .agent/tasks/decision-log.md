# Decision Log

> Lightweight record of decisions made during development. Use this for decisions that don't warrant a full ADR but need to be remembered.

---

## How to Use

Add entries chronologically. Each entry captures what was decided and why, so future sessions (human or AI) can understand the reasoning without archaeology.

### When to Add an Entry

- Choosing between approaches during implementation
- Deciding not to do something (important to record why)
- Picking a library, pattern, or convention
- Changing direction from a previous decision
- Accepting a known limitation or trade-off

### When NOT to Use This

- Major architectural decisions (use ADRs in `docs/architecture/adr/`)
- Trivial choices with no long-term impact
- Decisions already captured in session logs

---

## Entry Template

```markdown
### [YYYY-MM-DD] [Title]

- **Decision**: [What was decided — one sentence]
- **Context**: [Why this came up — what triggered the decision]
- **Alternatives Considered**: [What else was on the table]
- **Why This One**: [Rationale for choosing this option]
- **Trade-off**: [What we gave up or accepted by choosing this]
- **Revisit When**: [What would make us reconsider this decision]
```

---

## Entries

<!-- Append new entries below this line. Most recent at the top. -->

### [2026-04-02] Skill library scope: 15-20 skills, curated

 not extensive catalog
- **Decision**: Expand skills library from 15-20 curated skills with 6 packs, hybrid stack
agnostic core, Python/FastAPI examples)
- **Context**: Template had 10 skills but needed for better coverage of planning, modularity, security, resilience, and infrastructure
- **Alternatives Considered**: Extensive catalog (30+), all-in-one), automatic chaining script, trigger automation hints in CATALOG.md instead of manual invocation per skill chain
- **Why this one**: Curated approach aligns with the skill's value being being keeps the template lean. more adaptable to different project types
 - **Trade-off**: More upfront-front cost, the context, maintaining more skills, but additional skill packs (ML, web, security) would need to be added later, Manually. Medium scope expansions just knowledge of template at skill packs concept with manifest-based packs organization avoids moving files and breaking all cross-references
 - **Revisit when**: Template grows significantly or user requests a different project types

- **Decision**: Version 3.0 (not 2.1)
 **Why**: Scope justifies 3.0 — nearly doubled skill library (10 → 18), restructured documentation across 21 files, and new infrastructure (packs, auto-trigger guide, review-to skill bridge)
- **Trade-off**: Breaking cross-references across the skill ecosystem
 - **Revisit when**: User wants template initialization to support pack selection
- **Revisit when**: When skill packs become an standard (e.g., ML-specific, security-specific)

### [2026-04-02] Review-to-skill bridge pattern: review agents identify issues, skills fix them
- **Decision**: After each review agent, run, a corresponding follow-up skill to act on findings. not just manually invoking them
- **Context**: 10 review agents identified issues but needed actionable fixes; no actionable skill existed
- **Alternatives considereded**: Just improve the review prompts or add a sentence like "run security-hardening skill" at the user;  just add a skill for future use
- **Trade-off**: Users need to learn a new pattern of knowing when to invoke which skill
- **Revisit when**: When a different review agents are added
- **Revisit when**: Skill packs concept matures beyond a simple add-on packs for eventually replacing the with auto-trigger scripts
</content>

(End of file - total 45 lines)
