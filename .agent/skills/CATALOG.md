# Skills Catalog

> **Purpose**: Index of all available skills for common development tasks. Skills are reusable workflows with clear contracts.

---

## Core Session Skills

### start-session
**Path**: `.agent/skills/start-session/SKILL.md`
**Purpose**: Initialize a new development session safely
**Triggers**: "start", "kickoff", "begin", "new task", "hello"
**Outputs**: Planning document with roadmap options
**Use when**: Starting any new development session

### end-session
**Path**: `.agent/skills/end-session/SKILL.md`
**Purpose**: Close session properly with logging and handoff
**Triggers**: "end", "close", "finish", "wrap up", "done"
**Outputs**: Session log, health check results, handoff notes
**Use when**: Completing any development session

---

## Development Skills

### database-migration
**Path**: `.agent/skills/database-migration/SKILL.md`
**Purpose**: Create and apply database migrations safely using Alembic
**Triggers**: "migration", "schema change", "database update", "alembic"
**Outputs**: Migration file, rollback plan, test verification
**Use when**: Modifying database schema, adding tables/columns

### data-ingestion
**Path**: `.agent/skills/data-ingestion/SKILL.md`
**Purpose**: Implement data ingestion adapters for external sources
**Triggers**: "ingestion", "data source", "adapter", "etl", "pipeline"
**Outputs**: Ingestion adapter, validation logic, CLI script
**Use when**: Adding new data sources, building ETL pipelines

### api-endpoint
**Path**: `.agent/skills/api-endpoint/SKILL.md`
**Purpose**: Create new API endpoint with validation and tests
**Triggers**: "new endpoint", "API route", "create endpoint", "fastapi", "flask"
**Outputs**: Route handler, schemas, tests, API documentation
**Use when**: Adding REST API endpoints

### doc-writer
**Path**: `.agent/skills/doc-writer/SKILL.md`
**Purpose**: Create or update technical documentation
**Triggers**: "documentation", "docs", "readme", "write docs", "update docs"
**Outputs**: Documentation file following project standards
**Use when**: Writing README, ADRs, guides, or API docs

### test-writer
**Path**: `.agent/skills/test-writer/SKILL.md`
**Purpose**: Write effective tests following best practices
**Triggers**: "test", "testing", "pytest", "unit test", "integration test"
**Outputs**: Test file with fixtures and comprehensive coverage
**Use when**: Adding tests for features or bug fixes

### mcp-workflow
**Path**: `.agent/skills/mcp-workflow/SKILL.md`
**Purpose**: Use MCP servers with fallback CLI commands
**Triggers**: "mcp", "deployment", "deploy", "railway", "vercel"
**Outputs**: Deployment commands or MCP operations
**Use when**: Deploying to cloud platforms, managing infrastructure

---

## Planning & Design Skills

### pre-mortem
**Path**: `.agent/skills/pre-mortem/SKILL.md`
**Purpose**: Imagine project failure and work backwards to identify risks and mitigations
**Triggers**: "pre-mortem", "risk analysis", "failure analysis", "what could go wrong"
**Outputs**: Risk register (probability x impact matrix), mitigations integrated into plan
**Use when**: Before features with >5 steps, architectural decisions, high-risk changes

### component-design
**Path**: `.agent/skills/component-design/SKILL.md`
**Purpose**: Design new modules with clear interfaces, boundaries, and contract tests
**Triggers**: "new module", "new component", "design module", "create service"
**Outputs**: Module with public API, dependency map, contract tests, usage docs
**Use when**: Creating new modules, packages, or services; designing interfaces

---

## Quality & Review Skills

### code-review
**Path**: `.agent/skills/code-review/SKILL.md`
**Purpose**: Structured review of code changes covering readability, complexity, correctness, and quality
**Triggers**: "review", "code review", "check code", "review changes", "review PR"
**Outputs**: Structured review with pass/warn/fail per category, action items
**Use when**: Before any PR, after completing a feature branch

### refactoring
**Path**: `.agent/skills/refactoring/SKILL.md`
**Purpose**: Safely restructure code through small, verified transformations
**Triggers**: "refactor", "restructure", "clean up", "improve code", "simplify code"
**Outputs**: Refactored code with same behavior, cleaner structure, tests intact
**Use when**: Code smells detected, before adding features to messy code

---

## Security & Resilience Skills

### security-hardening
**Path**: `.agent/skills/security-hardening/SKILL.md`
**Purpose**: Audit and harden code against OWASP Top 10, injection, auth flaws, and secret exposure
**Triggers**: "security", "hardening", "owasp", "vulnerability", "audit security"
**Outputs**: Security report with specific fixes, hardened code
**Use when**: Before production deployment, after adding endpoints/auth/payment features

