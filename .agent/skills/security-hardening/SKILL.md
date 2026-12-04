---
name: security-hardening
description: "Systematically audit and harden code against OWASP Top 10, injection attacks, auth flaws, and secret exposure."
pack: web
metadata:
  trigger-keywords: "security, hardening, owasp, vulnerability, audit security, security check"
  trigger-patterns: "^security hardening, ^security audit, ^owasp check"
---

# Security Hardening Skill

Move beyond scanning to actively harden code against common vulnerability categories. Produces specific fixes, not just findings.

---

## When to Use

- Before production deployment
- After adding new API endpoints or input handlers
- After adding new dependencies
- After changes to authentication or authorization logic
- Periodic security review (monthly recommended)
- When handling user data, payments, or sensitive information

**Do NOT use when:**
- No code changes since last security review
- Only documentation or test changes made
- Working on isolated internal utilities with no external input

---

## Inputs

### Required
- Codebase path: Root of code to audit
- Architecture doc: System overview for trust boundary identification
- Deployment target: Where this code runs (affects threat model)

### Optional
- Previous security reviews: `.agent/reviews/` history
- Known vulnerabilities: Any reported issues
- Compliance requirements: GDPR, HIPAA, PCI, etc.

---

## Steps

### Step 1: Identify Trust Boundaries

**What to do:**
Map where untrusted data enters the system and where sensitive data exits.

**Template:**
```markdown
### Trust Boundaries
| Boundary | Type | Data Flow | Risk Level |
|----------|------|-----------|------------|
| API endpoints | Input | External → Application | High |
| CLI arguments | Input | User → Application | Medium |
| File uploads | Input | External → Storage | High |
| Database reads | Input | Database → Application | Medium |
| Log output | Output | Application → Logs | Medium |
| API responses | Output | Application → External | Medium |
| Error messages | Output | Application → User | High |
```

**Validation:**
- [ ] All entry points identified
- [ ] All exit points identified
- [ ] Risk level assigned to each

### Step 2: OWASP Top 10 Checklist

**What to do:**
Run through each OWASP Top 10 category against the codebase.

**Checklist:**

#### A01 — Broken Access Control
- [ ] Endpoints enforce authorization (not just authentication)
- [ ] Users can't access other users' resources by changing IDs
- [ ] Admin endpoints are restricted to admin roles
- [ ] CORS is configured correctly (not `*` in production)
- [ ] Rate limiting is in place for sensitive endpoints

#### A02 — Cryptographic Failures
- [ ] Passwords hashed with bcrypt/argon2 (not MD5/SHA1)
- [ ] TLS/HTTPS enforced for all connections
- [ ] Sensitive data encrypted at rest
- [ ] No sensitive data in URLs or query parameters
- [ ] Strong key management (not hardcoded)

#### A03 — Injection
- [ ] SQL queries use parameterized statements (no string formatting)
- [ ] User input is sanitized before rendering in HTML (XSS)
- [ ] Shell commands use parameterized calls (no `subprocess` with shell=True + user input)
- [ ] File paths are validated (no path traversal)
- [ ] Input validation on all external data

#### A04 — Insecure Design
- [ ] Threat modeling done for sensitive flows
- [ ] Fail-safe defaults (deny by default)
- [ ] Defense in depth (multiple layers of protection)
- [ ] Security controls documented

#### A05 — Security Misconfiguration
- [ ] Debug mode disabled in production
- [ ] Default credentials changed
- [ ] Unnecessary features/services disabled
- [ ] Security headers present (CSP, HSTS, X-Frame-Options)
- [ ] Error pages don't leak stack traces

#### A06 — Vulnerable Components
- [ ] Dependencies audited for known CVEs
- [ ] Dependencies pinned to specific versions
- [ ] Unused dependencies removed
- [ ] Dependencies updated to latest secure versions

#### A07 — Authentication Failures
- [ ] Strong password policies enforced
- [ ] Account lockout after failed attempts
- [ ] Session management is secure (httpOnly, secure, sameSite cookies)
- [ ] Multi-factor authentication for sensitive operations
- [ ] JWT tokens have expiration and are validated

#### A08 — Data Integrity Failures
- [ ] Software supply chain verified (lockfile integrity)
- [ ] CI/CD pipeline has integrity checks
- [ ] User input is validated before processing
- [ ] Auto-update mechanisms verify signatures

