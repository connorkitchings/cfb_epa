---
name: refactoring
description: "Safely restructure existing code through small, testable transformations without changing behavior."
pack: planning
metadata:
  trigger-keywords: "refactor, restructure, clean up, improve code, simplify code"
  trigger-patterns: "^refactor, ^restructure, ^clean up code"
---

# Refactoring Skill

Safely restructure existing code through small, verified transformations. Each step leaves the code in a working state with all tests passing.

---

## When to Use

- Code smells detected (long methods, duplicated logic, deep nesting)
- Coupling violations found by Modularity Reviewer
- Before adding features to high-complexity code
- After Over-Engineering Detector flags issues
- When the code is harder to understand than the problem it solves

**Do NOT use when:**
- The code works and is easy to understand
- You're adding new functionality (use component-design instead)
- Tests don't exist yet (add tests first, then refactor)
- The change is trivial (just fix it)

---

## Inputs

### Required
- Target code: Module, class, or function to refactor
- Reason: What smell or issue triggered the refactor
- Test status: Whether adequate tests exist

### Optional
- Specific technique: Which refactoring pattern to apply
- Scope limit: Maximum number of files to touch
- Time limit: Maximum time to spend

---

## Steps

### Step 1: Verify Test Coverage

**What to do:**
Before any refactoring, confirm the target code has adequate test coverage. Refactoring without tests is guessing.

**Commands:**
```bash
uv run pytest --cov=src/module_name --cov-report=term-missing
```

**If coverage < 80% on target code:**
1. Stop refactoring
2. Use test-writer skill to add tests for existing behavior
3. Return to refactoring after tests are green

**Validation:**
- [ ] Coverage >= 80% on target code
- [ ] All existing tests pass

### Step 2: Identify Smells

**What to do:**
Catalog the specific code smells present. Be precise about what's wrong and where.

**Common smell catalog:**

| Smell | Signal | Severity |
|-------|--------|----------|
| Long method | >20 lines | Medium |
| God class | >10 public methods or >200 lines | High |
| Feature envy | Method uses another class more than its own | Medium |
| Duplicated code | Same logic in 2+ places | High |
| Deep nesting | >3 levels of if/for/while | Medium |
| Magic numbers | Unnamed constants | Low |
| Long parameter list | >4 parameters | Medium |
| Shotgun surgery | Change requires touching many files | High |
| Dead code | Unreachable or unused code | Low |
| Inconsistent naming | Same concept named differently | Low |

**Output:**
```markdown
### Smells Found
1. [Smell]: `file.py:line` — [Description]
2. [Smell]: `file.py:line` — [Description]
```

**Validation:**
- [ ] Each smell has a file and line reference
- [ ] Severity assessed

### Step 3: Select Transformation

**What to do:**
Choose the smallest safe refactoring technique that addresses the highest-severity smell.

**Techniques catalog:**

#### Extract Method
```python
# Before
def process_order(order):
    total = sum(item.price * item.quantity for item in order.items)
    tax = total * 0.08
    shipping = 5.0 if total < 50 else 0.0
    return total + tax + shipping

# After
def process_order(order):
    subtotal = _calculate_subtotal(order.items)
    tax = _calculate_tax(subtotal)
    shipping = _calculate_shipping(subtotal)
    return subtotal + tax + shipping
```

#### Extract Class
```python
# Before: God class with mixed responsibilities
class UserManager:
    def create_user(self, data): ...
    def send_welcome_email(self, user): ...
    def generate_report(self, user): ...

# After: Split responsibilities
class UserService:
    def create_user(self, data): ...

class EmailService:
    def send_welcome(self, user): ...

class UserReporter:
    def generate(self, user): ...
```

#### Introduce Parameter Object
```python
# Before
def create_user(name, email, role, department, manager):
    ...

# After
@dataclass
class UserCreationRequest:
    name: str
    email: str
    role: str
    department: str
    manager: str

def create_user(request: UserCreationRequest):
    ...
```

#### Replace Conditional with Polymorphism
```python
# Before
def calculate_discount(customer_type, amount):
    if customer_type == "premium":
        return amount * 0.2
    elif customer_type == "standard":
        return amount * 0.1
    else:
        return 0

# After
class DiscountStrategy(Protocol):
    def calculate(self, amount: float) -> float: ...

class PremiumDiscount:
    def calculate(self, amount: float) -> float:
        return amount * 0.2

class StandardDiscount:
    def calculate(self, amount: float) -> float:
        return amount * 0.1
```

#### Move Method
```python
# Before: Method in wrong class
class Order:
    def get_customer_email(self):
        return self.customer.email

# After: Method lives where the data lives
class Customer:
    def get_email(self):
        return self.email
```

**Validation:**
- [ ] One technique selected
- [ ] Technique addresses the highest-severity smell
- [ ] Transformation is small (single commit)

### Step 4: Apply and Verify

**What to do:**
Apply the single transformation, then run all tests immediately.

**Process:**
1. Make the code change
2. Run target module tests: `uv run pytest tests/test_target.py -v`
3. Run full suite: `uv run pytest -q`
4. Run lint: `uv run ruff check . && uv run ruff format .`

