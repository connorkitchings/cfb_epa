---
name: dependency-audit
description: "Map, validate, and audit project dependencies for security vulnerabilities, unused packages, and coupling issues."
pack: data
metadata:
  trigger-keywords: "dependency audit, dependencies, unused packages, CVE, vulnerability scan, imports"
  trigger-patterns: "^audit dependencies, ^check dependencies, ^dependency audit, ^check imports"
---

# Dependency Audit Skill

Map actual vs. declared dependencies, detect security vulnerabilities, find unused packages, and identify coupling issues. Keeps the dependency tree healthy and secure.

---

## When to Use

- Before production releases
- After adding new dependencies (`uv add`)
- Monthly maintenance review
- When debugging unexpected behavior (dependency conflict)
- When reducing bundle size or attack surface
- After security incidents involving dependencies

**Do NOT use when:**
- No dependencies have changed since last audit
- Working in a project with no external dependencies

---

## Inputs

### Required
- Project path: Root of the project
- Dependency file: `pyproject.toml` (or equivalent)

### Optional
- Lock file: `uv.lock` for exact version resolution
- Scope: `all` dependencies or `production` only
- Severity threshold: Minimum severity to report (default: medium)

---

## Steps

### Step 1: Map Declared Dependencies

**What to do:**
List all declared dependencies from `pyproject.toml`.

**Commands:**
```bash
# List production dependencies
uv pip list

# List all dependencies including dev
uv pip list --all

# Show dependency tree
uv pip tree
```

**Output:**
```markdown
### Declared Dependencies

#### Production
| Package | Version | Purpose |
|---------|---------|---------|
| typer | 0.9.0 | CLI framework |
| requests | 2.31.0 | HTTP client |

#### Development
| Package | Version | Purpose |
|---------|---------|---------|
| pytest | 7.4.0 | Testing |
| ruff | 0.1.0 | Linting/formatting |
```

**Validation:**
- [ ] All declared dependencies listed with versions

### Step 2: Map Actual Imports

**What to do:**
Scan the codebase for actual import statements and compare with declarations.

**Commands:**
```bash
# Find all import statements
rg "^import |^from " src/ --no-filename | sort | uniq

# Or use a more structured approach
rg "^import |^from " src/ -o | sort | uniq -c | sort -rn
```

**Analysis:**
```markdown
### Import Analysis

| Import | Used In | Declared | Status |
|--------|---------|----------|--------|
| typer | src/cli.py | Yes | OK |
| requests | src/api.py | Yes | OK |
| unused_lib | Not found | Yes | UNUSED |
| stdlib_module | src/utils.py | No (stdlib) | OK |
| undeclared_lib | src/feature.py | No | MISSING |
```

**Validation:**
- [ ] All imports mapped to packages
- [ ] Unused and missing dependencies identified

### Step 3: Detect Unused Dependencies

**What to do:**
Identify packages declared in `pyproject.toml` that are never imported.

**For each unused dependency:**
```markdown
### [package_name]
- **Declared in**: pyproject.toml [dependencies / dev-dependencies]
- **Imported**: No / Only in dead code
- **Recommendation**: Remove / Keep (reason: ____)
```

**Before removing:**
- Check if it's a transitive dependency that another package needs
- Check if it's used in scripts, not just `src/`
- Check if it's a build-time or runtime plugin (may not appear as import)

**Commands to remove:**
```bash
uv remove <package-name>
```

**Validation:**
- [ ] All unused dependencies identified
- [ ] False positives excluded (plugins, scripts, transitive)
- [ ] Removal commands prepared

### Step 4: Scan for Vulnerabilities

**What to do:**
Check all dependencies for known CVEs.

**Commands:**
```bash
# Using safety (if installed)
uv run safety check --json

# Using pip-audit (if installed)
uv run pip-audit --desc

# Manual check for specific package
uv run pip show <package-name>
```

**Output:**
```markdown
### Vulnerability Report

| Package | Installed | CVE | Severity | Description | Fix Version |
|---------|-----------|-----|----------|-------------|-------------|
| requests | 2.28.0 | CVE-2023-XXXX | HIGH | Unintended leak of Proxy-Authorization header | 2.31.0 |
| pillow | 9.0.0 | CVE-2023-YYYY | MEDIUM | Buffer overflow in image parsing | 9.5.0 |
```

**For each vulnerability:**
- **Critical/High**: Update immediately, blocking
- **Medium**: Update before next release
- **Low**: Update when convenient

**Fix commands:**
```bash
uv add <package-name>==<fix-version>
uv sync
```

**Validation:**
- [ ] All dependencies scanned for CVEs
- [ ] Critical and high vulnerabilities have fix plan

### Step 5: Check License Compatibility

**What to do:**
Verify dependency licenses are compatible with your project.

