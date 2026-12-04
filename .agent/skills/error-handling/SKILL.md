---
name: error-handling
description: "Add structured error handling patterns to modules and APIs: retry, fallback, graceful degradation, and safe error responses."
pack: web
metadata:
  trigger-keywords: "error handling, resilience, retry, fallback, graceful degradation, fault tolerance"
  trigger-patterns: "^add error handling, ^handle errors, ^make resilient, ^add retry"
---

# Error Handling Skill

Add structured failure handling to code using proven resilience patterns. Turns silent failures and crashes into controlled, logged, recoverable behavior.

---

## When to Use

- Building new services, APIs, or data pipelines
- Adding resilience to existing code after production incidents
- Before releasing critical paths to production
- When code has unhandled exception paths
- After edge case analysis reveals failure modes

**Do NOT use when:**
- Adding error handling to trivial, pure functions
- The existing error handling is already adequate
- Working on prototype/exploratory code (fail fast is fine during exploration)

---

## Inputs

### Required
- Target module/API: Code to harden
- Failure scenarios: What can go wrong (from pre-mortem or edge case analysis)

### Optional
- SLA requirements: Acceptable failure rates and recovery times
- Logging configuration: Where errors should be logged
- User-facing context: Whether errors reach end users

---

## Steps

### Step 1: Identify Failure Modes

**What to do:**
Catalog every way the target code can fail. Categorize by type and severity.

**Failure categories:**

| Category | Examples | Recovery |
|----------|----------|----------|
| Transient | Network timeout, temporary service down, rate limit | Retry with backoff |
| Permanent | Invalid input, resource not found, permission denied | Return meaningful error |
| Partial | Batch partially processed, some items failed | Report failures, keep successes |
| Cascading | Dependency failure propagates upstream | Circuit breaker, isolation |

**Template:**
```markdown
### Failure Mode Analysis: [Module Name]

| # | Failure | Category | Severity | Frequency | Current Handling |
|---|---------|----------|----------|-----------|------------------|
| 1 | Database connection lost | Transient | High | Rare | Unhandled |
| 2 | Invalid user input | Permanent | Medium | Common | ValueError |
| 3 | External API timeout | Transient | High | Occasional | Unhandled |
| 4 | Disk full | Permanent | Critical | Rare | Unhandled |
```

**Validation:**
- [ ] All failure modes cataloged
- [ ] Each categorized as transient/permanent/partial/cascading
- [ ] Current handling status noted

### Step 2: Implement Handlers by Category

**What to do:**
Apply the appropriate pattern for each failure category.

#### Transient Failures — Retry with Backoff

```python
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type
import logging

logger = logging.getLogger(__name__)

@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=1, max=30),
    retry=retry_if_exception_type((ConnectionError, TimeoutError)),
    before_sleep=lambda retry_state: logger.warning(
        f"Retry {retry_state.attempt_number} after error: {retry_state.outcome.exception()}"
    ),
)
def fetch_external_data(url: str) -> dict:
    """Fetch data from external API with automatic retry."""
    response = requests.get(url, timeout=10)
    response.raise_for_status()
    return response.json()
```

#### Permanent Failures — Meaningful Error Types

```python
class ServiceError(Exception):
    """Base error for this service."""
    pass

class ResourceNotFoundError(ServiceError):
    """Requested resource does not exist."""
    def __init__(self, resource_type: str, resource_id: str):
        self.resource_type = resource_type
        self.resource_id = resource_id
        super().__init__(f"{resource_type} '{resource_id}' not found")

class ValidationError(ServiceError):
    """Input validation failed."""
    def __init__(self, field: str, reason: str):
        self.field = field
        self.reason = reason
        super().__init__(f"Validation failed for '{field}': {reason}")

class ExternalServiceError(ServiceError):
    """External service call failed after retries."""
    def __init__(self, service: str, detail: str):
        self.service = service
        super().__init__(f"External service '{service}' failed: {detail}")
```

#### Partial Failures — Report and Continue

