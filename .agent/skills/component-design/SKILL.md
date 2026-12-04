---
name: component-design
description: "Design a new module or component with clear interfaces, boundaries, and testability before implementation."
pack: planning
metadata:
  trigger-keywords: "new module, new component, design module, create service, design interface"
  trigger-patterns: "^design module, ^new module, ^create component, ^design component"
---

# Component Design Skill

Design a new module, package, or service with clear boundaries before writing implementation code. Defines the public interface, dependency direction, and test contract first.

---

## When to Use

- Creating a new module, package, or directory
- Adding a new service or domain concept
- Designing interfaces between system components
- Before implementing any significant new functionality

**Do NOT use when:**
- Adding a function to an existing module (just write it)
- Making a one-file change with no new abstractions
- The module already exists and just needs modification

---

## Inputs

### Required
- Module purpose: What responsibility this module owns
- Requirements: What it must do (functional and non-functional)
- Existing architecture: Where it fits in the system

### Optional
- Dependency map: What other modules exist
- Pre-mortem results: Risks to design around
- Performance constraints: SLAs or resource limits

---

## Steps

### Step 1: Define Responsibility

**What to do:**
Write a single sentence that describes what this module does. If you need "and", split into two modules.

**Template:**
```
The [module name] module is responsible for [one responsibility].
It is NOT responsible for [explicit exclusions].
```

**Validation:**
- [ ] Single sentence, no "and" or "also"
- [ ] Exclusions are explicit
- [ ] A new developer could understand the scope from this alone

### Step 2: Define Public Interface

**What to do:**
List every public function, class, and type the module exposes. This is the contract consumers rely on.

**Template:**
```python
# src/module_name/interface.py (or __init__.py exports)

def public_function(param: ParamType) -> ReturnType:
    """One-line description.

    Args:
        param: What this parameter represents

    Returns:
        What is returned and when

    Raises:
        SpecificError: When this error occurs
    """


class PublicClass:
    """One-line description."""

    def public_method(self, param: ParamType) -> ReturnType:
        """One-line description."""
        ...

    @property
    def public_property(self) -> ReturnType:
        """One-line description."""
        ...
```

**Rules:**
- Every public item has a docstring
- Types are explicit (no `Any` without justification)
- Error cases are documented in raises
- Keep the surface area minimal — add more later if needed

**Validation:**
- [ ] All public functions/classes listed
- [ ] Types are specified for all parameters and returns
- [ ] Error cases documented
- [ ] No unnecessary public items

### Step 3: Map Dependencies

**What to do:**
Identify what this module depends on (inward) and what depends on it (outward).

**Template:**
```markdown
### Dependencies (this module imports)
- `src/utils/logging.py` — Logging (acceptable: utility)
- `src/models/user.py` — User model (acceptable: data layer)
- `src/services/email.py` — Email service (questionable: consider interface)

### Dependents (other modules import this)
- `src/api/users.py` — API routes
- `src/services/notification.py` — Notification service

### Dependency Direction
High-level → This module → Low-level
[API/routes] → [This module] → [Models/utils]
```

**Rules:**
- Dependencies point downward (high-level to low-level)
- No circular dependencies (A imports B, B imports A)
- External services accessed through interfaces, not direct imports
- Questionable dependencies get flagged for review

**Validation:**
- [ ] All imports listed
- [ ] No circular dependencies
- [ ] Dependency direction is correct (high → low)
- [ ] Questionable dependencies flagged

### Step 4: Establish Boundaries

**What to do:**
Define what is public (exported) vs. private (internal implementation).

**Template:**
```markdown
### Public API (stable, others depend on this)
- `create_user()` — Consumer entry point
- `get_user()` — Consumer entry point
- `UserNotFoundError` — Public exception

### Private (internal, may change anytime)
- `_validate_email()` — Internal helper
- `_hash_password()` — Internal helper
- `_USER_CACHE` — Internal state

### Configuration (external inputs)
- `USER_SERVICE_TIMEOUT` — Env var, seconds
- `MAX_RETRIES` — Env var, count
```

**Rules:**
- Public API is minimal and stable
- Internal helpers prefixed with `_`
- Configuration is externalized (env vars, config files)
- State is encapsulated, not globally accessible

**Validation:**
- [ ] Public API is minimal
- [ ] Private items clearly marked
- [ ] Configuration externalized
- [ ] No global mutable state

### Step 5: Write Contract Tests

**What to do:**
Write tests for the public interface before implementation. These are the contract.

**Code Pattern:**
```python
# tests/test_module_name_contract.py

class TestPublicFunction:
    """Contract tests for public_function."""

    def test_happy_path(self):
        """Core behavior works with valid input."""
        result = public_function(valid_input)
        assert result == expected_output

    def test_error_case(self):
        """SpecificError raised for invalid input."""
        with pytest.raises(SpecificError):
            public_function(invalid_input)

    def test_boundary_condition(self):
        """Edge case at input boundary."""
        result = public_function(boundary_input)
        assert result is not None


class TestPublicClass:
    """Contract tests for PublicClass."""

    def test_creation(self):
        """Can be instantiated with valid config."""
        obj = PublicClass(valid_config)
        assert obj is not None

    def test_public_method(self):
        """Public method returns expected type."""
        obj = PublicClass(valid_config)
        result = obj.public_method(param)
        assert isinstance(result, ReturnType)
```