**If tests fail:**
- Do NOT continue refactoring
- Revert the last change
- Understand why the test failed
- Adjust the approach or add missing tests
- Try again

**Validation:**
- [ ] All tests pass after transformation
- [ ] Lint is clean
- [ ] No behavioral changes (only structural)

### Step 5: Commit

**What to do:**
Commit the single transformation with a descriptive message.

**Commands:**
```bash
git add -A
git commit -m "refactor: extract _calculate_subtotal from process_order

Smell: Long method in order_service.py
Technique: Extract method
Tests: All passing, no behavioral change"
```

**Validation:**
- [ ] Commit contains only the single transformation
- [ ] Message explains what and why

### Step 6: Repeat or Stop

**What to do:**
Evaluate whether more transformations are needed.

**Continue if:**
- More high-severity smells remain
- Time/scope budget allows
- Each transformation is independent

**Stop if:**
- Remaining smells are low severity
- The code is clear and tests pass
- You've hit the scope or time limit
- The next transformation requires design decisions (switch to component-design)

**Validation:**
- [ ] Decision to continue or stop is explicit
- [ ] All transformations are committed individually

---

## Validation

### Success Criteria
- [ ] All original tests pass unchanged
- [ ] No new public API surface added
- [ ] Each transformation is a separate commit
- [ ] Complexity metrics improved (fewer lines, lower nesting, less duplication)
- [ ] Code behavior is identical to before refactoring

### Verification Commands
```bash
uv run pytest -q
uv run ruff check .
uv run pytest --cov=src/module_name --cov-report=term-missing
```

---

## Rollback

### Undo Last Transformation
```bash
git revert HEAD
```

### Undo All Refactoring
```bash
git log --oneline  # Find the commit before refactoring started
git revert <first-refactor-commit>..HEAD
```

### Nuclear Option
```bash
git stash
git checkout main
git checkout -b fix/abandon-refactoring
```

---

## Common Mistakes

1. **Refactoring without tests**: This is the cardinal sin. Always verify coverage first.
2. **Batch transformations**: Never combine multiple refactorings in one commit. If something breaks, you won't know which change caused it.
3. **Changing behavior during refactor**: Refactoring changes structure, not behavior. If you find yourself fixing a bug "while you're here," stop and commit the refactor first.
4. **Scope creep**: Start with one smell. If you find more during refactoring, note them for later — don't chase them now.
5. **Over-refactoring**: Not every piece of code needs to be perfect. Stop when it's good enough.

---

## Auto-Trigger Suggestions

- **When Modularity Reviewer or Over-Engineering Detector flag issues**: Run refactoring
- **Before adding features to high-complexity code**: Refactor first, then add features
- **When code has >3 levels of nesting**: Extract methods to flatten
- **When duplicated logic appears in 3+ places**: Extract shared implementation
- **After pre-mortem identifies complexity risks**: Refactor to reduce risk surface

---

## Related Skills

- **component-design**: For when refactoring reveals the need for a new module
- **test-writer**: Required before refactoring — add tests if coverage is insufficient
- **code-review**: Run code-review after refactoring to verify quality
- **pre-mortem**: Refactoring risks can be identified through pre-mortem analysis

---

## Links

- **Context**: `.agent/CONTEXT.md`
- **Principles**: `.agent/PRINCIPLES.md`
- **Modularity Reviewer Agent**: `.agent/VIBE_CRITIQUE_PROMPTS.md` (Agent 9)
- **Over-Engineering Detector Agent**: `.agent/VIBE_CRITIQUE_PROMPTS.md` (Agent 4)
- **Decision Log**: `.agent/tasks/decision-log.md`
- **Skills Catalog**: `.agent/skills/CATALOG.md`

---

## Examples

### Example 1: Extracting a Method from a Long Function

**Scenario:** A 60-line function handles validation, processing, and notification.

**Steps:**
1. Verify tests exist (80%+ coverage) — they do
2. Identify smell: Long method (60 lines, 3 responsibilities)
3. Select: Extract method for validation logic
4. Apply: Move `_validate_input()` out, keeping same behavior
5. Test: `uv run pytest` — all pass
6. Commit: "refactor: extract _validate_input from process_data"
7. Repeat: Extract `_send_notification()`, then `_format_output()`

**Result:** 60-line function becomes 4 focused functions, each under 15 lines. Tests unchanged, all passing.

### Example 2: Replacing Conditionals with Strategy Pattern

**Scenario:** A discount calculator has a growing chain of if/elif statements.

**Steps:**
1. Verify tests exist — coverage at 90%
2. Identify smell: Repeated conditionals for customer types (4 types, growing)
3. Select: Replace conditional with polymorphism
4. Apply: Create `DiscountStrategy` protocol, implement per type
5. Test: All pass
6. Commit: "refactor: replace discount conditionals with strategy pattern"

**Result:** Adding new customer types no longer requires modifying the calculator. Open/closed principle satisfied.

---

**Small steps. Verified at each step. Behavior unchanged.**