### error-handling
**Path**: `.agent/skills/error-handling/SKILL.md`
**Purpose**: Add structured error handling: retry, fallback, graceful degradation, safe error responses
**Triggers**: "error handling", "resilience", "retry", "fallback", "graceful degradation"
**Outputs**: Hardened module with failure handling, error tests, logging
**Use when**: Building new services/APIs, after production incidents, before release

### dependency-audit
**Path**: `.agent/skills/dependency-audit/SKILL.md`
**Purpose**: Map, validate, and audit dependencies for vulnerabilities, unused packages, and coupling
**Triggers**: "dependency audit", "dependencies", "unused packages", "CVE", "vulnerability scan"
**Outputs**: Dependency health report with action items
**Use when**: Before releases, after adding dependencies, monthly maintenance

---

## Infrastructure Skills

### environment-setup
**Path**: `.agent/skills/environment-setup/SKILL.md`
**Purpose**: Configure dev/staging/production environments with validation and secrets management
**Triggers**: "environment setup", "env config", "configure environment", "setup project", "onboarding"
**Outputs**: .env.template, config validation, health endpoint, setup docs
**Use when**: New project setup, onboarding, new deployment targets

---

## Utility Skills

### context-audit
**Path**: `.agent/skills/context-audit/`
**Purpose**: Audit and optimize context loading
**Triggers**: "audit context", "context size", "optimize loading"
**Outputs**: Context usage report, optimization recommendations
**Use when**: Context budget is exceeded or session is slow

### web-init
**Path**: `.agent/skills/web-init/`
**Purpose**: Initialize web project structure
**Triggers**: "init web", "create web app", "setup frontend"
**Outputs**: Web project scaffold
**Use when**: Starting new web project

---

## Skill Chains

Skill chains show which skills compose into common workflows. Follow these sequences for best results.

### Feature Development Chain
```
start-session → pre-mortem → component-design → test-writer → code-review → health-check → end-session
```
Run pre-mortem first to surface risks. Design the component interface. Write tests against the contract. Review before committing.

### Bug Fix Chain
```
start-session → test-writer (regression test) → fix → code-review → health-check → end-session
```
Write a failing regression test first. Fix the bug. Verify the test passes. Review before committing.

### Security Hardening Chain
```
dependency-audit → security-hardening → error-handling → code-review → health-check
```
Audit dependencies first (supply chain). Harden against OWASP Top 10. Add error handling for failure modes. Review everything.

### Refactoring Chain
```
test-writer (coverage gaps) → refactoring → code-review → health-check
```
Ensure test coverage exists first (refactoring without tests is guessing). Apply small transformations. Review each step.

### New Environment Chain
```
environment-setup → dependency-audit → security-hardening → health-check
```
Configure the environment. Audit what you're installing. Harden the configuration. Verify everything works.

### New API Endpoint Chain
```
pre-mortem → api-endpoint → error-handling → security-hardening → code-review → health-check
```
Identify risks. Build the endpoint. Add error handling. Check for security issues. Review before merge.

---

## Auto-Trigger Guide

This section documents when skills should automatically be considered. Both humans and AI agents should reference this to know when to invoke skills without being explicitly asked.

### Always Run
| Timing | Skill | Condition |
|--------|-------|-----------|
| Session start | `start-session` | Every new session |
| Session end | `end-session` | Every completed session |
| Before commit | `health-check` | Via pre-commit hooks |

### Before Significant Work
| Timing | Skill | Condition |
|--------|-------|-----------|
| Before features >5 steps | `pre-mortem` | Any feature with 5+ implementation steps |
| Before new modules | `component-design` | Creating new directories, packages, services |
| Before PR/merge | `code-review` | Every PR before merging |
| Before production | `security-hardening` | Every production deployment |

### During Development
| Timing | Skill | Condition |
|--------|-------|-----------|
| When adding tests | `test-writer` | New features, bug fixes, coverage gaps |
| When code smells detected | `refactoring` | Long methods, duplication, deep nesting |
| When adding error handling | `error-handling` | New services, APIs, data pipelines |
| When building APIs | `api-endpoint` | New REST endpoints |

### Periodic Maintenance
| Timing | Skill | Condition |
|--------|-------|-----------|
| Monthly | `dependency-audit` | Even if no changes |
| Monthly | `security-hardening` | Routine security review |
| After `uv add` | `dependency-audit` | Quick CVE check on new package |
| Onboarding | `environment-setup` | New developer or deployment target |