#### A09 — Logging and Monitoring Failures
- [ ] Security events are logged (auth failures, access denied)
- [ ] Logs don't contain sensitive data (passwords, tokens)
- [ ] Log integrity is protected
- [ ] Alerting on suspicious activity patterns

#### A10 — Server-Side Request Forgery
- [ ] URL validation on user-provided URLs
- [ ] Outbound requests restricted to allowlisted domains
- [ ] No raw IP addresses accepted from user input
- [ ] Response validation for outbound requests

**Validation:**
- [ ] All 10 categories reviewed
- [ ] Every checkbox has a pass/fail/na status

### Step 3: Scan for Secrets

**What to do:**
Search for leaked credentials, API keys, tokens, and secrets.

**Commands:**
```bash
# Check for common secret patterns in code
rg -i "password\s*=\s*['\"]" src/
rg -i "api_key\s*=\s*['\"]" src/
rg -i "secret\s*=\s*['\"]" src/
rg -i "token\s*=\s*['\"]" src/
rg -i "-----BEGIN.*PRIVATE KEY-----" .

# Check git history for accidentally committed secrets
git log --all --full-history -p -- "*.env" "*.pem" "*.key"

# Run bandit (already in pre-commit, but do a full scan)
uv run bandit -r src/ -f json -o bandit-report.json
```

**Common patterns to search:**
```
password = "..."
api_key = "..."
secret_key = "..."
token = "..."
Bearer ...
BEGIN RSA PRIVATE KEY
BEGIN EC PRIVATE KEY
```

**Validation:**
- [ ] No hardcoded secrets found
- [ ] No secrets in git history
- [ ] `.env` files are in `.gitignore`
- [ ] Bandit report is clean or findings are documented

### Step 4: Audit Input Validation

**What to do:**
Verify all entry points validate and sanitize input.

**Audit template:**
```markdown
### Input Validation Audit

| Entry Point | Input Type | Validation | Sanitization | Status |
|-------------|-----------|------------|--------------|--------|
| POST /users | JSON body | Pydantic schema | N/A | Pass |
| GET /search | Query params | Length limit | SQL escaping | Pass |
| POST /upload | File upload | Type, size | Filename sanitize | Warn: no size limit |
| CLI command | Args | Click/typer types | N/A | Pass |
```

**Rules:**
- All user input is validated on the server side
- Validation happens before any processing
- Error messages are generic (no "username exists" information leakage)
- File uploads have type and size limits

**Code pattern for validation:**
```python
from pydantic import BaseModel, EmailStr, field_validator

class UserCreate(BaseModel):
    email: EmailStr
    name: str

    @field_validator("name")
    @classmethod
    def name_must_be_reasonable(cls, v: str) -> str:
        if len(v) > 200:
            raise ValueError("Name too long")
        if not v.strip():
            raise ValueError("Name cannot be empty")
        return v.strip()
```

**Validation:**
- [ ] All entry points audited
- [ ] Missing validation identified
- [ ] Error messages reviewed for information leakage

### Step 5: Audit Authentication and Authorization

**What to do:**
Verify auth mechanisms are correctly implemented.

