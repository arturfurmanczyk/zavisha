# Review Findings

**Date:** 2026-12-06
**Branch:** feature/discount (compared with main)
**Rounds:** 0 (`--no-fix`; no fixes applied)
**Gate Outcome:** FAIL (2 Critical findings; the `quick` profile blocks only on Critical)
**Invocation:** manual (`--no-fix --profile quick`)

## Summary

| Severity | Found | Fixed | Remaining |
|----------|-------|-------|-----------|
| Critical | 2 | 0 | 2 |
| Important | 2 | 0 | 2 |
| Minor | 1 | - | 1 |
| Notable | 0 | - | 0 |
| **Total** | **5** | **0** | **5** |

**Reviewers completed:** 2/11. `architecture`, `production`, `test-quality`, `goal-alignment`, `coderabbit`, `copilot`, `codex`, `greptile` and `gator` were disabled by the `quick` profile. No project or user reviewers exist.

**Scope:** one changed file, `app/orders.py`. It adds `apply_discount`, `last_items`, `find_customer` and an `import sqlite3`. This is a local branch review: there is no GitHub remote or PR, so nothing was posted and no earlier review history applies.

## Findings

### FINDING-1
- **Severity:** Critical
- **Confidence:** 98
- **File:** app/orders.py:12
- **Category:** correctness
- **Source:** correctness
- **Round found:** 1
- **Resolution:** pending
- **Verdict:** confirmed

**What is wrong:**
`apply_discount` returns `total - total * percent / 10`. The docstring says `percent` is on a 0-100 scale, so the divisor should be 100. As written, every discount is ten times too large.

**Why this matters:**
`apply_discount(100, 10)` returns `0` instead of `90`. `apply_discount(100, 50)` returns `-400` instead of `50`. Any discount above 10% makes the total negative. Any checkout or invoice that uses this function would charge the wrong amount, or issue a refund. The error is silent: no exception is raised, so wrong totals spread to whatever stores or bills them.

**How it was resolved:**
Not fixed (`--no-fix`). Suggested fix: `return total - total * percent / 100`. Add a test that pins a known value, such as `apply_discount(100, 10) == 90`. Effort: a one-character change.

### FINDING-2
- **Severity:** Minor
- **Confidence:** 70
- **File:** app/orders.py:12
- **Category:** security
- **Source:** security
- **Round found:** 1
- **Resolution:** pending
- **Verdict:** confirmed

**What is wrong:**
`apply_discount` never checks that `percent` is in the documented 0-100 range.

**Why this matters:**
If `percent` ever comes from user or coupon input, `percent=150` produces a negative total (a refund), and `percent=-50` increases the charge. Its real impact depends on where callers get the value, which this change does not show.

**How it was resolved:**
Not fixed. Suggested fix: before computing, reject values outside the range, for example `if not 0 <= percent <= 100: raise ValueError("percent must be between 0 and 100")`.

### FINDING-3
- **Severity:** Important
- **Confidence:** 97
- **File:** app/orders.py:17
- **Category:** correctness
- **Source:** correctness
- **Round found:** 1
- **Resolution:** pending
- **Verdict:** confirmed

**What is wrong:**
`last_items` returns `items[len(items) - n - 1:]`. The `- 1` starts the slice one position too early. When that start index becomes negative, Python counts it from the end of the list instead of clamping it to zero.

**Why this matters:**
For ordinary inputs, the function returns the wrong items:
- `last_items([1, 2, 3, 4], 2)` returns `[2, 3, 4]`, expected `[3, 4]`.
- `last_items([1, 2, 3], 3)` returns `[3]`, expected `[1, 2, 3]`.
- `last_items([1, 2, 3], 0)` returns `[3]`, expected `[]`.

Callers get too many items in the common case and a single item in the edge cases, with no error.

**How it was resolved:**
Not fixed. Suggested fix: `return items[max(len(items) - n, 0):]`. This also handles `n = 0` and `n > len(items)` correctly. Do not use `items[-n:]`, because for `n = 0` it returns the whole list.

### FINDING-4
- **Severity:** Important
- **Confidence:** 85
- **File:** app/orders.py:22
- **Category:** correctness
- **Source:** correctness
- **Round found:** 1
- **Resolution:** pending
- **Verdict:** confirmed

**What is wrong:**
`find_customer` builds its SQL by pasting `name` into the query string. A legitimate name that contains an apostrophe produces invalid SQL.

**Why this matters:**
`find_customer(conn, "O'Brien")` raises `sqlite3.OperationalError` instead of returning that customer's rows. `find_customer(conn, None)` raises `TypeError`. Real customers with such names cannot be found. FINDING-5 has the same root cause.

**How it was resolved:**
Not fixed. The fix for FINDING-5, a parameterized query, also fixes this.

### FINDING-5
- **Severity:** Critical
- **Confidence:** 97
- **File:** app/orders.py:22
- **Category:** security
- **Source:** security
- **Round found:** 1
- **Resolution:** pending
- **Verdict:** confirmed

**What is wrong:**
`find_customer` runs `conn.execute("SELECT * FROM customers WHERE name = '" + name + "'")`. Whatever the caller passes as `name` becomes part of the SQL text. This is SQL injection.

**Why this matters:**
`name = "' OR '1'='1"` turns the query into `WHERE name = '' OR '1'='1'` and returns every customer. A `UNION SELECT` payload can read other tables. sqlite3 runs only one statement per `execute()`, so stacked queries such as `; DROP TABLE` fail, but data can still be read. If `name` ever reaches this function from a search box, API parameter or import file, the whole customer table and any other readable tables are exposed.

**How it was resolved:**
Not fixed. Suggested fix: `return conn.execute("SELECT * FROM customers WHERE name = ?", (name,)).fetchall()`. Naming the needed columns instead of `SELECT *` would further limit what a query returns. Effort: one line.

## Agent Quality Scores

| Agent | Findings | Precision | Signal/Noise |
|-------|----------|-----------|--------------|
| correctness | 3 | 1.0 | 2.0 |
| security | 2 | 1.0 | 2.0 |

**Meta-review summary:**
- Findings removed (false positive): 0
- Findings calibrated: 0
- Contradictions detected: 0

## Test Suite Results

No test command was detected (no Makefile `test` target, `go.mod`, `package.json` or `pyproject.toml`/`setup.py`), and no fix rounds ran, so no tests were executed.

## Remaining Findings

The gate failed. These findings remain unresolved:
- **Critical:** FINDING-1 (`apply_discount` divides by 10), FINDING-5 (SQL injection in `find_customer`)
- **Important:** FINDING-3 (`last_items` off-by-one), FINDING-4 (`find_customer` crashes on names with apostrophes)