**Common license concerns:**
- **GPL/AGPL**: Copyleft, may require source disclosure
- **LGPL**: Linking allowed, but modifications to the library itself must be shared
- **MIT/BSD/Apache**: Permissive, generally safe
- **Proprietary**: Check terms carefully

**Commands:**
```bash
# List licenses (if pip-licenses is available)
uv run pip-licenses --format=markdown
```

**Validation:**
- [ ] All dependency licenses reviewed
- [ ] No incompatible licenses in production dependencies

### Step 6: Detect Circular Imports

**What to do:**
Check for circular import patterns that cause runtime issues.

**Commands:**
```bash
# Manual check — look for import chains
rg "^from src\." src/ --no-filename | sort | uniq
```

**Common circular pattern:**
```python
# module_a.py
from src.module_b import something

# module_b.py
from src.module_a import something_else
```

**Fix options:**
- Extract shared code to a third module
- Use lazy imports (import inside function)
- Restructure to fix dependency direction

**Validation:**
- [ ] No circular imports detected
- [ ] Import direction follows high → low convention

### Step 7: Generate Report

**What to do:**
Compile findings into a dependency health report.

**Template:**
```markdown
# Dependency Audit Report — YYYY-MM-DD

## Summary
- Total dependencies: [count]
- Unused: [count]
- Vulnerabilities: [critical] critical, [high] high, [medium] medium
- License issues: [count]
- Circular imports: [count]

## Actions Required

### Immediate (blocking)
- [ ] Update [package] from [version] to [version] (CVE-XXXX)

### Before Next Release
- [ ] Remove unused [package]
- [ ] Update [package] from [version] to [version]

### Backlog
- [ ] Consider replacing [package] with lighter alternative
- [ ] Evaluate if [package] is still maintained

## Dependency Health
- Production: [count] packages, [oldest_update_age] since last update
- Development: [count] packages
- Health score: [ratio of up-to-date packages]
```

**Save to:** `.agent/reviews/YYYY-MM-DD/ - Dependency Audit.md`

**Validation:**
- [ ] Report complete
- [ ] Actions prioritized by urgency

---

## Validation

### Success Criteria
- [ ] All imports mapped against declarations
- [ ] Unused dependencies identified
- [ ] CVE scan complete with no critical/high vulnerabilities
- [ ] Licenses reviewed
- [ ] No circular imports
- [ ] Report generated

### Verification Commands
```bash
uv sync  # Verify all dependencies resolve
uv run pytest -q  # Verify nothing breaks after changes
uv run ruff check .
```

---

## Rollback

### If Removing a Dependency Breaks Things
```bash
# Re-add the dependency
uv add <package-name>
uv sync

# Or revert pyproject.toml
git checkout pyproject.toml uv.lock
uv sync
```

### If Updating Causes Regressions
```bash
# Pin to previous version
uv add <package-name>==<old-version>
uv sync
uv run pytest -q
```

---

## Common Mistakes

1. **Removing transitive dependencies**: A package might be needed even if not directly imported — check the dependency tree.
2. **Blindly updating**: Major version updates can have breaking changes. Read changelogs first.
3. **Ignoring dev dependencies**: Dev tools with CVEs can still be exploited in CI environments.
4. **Skipping license checks**: License violations have legal consequences, not just technical ones.
5. **Not testing after changes**: Always run the full test suite after dependency changes.

---

## Auto-Trigger Suggestions

- **Before releases**: Full dependency audit
- **After `uv add`**: Quick CVE check on the new package
- **Monthly**: Full audit even if no changes
- **After security incidents**: Immediate CVE scan
- **When reducing bundle size**: Focus on unused dependency removal

---

## Related Skills

- **security-hardening**: Dependency CVEs feed into security hardening
- **code-review**: Dependency changes should be reviewed
- **environment-setup**: Environment configuration depends on dependency list

---

## Links

- **Context**: `.agent/CONTEXT.md`
- **Principles**: `.agent/PRINCIPLES.md`
- **Security Reviewer Agent**: `.agent/VIBE_CRITIQUE_PROMPTS.md` (Agent 3)
- **Security Guidelines**: `docs/security.md`
- **Skills Catalog**: `.agent/skills/CATALOG.md`

---

## Examples

### Example 1: Monthly Dependency Audit

**Findings:**
- 3 unused dev dependencies removed (saved 15MB)
- 2 medium CVEs found, packages updated
- 1 circular import detected between `services/user.py` and `services/auth.py`
- All licenses compatible

**Actions taken:** Removed unused packages, updated vulnerable ones, extracted shared logic to `services/_shared.py` to break circular import.

### Example 2: Quick Audit After Adding a Package

**Scenario:** Just ran `uv add httpx` for a new HTTP client.

**Check:**
- `httpx` imported in code? Yes, `src/api/client.py`
- CVEs? None
- License? BSD-3, compatible
- Conflicts with existing `requests`? No, different use cases

**Result:** Package approved. No issues found.

---

**Know what you depend on. Verify it's safe. Remove what you don't need.**
