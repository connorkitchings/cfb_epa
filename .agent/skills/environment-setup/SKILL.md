---
name: environment-setup
description: "Configure development, staging, and production environments with validation, secrets management, and documentation."
pack: infrastructure
metadata:
  trigger-keywords: "environment setup, env config, configure environment, setup project, onboarding"
  trigger-patterns: "^setup environment, ^configure env, ^init environment, ^onboard"
---

# Environment Setup Skill

Standardize environment configuration across dev, staging, and production. Ensures required variables are documented, validated at startup, and secrets are handled securely.

---

## When to Use

- New project setup
- Onboarding new developers
- Adding new deployment targets (staging, production)
- After adding configuration-dependent features
- When environment issues cause bugs

**Do NOT use when:**
- Environment is already configured and working
- Only adding a single new env var (just add it to `.env.template`)

---

## Inputs

### Required
- Project type: CLI, API, web app, data pipeline, etc.
- Target environments: dev, staging, production (which apply)

### Optional
- Existing configuration: Current env vars and config files
- Secrets list: What sensitive values need management
- Deployment target: Local, cloud, containerized

---

## Steps

### Step 1: Inventory Configuration Needs

**What to do:**
Scan the codebase for all configuration references and identify what needs to be externalized.

**Commands:**
```bash
# Find environment variable references
rg "os\.environ|os\.getenv|environ\.get" src/ --no-heading
rg "ENV|config|settings" src/ -i --type py -l
```

**Output template:**
```markdown
### Configuration Inventory

| Variable | Type | Used In | Default | Required | Description |
|----------|------|---------|---------|----------|-------------|
| DATABASE_URL | string | src/data/ | None | Yes | PostgreSQL connection string |
| LOG_LEVEL | string | src/utils/ | INFO | No | Logging verbosity |
| API_KEY_EXTERNAL | secret | src/api/ | None | Yes | External service auth |
| DEBUG | boolean | src/config/ | false | No | Enable debug mode |
| PORT | integer | src/api/ | 8000 | No | API server port |
```

**Validation:**
- [ ] All configuration references found
- [ ] Each variable has type, location, and description
- [ ] Secrets identified and marked

### Step 2: Create Environment Template

**What to do:**
Create a `.env.template` file documenting all required variables.

**Pattern:**
```bash
# .env.template
# Copy to .env and fill in values. Never commit .env to git.

# === Required ===

# Database connection string
# Format: postgresql://user:password@host:port/database
DATABASE_URL=

# External API authentication
# Obtain from: https://service.example.com/settings/api-keys
API_KEY_EXTERNAL=

# === Optional (has defaults) ===

# Logging level: DEBUG, INFO, WARNING, ERROR
# Default: INFO
LOG_LEVEL=INFO

# Enable debug mode (never use in production)
# Default: false
DEBUG=false

# API server port
# Default: 8000
PORT=8000

# === Feature Flags ===

# Enable experimental feature X
# Default: false
ENABLE_FEATURE_X=false
```

**Rules:**
- Required variables listed first with no defaults
- Each variable has a comment explaining purpose
- Secrets have a note about where to obtain the value
- No actual secret values in the template

**Validation:**
- [ ] `.env.template` created with all variables
- [ ] No actual secrets in the template
- [ ] Each variable documented

### Step 3: Add Startup Validation

**What to do:**
Add configuration validation that fails fast on missing or invalid values.

