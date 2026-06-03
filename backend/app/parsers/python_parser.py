"""
Python AST parser — extracts structure from Python source files.
No LLM needed. Pure AST analysis.
"""
import ast
import textwrap
from typing import Optional


def _get_source_segment(source: str, node: ast.AST) -> str:
    """Extract the source code of a node."""
    lines = source.splitlines()
    start = node.lineno - 1
    end = getattr(node, "end_lineno", node.lineno)
    segment = "\n".join(lines[start:end])
    return textwrap.dedent(segment)


def _parse_function(node: ast.FunctionDef | ast.AsyncFunctionDef, source: str) -> dict:
    """Extract info from a function/method node."""
    args = []
    for arg in node.args.args:
        annotation = ""
        if arg.annotation:
            try:
                annotation = f": {ast.unparse(arg.annotation)}"
            except Exception:
                pass
        args.append(f"{arg.arg}{annotation}")

    return_annotation = ""
    if node.returns:
        try:
            return_annotation = ast.unparse(node.returns)
        except Exception:
            pass

    return {
        "name":        node.name,
        "args":        args,
        "returns":     return_annotation,
        "docstring":   ast.get_docstring(node),
        "lineno":      node.lineno,
        "is_async":    isinstance(node, ast.AsyncFunctionDef),
        "source":      _get_source_segment(source, node),
        "decorators":  [ast.unparse(d) for d in node.decorator_list],
    }


def _parse_class(node: ast.ClassDef, source: str) -> dict:
    """Extract info from a class node."""
    methods = []
    for item in ast.walk(node):
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if item is not node:
                methods.append(_parse_function(item, source))

    bases = []
    for base in node.bases:
        try:
            bases.append(ast.unparse(base))
        except Exception:
            pass

    return {
        "name":      node.name,
        "bases":     bases,
        "docstring": ast.get_docstring(node),
        "lineno":    node.lineno,
        "methods":   methods,
        "source":    _get_source_segment(source, node),
    }


def parse_python(content: str) -> dict:
    """
    Parse a Python source file and return its structure.

    Returns:
        dict with keys: functions, classes, imports, module_docstring, error
    """
    try:
        tree = ast.parse(content)
    except SyntaxError as e:
        return {
            "functions":       [],
            "classes":         [],
            "imports":         [],
            "module_docstring": None,
            "error":           str(e),
        }

    functions = []
    classes   = []
    imports   = []

    # Top-level nodes only (not inside classes)
    for node in ast.iter_child_nodes(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            functions.append(_parse_function(node, content))

        elif isinstance(node, ast.ClassDef):
            classes.append(_parse_class(node, content))

        elif isinstance(node, ast.Import):
            for alias in node.names:
                imports.append(alias.name)

        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            for alias in node.names:
                imports.append(f"{module}.{alias.name}")

    return {
        "functions":        functions,
        "classes":          classes,
        "imports":          imports,
        "module_docstring": ast.get_docstring(tree),
        "error":            None,
    }