```python
from dataclasses import dataclass, field

@dataclass
class BatchResult:
    total: int = 0
    succeeded: list = field(default_factory=list)
    failed: list = field(default_factory=list)

    @property
    def success_rate(self) -> float:
        return len(self.succeeded) / self.total if self.total > 0 else 0.0

def process_batch(items: list) -> BatchResult:
    result = BatchResult(total=len(items))
    for item in items:
        try:
            processed = process_item(item)
            result.succeeded.append(processed)
        except Exception as e:
            logger.error(f"Failed to process item {item.id}: {e}")
            result.failed.append({"item": item.id, "error": str(e)})
    return result
```

#### Cascading Failures — Circuit Breaker Pattern

```python
import time
from functools import wraps

class CircuitBreaker:
    """Prevent cascading failures by breaking the circuit after threshold."""

    def __init__(self, failure_threshold: int = 5, recovery_timeout: float = 60.0):
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.failure_count = 0
        self.last_failure_time: float | None = None
        self.state = "closed"  # closed, open, half-open

    def __call__(self, func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            if self.state == "open":
                if time.time() - self.last_failure_time > self.recovery_timeout:
                    self.state = "half-open"
                else:
                    raise ExternalServiceError(
                        func.__name__, "Circuit breaker is open"
                    )

            try:
                result = func(*args, **kwargs)
                if self.state == "half-open":
                    self.state = "closed"
                    self.failure_count = 0
                return result
            except Exception as e:
                self.failure_count += 1
                self.last_failure_time = time.time()
                if self.failure_count >= self.failure_threshold:
                    self.state = "open"
                    logger.error(
                        f"Circuit breaker opened for {func.__name__} "
                        f"after {self.failure_count} failures"
                    )
                raise

        return wrapper
```

**Validation:**
- [ ] Each failure category has an appropriate pattern
- [ ] Patterns are applied consistently

### Step 3: Add Structured Error Logging

**What to do:**
Ensure all error paths log appropriately — enough for debugging, not enough for information leakage.

**Pattern:**
```python
import logging
import structlog

logger = structlog.get_logger()

def safe_operation(data: dict) -> dict:
    try:
        result = risky_operation(data)
        logger.info("operation_completed", operation="safe_operation", input_size=len(data))
        return result
    except ValidationError as e:
        logger.warning("validation_failed", operation="safe_operation", field=e.field, reason=e.reason)
        raise
    except ExternalServiceError as e:
        logger.error("external_service_failed", operation="safe_operation", service=e.service)
        raise ServiceError("Unable to process request. Please try again.") from None
    except Exception as e:
        logger.error("unexpected_error", operation="safe_operation", error=str(e), exc_info=True)
        raise ServiceError("An unexpected error occurred.") from None
```

**Rules:**
- Log the error type and context for debugging
- Never log passwords, tokens, or PII
- User-facing errors are generic
- Internal logs are detailed (but sanitized)

**Validation:**
- [ ] Error paths have logging
- [ ] No sensitive data in log output
- [ ] User-facing errors are generic

### Step 4: Add Error Path Tests

**What to do:**
Write tests that verify the error handling works correctly.

**Pattern:**
```python
class TestErrorHandling:
    """Tests for error handling in module."""

    def test_retry_on_transient_failure(self, mock_api):
        """Verify retry occurs on transient errors."""
        mock_api.side_effect = [ConnectionError(), ConnectionError(), {"data": "ok"}]
        result = fetch_external_data("http://test.com/api")
        assert result == {"data": "ok"}
        assert mock_api.call_count == 3

    def test_max_retries_exceeded(self, mock_api):
        """Verify error raised after max retries."""
        mock_api.side_effect = ConnectionError()
        with pytest.raises(ConnectionError):
            fetch_external_data("http://test.com/api")

    def test_validation_error_content(self):
        """Verify validation error has correct details."""
        with pytest.raises(ValidationError) as exc_info:
            validate_email("not-an-email")
        assert exc_info.value.field == "email"

    def test_circuit_breaker_opens(self):
        """Verify circuit breaker opens after threshold."""
        breaker = CircuitBreaker(failure_threshold=3, recovery_timeout=10)
        for _ in range(3):
            with pytest.raises(Exception):
                breaker(lambda: (_ for _ in ()).throw(Exception))()
        assert breaker.state == "open"

    def test_batch_partial_failure(self):
        """Verify batch result tracks partial failures."""
        result = process_batch([good_item, bad_item, good_item])
        assert result.success_rate == pytest.approx(0.667, abs=0.01)
        assert len(result.failed) == 1
```