**Pattern:**
```python
# src/config.py
import os
from dataclasses import dataclass


@dataclass
class Config:
    """Application configuration with validation."""

    database_url: str
    api_key_external: str
    log_level: str = "INFO"
    debug: bool = False
    port: int = 8000

    @classmethod
    def from_env(cls) -> "Config":
        """Load configuration from environment variables."""
        database_url = os.getenv("DATABASE_URL")
        if not database_url:
            raise EnvironmentError(
                "DATABASE_URL is required. "
                "Set it in .env or environment."
            )

        api_key = os.getenv("API_KEY_EXTERNAL")
        if not api_key:
            raise EnvironmentError(
                "API_KEY_EXTERNAL is required. "
                "Obtain from https://service.example.com/settings/api-keys"
            )

        log_level = os.getenv("LOG_LEVEL", "INFO").upper()
        if log_level not in ("DEBUG", "INFO", "WARNING", "ERROR"):
            raise ValueError(
                f"LOG_LEVEL must be DEBUG, INFO, WARNING, or ERROR. "
                f"Got: {log_level}"
            )

        return cls(
            database_url=database_url,
            api_key_external=api_key,
            log_level=log_level,
            debug=os.getenv("DEBUG", "false").lower() == "true",
            port=int(os.getenv("PORT", "8000")),
        )


def get_config() -> Config:
    """Get or create configuration singleton."""
    return Config.from_env()
```

**Validation:**
- [ ] Missing required vars cause clear error message
- [ ] Invalid values cause clear error message
- [ ] Default values are sensible
- [ ] No secrets logged or printed during validation

### Step 4: Configure per Environment

**What to do:**
Create environment-specific configuration patterns.

**Pattern:**
```python
# src/config.py (extended)
import os

class Environment:
    DEV = "development"
    STAGING = "staging"
    PRODUCTION = "production"

    @classmethod
    def current(cls) -> str:
        return os.getenv("APP_ENV", cls.DEV)

    @classmethod
    def is_production(cls) -> bool:
        return cls.current() == cls.PRODUCTION

    @classmethod
    def is_dev(cls) -> bool:
        return cls.current() == cls.DEV
```

**Environment-specific rules:**
```markdown
### Development
- DEBUG=true
- LOG_LEVEL=DEBUG
- Local database
- Mock external services (optional)

### Staging
- DEBUG=false
- LOG_LEVEL=INFO
- Staging database
- Real external services (test keys)

### Production
- DEBUG=false (NEVER true)
- LOG_LEVEL=WARNING
- Production database
- Real external services (production keys)
- Additional security headers
```

**Validation:**
- [ ] Each environment has documented configuration
- [ ] Debug is never enabled in production
- [ ] Staging mirrors production as closely as possible

### Step 5: Secure Secrets Management

**What to do:**
Establish how secrets are managed without committing them to git.

**Approach by environment:**

| Environment | Method | Notes |
|-------------|--------|-------|
| Development | `.env` file (gitignored) | Never commit |
| Staging | Environment variables or secrets manager | No `.env` file on server |
| Production | Secrets manager (Vault, AWS SM, etc.) | No `.env` file on server |

**`.gitignore` entries:**
```gitignore
.env
.env.local
.env.*.local
*.pem
*.key
credentials.json
```

**Pre-commit hook (verify no secrets committed):**
```yaml
# Already in .pre-commit-config.yaml via bandit
# Additional check:
- repo: https://github.com/Yelp/detect-secrets
  rev: v1.4.0
  hooks:
    - id: detect-secrets
      args: ['--baseline', '.secrets.baseline']
```

**Validation:**
- [ ] `.env` is in `.gitignore`
- [ ] No secrets in git history
- [ ] Production secrets are not in code or config files

### Step 6: Add Health Check Endpoint

**What to do:**
Add an endpoint that validates configuration is correct at runtime.

**Pattern:**
```python
# src/api/endpoints/health.py
from fastapi import APIRouter

router = APIRouter()


@router.get("/health")
async def health_check():
    """Verify application is configured and running."""
    checks = {
        "status": "healthy",
        "config_valid": True,
    }

    try:
        config = get_config()
        checks["environment"] = Environment.current()
        checks["debug"] = config.debug
    except Exception as e:
        checks["status"] = "unhealthy"
        checks["config_valid"] = False
        checks["error"] = str(e)

    return checks
```

**Validation:**
- [ ] Health endpoint returns config status
- [ ] Health endpoint doesn't expose secrets
- [ ] Health endpoint is accessible without authentication

### Step 7: Document Setup

**What to do:**
Write setup instructions for each environment.

