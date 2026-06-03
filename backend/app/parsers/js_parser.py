"""
JavaScript/TypeScript parser — uses regex-based extraction.
Handles function declarations, arrow functions, classes.
"""
import re
from typing import Optional


def _extract_jsdoc(lines: list[str], func_line: int) -> Optional[str]:
    """Look backwards from func_line for a JSDoc comment."""
    i = func_line - 2  # lines are 0-indexed, func_line is 1-indexed
    if i < 0:
        return None

    # Skip blank lines
    while i >= 0 and not lines[i].strip():
        i -= 1

    if i < 0 or not lines[i].strip().endswith("*/"):
        return None

    # Collect the comment block
    end = i
    while i >= 0 and "/**" not in lines[i]:
        i -= 1

    if i < 0:
        return None

    return "\n".join(lines[i : end + 1]).strip()


def parse_javascript(content: str) -> dict:
    """
    Parse a JS/TS file and extract function/class structure.
    Uses regex — handles most common patterns.
    """
    lines = content.splitlines()
    functions = []
    classes   = []
    imports   = []

    # Imports: import ... from '...'
    import_pattern = re.compile(
        r"^import\s+(?:.*?)\s+from\s+['\"](.+?)['\"]", re.MULTILINE
    )
    for m in import_pattern.finditer(content):
        imports.append(m.group(1))

    # Function declarations: function name(args)
    func_pattern = re.compile(
        r"(?:export\s+)?(?:async\s+)?function\s+(\w+)\s*\(([^)]*)\)",
        re.MULTILINE,
    )
    for m in func_pattern.finditer(content):
        lineno = content[: m.start()].count("\n") + 1
        functions.append({
            "name":      m.group(1),
            "args":      [a.strip() for a in m.group(2).split(",") if a.strip()],
            "docstring": _extract_jsdoc(lines, lineno),
            "lineno":    lineno,
            "is_async":  "async" in content[max(0, m.start()-10): m.start()],
            "source":    m.group(0),
        })

    # Arrow functions: const name = (args) =>
    arrow_pattern = re.compile(
        r"(?:export\s+)?const\s+(\w+)\s*=\s*(?:async\s*)?\(([^)]*)\)\s*=>",
        re.MULTILINE,
    )
    for m in arrow_pattern.finditer(content):
        lineno = content[: m.start()].count("\n") + 1
        functions.append({
            "name":      m.group(1),
            "args":      [a.strip() for a in m.group(2).split(",") if a.strip()],
            "docstring": _extract_jsdoc(lines, lineno),
            "lineno":    lineno,
            "is_async":  "async" in content[max(0, m.start()-10): m.start()],
            "source":    m.group(0),
        })

    # Classes: class Name
    class_pattern = re.compile(
        r"(?:export\s+)?class\s+(\w+)(?:\s+extends\s+(\w+))?",
        re.MULTILINE,
    )
    for m in class_pattern.finditer(content):
        lineno = content[: m.start()].count("\n") + 1
        classes.append({
            "name":      m.group(1),
            "bases":     [m.group(2)] if m.group(2) else [],
            "docstring": _extract_jsdoc(lines, lineno),
            "lineno":    lineno,
            "methods":   [],  # simplified — not drilling into class body
        })

    return {
        "functions":        functions,
        "classes":          classes,
        "imports":          imports,
        "module_docstring": None,
        "error":            None,
    }