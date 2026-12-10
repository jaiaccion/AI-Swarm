"""Tiny template + condition language used by agent configs, approval gates and condition nodes.

Templates:  "$input.interview_id" (whole value, keeps type) or "text {{outputs.context.name}}" (interpolated).
Conditions: "<path> <op> <literal>" with op in == != >= <= > < contains in; "" / "else" / "default" always match.
"""
import json
import re

_MISSING = object()


def lookup(path: str, ctx: dict, default=None):
    cur = ctx
    for part in path.strip().lstrip("$").split("."):
        if part == "":
            continue
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        elif isinstance(cur, list) and part.lstrip("-").isdigit() and -len(cur) <= int(part) < len(cur):
            cur = cur[int(part)]
        else:
            return default
    return cur


_INTERP = re.compile(r"\{\{\s*([^}]+?)\s*\}\}")
_PATH = re.compile(r"^\$[A-Za-z_][\w\.\-]*$")


def resolve(value, ctx: dict):
    if isinstance(value, dict):
        return {k: resolve(v, ctx) for k, v in value.items()}
    if isinstance(value, list):
        return [resolve(v, ctx) for v in value]
    if isinstance(value, str):
        if _PATH.match(value):
            return lookup(value, ctx)
        if "{{" in value:
            def sub(m):
                v = lookup(m.group(1), ctx, "")
                return v if isinstance(v, str) else json.dumps(v, default=str)
            return _INTERP.sub(sub, value)
    return value


_COND = re.compile(r"^\s*(?P<l>[\w\.\-\$]+)\s*(?P<op>==|!=|>=|<=|>|<|contains|in)\s*(?P<r>.+?)\s*$")


def _literal(raw: str, ctx: dict):
    raw = raw.strip()
    try:
        return json.loads(raw)
    except ValueError:
        pass
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "'\"":
        return raw[1:-1]
    if raw.lower() in ("true", "false"):
        return raw.lower() == "true"
    v = lookup(raw, ctx, _MISSING)
    return raw if v is _MISSING else v


def is_default(expr: str | None) -> bool:
    return (expr or "").strip().lower() in ("", "else", "default", "true", "otherwise")


def eval_condition(expr: str | None, ctx: dict) -> bool:
    if is_default(expr):
        return True
    m = _COND.match(expr)
    if not m:
        return False
    path = m["l"]
    left = lookup(path, ctx, _MISSING)
    if left is _MISSING:
        left = lookup(path, ctx.get("last") or {}, None)
    right, op = _literal(m["r"], ctx), m["op"]
    try:
        if op == "==":
            return left == right or str(left) == str(right)
        if op == "!=":
            return not (left == right or str(left) == str(right))
        if op == "contains":
            return right in left if isinstance(left, (list, str, dict)) else False
        if op == "in":
            return left in right if isinstance(right, (list, str, dict)) else False
        l, r = float(left), float(right)
        return {">": l > r, "<": l < r, ">=": l >= r, "<=": l <= r}[op]
    except (TypeError, ValueError):
        return False


def shrink(obj, limit: int = 3000):
    """Truncate long strings for storage/preview."""
    if isinstance(obj, str):
        return obj if len(obj) <= limit else obj[:limit] + f"... [{len(obj) - limit} more chars]"
    if isinstance(obj, dict):
        return {k: shrink(v, limit) for k, v in obj.items()}
    if isinstance(obj, list):
        return [shrink(v, limit) for v in obj[:100]]
    return obj