**Validation:**
- [ ] Every error path has a test
- [ ] Tests verify both the error type and message
- [ ] Tests verify retry/backoff behavior
- [ ] Tests verify logging occurs (optional, for critical paths)

### Step 5: Verify Error Safety

**What to do:**
Confirm error responses don't leak sensitive information.

**Check:**
```bash
# Search for potential information leakage in error responses
rg "traceback" src/
rg "stack trace" src/
rg "exception.*str" src/ --type py
rg "print.*exception" src/ --type py
```

**Validation:**
- [ ] No stack traces in user-facing error responses
- [ ] No SQL queries in error messages
- [ ] No file paths in error messages
- [ ] No secrets in log output

---

## Validation

### Success Criteria
- [ ] All failure modes identified and categorized
- [ ] Handlers implemented per category
- [ ] Structured logging added to error paths
- [ ] Error path tests written and passing
- [ ] No information leakage in error responses

### Verification Commands
```bash
uv run pytest tests/ -k "error" -v
uv run pytest -q
uv run ruff check .
```

---

## Rollback

### Remove Error Handling Layer
```bash
git log --oneline -5
git revert <error-handling-commit>
```

### If Retry Logic Causes Issues
Remove the retry decorator and let errors propagate immediately:
```python
# Replace
@retry(stop=stop_after_attempt(3), ...)
def fetch_data(url): ...

# With
def fetch_data(url): ...
```

---

## Common Mistakes

1. **Catching all exceptions silently**: `except Exception: pass` hides bugs. Always log or re-raise.
2. **Over-retrying**: Not all errors are transient. Only retry on retryable errors.
3. **Retry storms**: Exponential backoff is mandatory. Fixed retry intervals amplify load during outages.
4. **Generic error messages for developers**: Internal errors should be specific. Generic messages are for end users only.
5. **Testing only the happy path**: Error paths need tests too. Untested error handling is broken error handling.

---

## Auto-Trigger Suggestions

- **When building new API endpoints or services**: Add error handling from the start
- **After pre-mortem identifies failure risks**: Implement mitigations through error handling
- **After production incidents**: Add error handling for the failure mode that occurred
- **During code review**: Flag unhandled exception paths
- **Before release**: Verify all critical paths have error handling

---

## Related Skills

- **pre-mortem**: Identifies failure modes that need error handling
- **code-review**: Checks for unhandled exception paths
- **security-hardening**: Error handling and information leakage overlap
- **test-writer**: Error path tests follow test-writer patterns
- **api-endpoint**: API endpoints need consistent error response formats

---

## Links

- **Context**: `.agent/CONTEXT.md`
- **Principles**: `.agent/PRINCIPLES.md`
- **Edge Case Challenger Agent**: `.agent/VIBE_CRITIQUE_PROMPTS.md` (Agent 5)
- **Decision Log**: `.agent/tasks/decision-log.md`
- **Skills Catalog**: `.agent/skills/CATALOG.md`

---

## Examples

### Example 1: Hardening a Data Pipeline

**Scenario:** A pipeline fetches data from 3 external APIs and writes to a database.

**Failure modes identified:**
1. API timeout (transient) — retry with backoff
2. API returns invalid data (permanent) — skip and log, continue with other sources
3. Database write fails (transient) — retry, then dead letter queue
4. All APIs fail (cascading) — circuit breaker, return cached data

**Result:** Pipeline now processes partial data successfully, retries transient failures, and falls back to cache when all sources are down.

### Example 2: Hardening an API Endpoint

**Scenario:** A search endpoint queries the database and returns results.

**Failure modes identified:**
1. Invalid query syntax (permanent) — return 400 with validation error
2. Database timeout (transient) — retry once, then return 503
3. No results found (not a failure) — return 200 with empty list
4. Auth token expired (permanent) — return 401

**Result:** Every failure case has a specific HTTP status code, a user-safe message, and detailed server-side logging.

---

**Handle every failure. Log for debugging. Hide from users.**