**Checklist:**
- [ ] Passwords hashed with strong algorithm (bcrypt, argon2)
- [ ] Session tokens are cryptographically random
- [ ] Tokens have expiration and are validated on every request
- [ ] Logout invalidates the session/token server-side
- [ ] Password reset flow is secure (time-limited token, single use)
- [ ] API endpoints check authorization, not just authentication
- [ ] Role-based access control is enforced at the route level
- [ ] No privilege escalation paths (user can't grant themselves admin)

**Validation:**
- [ ] All auth checks pass
- [ ] Authorization is enforced at every protected endpoint

### Step 6: Audit Error Handling for Leakage

**What to do:**
Verify errors don't expose sensitive information.

**Check:**
```python
# BAD — leaks internal details
@app.exception_handler(Exception)
async def handler(request, exc):
    return JSONResponse({"error": str(exc), "traceback": traceback.format_exc()})

# GOOD — generic error, details logged server-side
@app.exception_handler(Exception)
async def handler(request, exc):
    logger.error(f"Unhandled error: {exc}", exc_info=True)
    return JSONResponse({"error": "Internal server error"}, status_code=500)
```

**Validation:**
- [ ] Error responses don't contain stack traces
- [ ] Error responses don't contain SQL queries
- [ ] Error responses don't contain internal paths or file names
- [ ] Errors are logged server-side for debugging

### Step 7: Generate Report and Fixes

**What to do:**
Compile findings and provide specific fixes.

**Report template:**
```markdown
# Security Hardening Report — YYYY-MM-DD

## Summary
- **Critical**: [count] — Must fix before deploy
- **High**: [count] — Fix within 24 hours
- **Medium**: [count] — Fix within sprint
- **Low**: [count] — Backlog

## Findings

### [CRITICAL] [Title]
- **Category**: OWASP A0X
- **Location**: `file.py:line`
- **Description**: [What's wrong]
- **Fix**: [Specific code change]
- **Status**: Fixed / Pending

### [HIGH] [Title]
...
```

**Save to:** `.agent/reviews/YYYY-MM-DD/ - Security Hardening.md`

**Validation:**
- [ ] All findings documented with severity
- [ ] Critical and high findings have specific fix code
- [ ] Report saved to reviews directory

---

## Validation

### Success Criteria
- [ ] OWASP Top 10 checklist complete
- [ ] No secrets in code or git history
- [ ] Input validation audit complete
- [ ] Auth/authorization audit complete
- [ ] Error handling audit complete
- [ ] All critical/high findings have fixes
- [ ] Bandit scan clean

### Verification Commands
```bash
uv run bandit -r src/ -f json -o bandit-report.json
uv run ruff check .
uv run pytest -q
```

---

## Rollback

### If Security Patch Breaks Functionality
```bash
git log --oneline -5  # Find the security patch commit
git revert <commit-hash>
# Investigate the breakage, apply a corrected patch
```

### If Hardening Changes Are Too Invasive
```bash
# Review what changed
git diff HEAD~N..HEAD --stat
# Selectively revert specific files
git checkout HEAD~N -- path/to/problematic/file.py
```

---

## Common Mistakes

1. **Scanning without fixing**: The goal is hardened code, not a report. Every finding should have a fix.
2. **Ignoring medium findings**: Medium findings compound. Fix them before they become critical.
3. **Over-reporting false positives**: Use severity honestly. Crying wolf reduces trust in security reports.
4. **Fixing symptoms, not causes**: If SQL injection is found in one endpoint, check all endpoints.
5. **Breaking functionality**: Test after every security patch. Security that breaks the app helps no one.

---

## Auto-Trigger Suggestions

- **Before production deployment**: Run full security hardening
- **After adding new API endpoints**: Audit input validation for new endpoints
- **After adding authentication/payment/user-data features**: Full auth audit
- **After `uv add` for new dependencies**: Dependency vulnerability check
- **Monthly**: Full security review even if no code changes
- **After security incidents**: Immediate full audit

---

## Related Skills

- **dependency-audit**: Deeper dependency analysis for CVEs and license issues
- **code-review**: Security findings feed into code review checklist
- **error-handling**: Error handling audit overlaps with security error leakage
- **environment-setup**: Secrets management and env var configuration

---

## Links

- **Context**: `.agent/CONTEXT.md`
- **Principles**: `.agent/PRINCIPLES.md`
- **Security Reviewer Agent**: `.agent/VIBE_CRITIQUE_PROMPTS.md` (Agent 3)
- **Security Guidelines**: `docs/security.md`
- **Reviews Directory**: `.agent/reviews/`
- **Skills Catalog**: `.agent/skills/CATALOG.md`

---

## Examples

### Example 1: Hardening a New API Endpoint

**Scenario:** Just added `POST /api/users` endpoint.

**Findings:**
- [MEDIUM] No rate limiting on registration endpoint — add rate limiter
- [LOW] Error message "Email already registered" leaks user existence — change to generic "Invalid registration data"

**Fixes applied:**
- Added `@rate_limit(max_calls=5, period=60)` decorator
- Changed error message to generic response
- Added logging for registration attempts

### Example 2: Monthly Security Review

**Scenario:** Routine monthly check of existing codebase.

**Process:** Full OWASP Top 10 checklist, secrets scan, dependency audit, error handling review.

**Findings:**
- [HIGH] `requests` library has known CVE — updated from 2.28.0 to 2.31.0
- [MEDIUM] Debug mode enabled in staging config — set `DEBUG=false`
- [LOW] Missing security headers on API responses — added CSP and HSTS middleware

---

**Don't just find vulnerabilities. Fix them.**