**Template (add to README or docs):**
```markdown
## Environment Setup

### First Time (Development)

1. Copy `.env.template` to `.env`
2. Fill in required values:
   - `DATABASE_URL`: Your local PostgreSQL connection string
   - `API_KEY_EXTERNAL`: Obtain from [link]
3. Run: `uv sync`
4. Verify: `uv run python -c "from src.config import get_config; get_config()"`
5. Start: `uv run python src/api/main.py`

### Staging Deployment

1. Set environment variables in deployment platform
2. Ensure `APP_ENV=staging`
3. Verify: `curl https://staging.example.com/health`

### Production Deployment

1. Configure secrets in secrets manager
2. Set environment variables via deployment platform
3. Ensure `APP_ENV=production` and `DEBUG=false`
4. Verify: `curl https://example.com/health`
```

**Validation:**
- [ ] Setup instructions exist for each environment
- [ ] Instructions are tested and accurate
- [ ] Links to obtain secrets are included

---

## Validation

### Success Criteria
- [ ] All configuration variables inventoried
- [ ] `.env.template` created with documentation
- [ ] Startup validation catches missing/invalid config
- [ ] Per-environment configuration documented
- [ ] Secrets management strategy defined
- [ ] Health check endpoint validates configuration
- [ ] Setup documentation complete

### Verification Commands
```bash
# Verify .env.template exists and has no secrets
cat .env.template
rg -i "password|secret|key.*=" .env.template

# Verify .env is gitignored
git check-ignore .env

# Verify startup validation works
uv run python -c "from src.config import get_config; get_config()"

# Verify health endpoint
curl http://localhost:8000/health
```

---

## Rollback

### Remove Configuration Changes
```bash
git checkout pyproject.toml
rm .env.template
git checkout src/config.py
uv sync
```

### If Startup Validation Breaks Existing Setup
```bash
# Temporarily disable strict validation
# Change raise to warning
git revert <validation-commit>
```

---

## Common Mistakes

1. **Putting secrets in `.env.template`**: Template is for documentation, not values. Use empty strings or placeholders like `<obtain-from-service>`.
2. **Over-validating in development**: Dev should be easy to start. Make most things optional with sensible defaults.
3. **Different config per developer**: Use `.env.local` (gitignored) for personal overrides, keep `.env.template` as the source of truth.
4. **Forgetting to update the template**: Every time you add an env var, update `.env.template` immediately.
5. **No startup validation**: The worst time to discover a missing env var is in production. Fail fast at startup.

---

## Auto-Trigger Suggestions

- **New project setup**: Full environment setup as part of initialization
- **New developer onboarding**: Point to setup documentation, verify health check
- **New deployment target**: Configure environment-specific settings
- **After adding config-dependent features**: Update template and validation
- **When environment issues cause bugs**: Audit configuration inventory

---

## Related Skills

- **security-hardening**: Secrets management is a security concern
- **dependency-audit**: Dependencies may have environment-specific requirements
- **web-init**: Web project setup includes environment configuration
- **code-review**: Verify new config is properly externalized

---

## Links

- **Context**: `.agent/CONTEXT.md`
- **Principles**: `.agent/PRINCIPLES.md`
- **Security Guidelines**: `docs/security.md`
- **Getting Started**: `docs/getting_started.md`
- **Decision Log**: `.agent/tasks/decision-log.md`
- **Skills Catalog**: `.agent/skills/CATALOG.md`

---

## Examples

### Example 1: Setting Up a New Project

**Inventory:** 5 required vars (DATABASE_URL, API_KEY, SECRET_KEY, REDIS_URL, S3_BUCKET), 3 optional (LOG_LEVEL, DEBUG, PORT).

**Result:** `.env.template` with all 8 variables documented, `src/config.py` with validation, health endpoint at `/health`, setup instructions in README.

### Example 2: Adding a New Feature That Needs Configuration

**Scenario:** Adding email sending, needs SMTP credentials.

**Steps:**
1. Add `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD` to inventory
2. Update `.env.template` with new section
3. Add to `Config` dataclass with validation
4. Update health check to verify SMTP connectivity
5. Document in setup instructions

**Result:** New feature has properly externalized config with validation.

---

**Fail fast on bad config. Never commit secrets. Document everything.**