### After Specific Events
| Timing | Skill | Condition |
|--------|-------|-----------|
| After production incident | `error-handling` | Add handling for the failure mode |
| After security incident | `security-hardening` | Immediate full audit |
| After user corrections | Update `lessons.md` | Capture the pattern |
| After decisions | Update `decision-log.md` | Record what and why |

---

## Workflow References

### health-check
**Path**: `.agent/workflows/health-check.md`
**Purpose**: Run pre-commit quality checks
**Triggers**: "health check", "validate", "pre-commit"
**Use when**: Before creating commits or PRs

### test-ci
**Path**: `.agent/workflows/test-ci.md`
**Purpose**: Run CI tests locally before pushing
**Triggers**: "test ci", "ci simulation", "pre-push"
**Use when**: Before pushing to remote, debugging CI failures

### release-checklist
**Path**: `.agent/workflows/release-checklist.md`
**Purpose**: Prepare and execute production releases
**Triggers**: "release", "deploy production", "create release"
**Use when**: Preparing for production deployment

### session-handoff
**Path**: `.agent/workflows/session-handoff.md`
**Purpose**: Transfer session context between AI coding tools using cli-continues
**Triggers**: "handoff", "switch tool", "continue session", "cross-tool", "rate limit"
**Use when**: Switching between Claude, Copilot, Gemini, Codex, OpenCode, Droid, or Cursor

---

## Skill Packs

Skills are organized into packs for selective inclusion during template initialization. See `.agent/skills/PACKS.md` for full pack definitions.

| Pack | Skills | Project Types |
|------|--------|---------------|
| **Core** (always included) | start-session, end-session, code-review, test-writer | All |
| **Planning** | pre-mortem, component-design, refactoring | All (recommended) |
| **Web** | api-endpoint, web-init, error-handling, security-hardening | Web apps, APIs |
| **Data** | database-migration, data-ingestion, dependency-audit | Data pipelines, ML |
| **Infrastructure** | environment-setup, mcp-workflow, context-audit | Most projects |
| **Documentation** | doc-writer | All |

### Adding a Skill to a Pack

1. Add the skill to the appropriate pack in `PACKS.md`
2. Add `pack:` to the skill's YAML frontmatter (e.g., `pack: web`)
3. Update the composition table in `PACKS.md`

### Removing Packs During Initialization

When initializing a project from this template, unselected packs are pruned:
1. Remove the skill directory
2. Remove the CATALOG.md entry
3. Remove pack-specific cross-references from AGENTS.md

**Core pack skills are never removed.**

---

## How to Use Skills

### 1. Discover Available Skills
Browse this catalog to find skills matching your task.

### 2. Load Skill Documentation
Read the skill's SKILL.md file to understand:
- When to use it
- What inputs it needs
- What outputs it produces
- Step-by-step process

### 3. Execute Skill Contract
Follow the skill's documented steps exactly. Skills are designed to be:
- **Repeatable**: Same inputs -> same outputs
- **Testable**: Clear success criteria
- **Composable**: Can be chained together

### 4. Document Skill Usage
In your session log, note which skills were used and any deviations from the standard process.

---

## Creating New Skills

When creating a new skill:

1. **Identify Repeated Pattern**: Is this task done frequently?
2. **Define Clear Contract**: Inputs, outputs, success criteria
3. **Create Skill Directory**: `.agent/skills/<skill-name>/`
4. **Write SKILL.md**: Use frontmatter and clear sections
5. **Add to Catalog**: Document triggers and purpose
6. **Test Skill**: Verify it works in multiple contexts

**Skill template:**
```markdown
---
name: skill-name
description: "Brief description"
metadata:
  trigger-keywords: "keyword1, keyword2"
  trigger-patterns: "^pattern1, ^pattern2"
---

# Skill Name

## When to Use
## Inputs
## Steps
## Validation
## Common Mistakes
## Auto-Trigger Suggestions
## Related Skills
## Links
```

---

## Skill Maintenance

Skills should be:
- **Updated** when workflows change
- **Deprecated** when no longer needed
- **Versioned** when major changes occur
- **Tested** regularly to ensure accuracy

**Ownership**: Skills are maintained by the team. Anyone can propose updates via PR.

---

## Links

- Context: `.agent/CONTEXT.md`
- Agent guidance: `AGENTS.md`
- Start session: `.agent/skills/start-session/SKILL.md`
- End session: `.agent/skills/end-session/SKILL.md`
- Health check: `.agent/workflows/health-check.md`
- Decision log: `.agent/tasks/decision-log.md`
- Lessons learned: `.agent/tasks/lessons.md`

---

**Skills are tools. Use them to maintain consistency and quality.**
