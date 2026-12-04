# Skill Packs

> **Purpose**: Define which skills belong to which pack. Packs allow projects to include only relevant skills during template initialization.

---

## How Packs Work

Every project gets the **Core Pack** automatically. Other packs are included based on project type. During template initialization (`scripts/init_template.py`), the user selects which packs to include. Unselected pack skills are pruned from the project.

**To add a new skill**: Create the skill, then add it to the appropriate pack below. If the skill is universally useful, add it to Core.

---

## Core Pack (always included)

Essential skills every project needs regardless of type.

| Skill | Purpose |
|-------|---------|
| `start-session` | Session initialization |
| `end-session` | Session closing with logging and handoff |
| `code-review` | Structured review before PRs |
| `test-writer` | Comprehensive test patterns |

---

## Planning Pack

Skills for risk analysis, design, and safe restructuring. Recommended for all projects but especially valuable for new or complex projects.

| Skill | Purpose |
|-------|---------|
| `pre-mortem` | Risk analysis before significant work |
| `component-design` | Design modules with clear interfaces |
| `refactoring` | Safe, step-by-step code restructuring |

---

## Web Pack

Skills for building web applications and APIs.

| Skill | Purpose |
|-------|---------|
| `api-endpoint` | REST API endpoint creation |
| `web-init` | Web project scaffolding |
| `error-handling` | Retry, fallback, graceful degradation |
| `security-hardening` | OWASP Top 10 audit and fixes |

---

## Data Pack

Skills for data pipelines, database operations, and data management.

| Skill | Purpose |
|-------|---------|
| `database-migration` | Alembic migration workflow |
| `data-ingestion` | Data source adapter creation |
| `dependency-audit` | CVE scan, unused packages, coupling |

---

## Infrastructure Pack

Skills for deployment, configuration, and tool integration.

| Skill | Purpose |
|-------|---------|
| `environment-setup` | Dev/staging/prod configuration |
| `mcp-workflow` | MCP server integration |
| `context-audit` | Context window optimization |

---

## Documentation Pack

Skills for writing and maintaining documentation.

| Skill | Purpose |
|-------|---------|
| `doc-writer` | Documentation templates and standards |

---

## Pack Composition by Project Type

| Project Type | Core | Planning | Web | Data | Infrastructure | Documentation |
|-------------|------|----------|-----|------|----------------|---------------|
| Web Application | Yes | Yes | Yes | No | Yes | Yes |
| API Service | Yes | Yes | Yes | No | Yes | Yes |
| Data Pipeline | Yes | Yes | No | Yes | Yes | Yes |
| ML Project | Yes | Yes | No | Yes | Yes | Yes |
| CLI Tool | Yes | Yes | No | No | Yes | Yes |
| Library/Package | Yes | Yes | No | No | No | Yes |
| Full-Stack App | Yes | Yes | Yes | Yes | Yes | Yes |

---

## Adding a New Pack

1. Define the pack name and purpose
2. List the skills it contains
3. Update the composition table for relevant project types
4. Add the pack to this file
5. Update `CATALOG.md` to reference the new pack

---

## Removing Skills During Initialization

When a pack is not selected during template setup:

1. Remove the skill directory: `rm -rf .agent/skills/<skill-name>/`
2. Remove the skill entry from `CATALOG.md`
3. Remove any pack-specific cross-references from `AGENTS.md`
4. Remove pack-specific agent key files from agent mandates

**Never remove Core pack skills** — they are required for the template to function.

---

**Links**:
- Skills Catalog: `.agent/skills/CATALOG.md`
- Skill Template: `.agent/skills/_TEMPLATE.md`
- Agent Guidance: `.agent/AGENTS.md`