**Validation:**
- [ ] Every public function/class has contract tests
- [ ] Tests cover happy path, error cases, and boundaries
- [ ] Tests import only from public API
- [ ] Tests can run without implementation (will fail, but syntactically valid)

### Step 6: Create Module Structure

**What to do:**
Create the directory and file structure.

**Pattern:**
```
src/module_name/
├── __init__.py       # Public exports only
├── interface.py      # Public types and protocols (optional, for large modules)
├── service.py        # Core implementation
├── errors.py         # Module-specific exceptions
└── config.py         # Module configuration (if needed)

tests/
├── test_module_name_contract.py  # Contract tests
├── test_module_name_unit.py      # Implementation tests
└── fixtures/
    └── module_fixtures.py        # Test data and mocks
```

**`__init__.py` pattern:**
```python
from .service import public_function, PublicClass
from .errors import SpecificError

__all__ = ["public_function", "PublicClass", "SpecificError"]
```

**Validation:**
- [ ] Directory structure created
- [ ] `__init__.py` exports only public API
- [ ] Contract tests file exists
- [ ] No implementation code yet (just structure and imports)

### Step 7: Implement Against Contract

**What to do:**
Implement the module, running contract tests after each piece.

**Process:**
1. Implement the smallest piece needed for one test
2. Run that test — it should pass
3. Repeat until all contract tests pass
4. Run full test suite — nothing else should break

**Validation:**
- [ ] All contract tests pass
- [ ] Full test suite passes
- [ ] No public API changes from the original design (if changed, document why)

---

## Validation

### Success Criteria
- [ ] Single responsibility defined in one sentence
- [ ] Public interface documented with types and docstrings
- [ ] Dependencies mapped with correct direction
- [ ] Boundaries between public/private established
- [ ] Contract tests written and passing
- [ ] Module structure follows project conventions
- [ ] No circular dependencies
- [ ] Implementation matches contract

### Verification Commands
```bash
uv run pytest tests/test_module_name_contract.py -v
uv run ruff check src/module_name/
uv run pytest --cov=src/module_name --cov-report=term-missing
```

---

## Rollback

### Remove Module
```bash
rm -rf src/module_name/
rm -rf tests/test_module_name_*.py
# Remove imports from any files that referenced the new module
git checkout -- .
```

### Partial Rollback
```bash
git stash
git checkout main
git checkout -b fix/component-design-retry
git stash pop
```

---

## Common Mistakes

1. **Designing too much**: Start with the minimal public interface. Add more only when needed.
2. **Skipping contract tests**: Without tests, the interface is just documentation. Tests make it a contract.
3. **Leaky abstractions**: If consumers need to know implementation details, the boundary is wrong.
4. **Premature generalization**: Design for the current requirement, not hypothetical future needs.
5. **Forgetting error cases**: Public API must define what happens when things go wrong.

---

## Auto-Trigger Suggestions

- **When creating new directories or packages**: Run component-design first
- **When adding a new service layer**: Design interfaces before implementation
- **When multiple modules need to interact**: Design the boundary contracts first
- **After pre-mortem**: Use identified risks to inform boundary decisions

---

## Related Skills

- **pre-mortem**: Risks identified inform component boundaries and error handling
- **refactoring**: For restructuring existing modules that weren't designed with this skill
- **test-writer**: Contract tests follow test-writer patterns
- **error-handling**: Error cases identified during design feed into error handling implementation

---

## Links

- **Context**: `.agent/CONTEXT.md`
- **Principles**: `.agent/PRINCIPLES.md`
- **Architecture Reviewer Agent**: `.agent/VIBE_CRITIQUE_PROMPTS.md` (Agent 2)
- **Modularity Reviewer Agent**: `.agent/VIBE_CRITIQUE_PROMPTS.md` (Agent 9)
- **Decision Log**: `.agent/tasks/decision-log.md`
- **Skills Catalog**: `.agent/skills/CATALOG.md`

---

## Examples

### Example 1: Designing a User Service Module

**Responsibility:** "The user service module is responsible for user CRUD operations and authentication. It is NOT responsible for authorization or session management."

**Public interface:** `create_user()`, `get_user()`, `authenticate()`, `UserNotFoundError`, `AuthenticationError`

**Dependencies:** Models (downward, acceptable), Utils (downward, acceptable). Email service accessed through interface to avoid tight coupling.

**Contract tests:** 12 tests covering happy path for each function, error cases for duplicate email and wrong password, boundary for max email length.

**Result:** Module built in `src/services/user/` with clean exports, no circular deps, and contract tests that caught a password hashing bug before integration.

### Example 2: Designing a Notification System

**Responsibility:** "The notification module is responsible for dispatching notifications to users via configured channels. It is NOT responsible for deciding when or what to notify."

**Public interface:** `send_notification()`, `NotificationResult`, `Channel` (enum), `NotificationError`

**Key design decision:** Channel implementations (email, SMS, push) are pluggable through a `ChannelProvider` protocol, not hardcoded. This allows adding new channels without modifying the notification module.

---

**Design the contract first. Implement against the contract. Verify with tests.**
