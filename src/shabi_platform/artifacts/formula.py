"""Tiny, safe spreadsheet formula evaluator for the supported subset.

Grammar: numbers, cell refs (A1), ranges (A1:B9), + - * / unary minus, parentheses and the functions
SUM, AVERAGE, MIN, MAX, COUNT, ROUND. Anything else raises ``Unsupported`` -- formulas outside this subset are never executed
and never written by the engine (this is also what neutralizes formula injection such as ``=cmd|' /C calc'!A0``).
"""
from __future__ import annotations

import re
from typing import Any, Callable

FUNCS = {"SUM", "AVERAGE", "MIN", "MAX", "COUNT", "ROUND"}
_TOK = re.compile(r"\s*(?:(\d+(?:\.\d+)?)|([A-Z]{1,3}[1-9][0-9]{0,6}(?::[A-Z]{1,3}[1-9][0-9]{0,6})?)|([A-Z]+)\(|([+\-*/(),]))")
MAX_LEN = 300


MAX_ROUND_DIGITS = 15
DEFAULT_CELL_BUDGET = 2_000_000
MAX_PAREN_DEPTH = 40


class Unsupported(ValueError):
    pass


class BudgetExceeded(Unsupported):
    """Evaluation visited too many cells (fail closed with a structured error rather than burning CPU)."""


class Budget:
    """Total cells an evaluation (or a whole workbook of evaluations sharing this object) may visit."""

    def __init__(self, cells: int = DEFAULT_CELL_BUDGET):
        self.cells, self.visited = cells, 0

    def spend(self, n: int) -> None:
        self.visited += n
        if self.visited > self.cells:
            raise BudgetExceeded(f"evaluation budget exceeded ({self.cells} cells)")


def col_to_idx(col: str) -> int:
    n = 0
    for ch in col:
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def idx_to_col(i: int) -> str:
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def split_ref(ref: str) -> tuple[int, int]:
    m = re.match(r"^([A-Z]{1,3})([0-9]+)$", ref)
    if not m:
        raise Unsupported(f"bad ref {ref}")
    return col_to_idx(m.group(1)), int(m.group(2)) - 1


def tokenize(f: str) -> list[tuple[str, str]]:
    if not isinstance(f, str) or not f.startswith("=") or len(f) > MAX_LEN:
        raise Unsupported("not a formula or too long")
    s, pos, out = f[1:], 0, []
    while pos < len(s):
        if s[pos:].strip() == "":
            break
        m = _TOK.match(s, pos)
        if not m or m.end() == pos:
            raise Unsupported(f"unsupported token near {s[pos:pos + 10]!r}")
        num, ref, fn, op = m.groups()
        if num is not None:
            out.append(("num", num))
        elif ref is not None:
            out.append(("ref", ref))
        elif fn is not None:
            if fn not in FUNCS:
                raise Unsupported(f"unsupported function {fn}")
            out.append(("fn", fn))
        else:
            out.append(("op", op))
        pos = m.end()
    if not out:
        raise Unsupported("empty formula")
    return out


def is_supported(f: str) -> bool:
    try:
        tokenize(f)
        parse(tokenize(f))
        return True
    except Unsupported:
        return False


def parse(tokens):
    """Return a nested-tuple AST; raises Unsupported on syntax errors."""
    i = 0

    def peek():
        return tokens[i] if i < len(tokens) else (None, None)

    def eat(kind=None, val=None):
        nonlocal i
        t = peek()
        if kind and t[0] != kind or val and t[1] != val:
            raise Unsupported(f"unexpected {t}")
        i += 1
        return t

    def expr():
        node = term()
        while peek() in (("op", "+"), ("op", "-")):
            op = eat()[1]
            node = ("bin", op, node, term())
        return node

    def term():
        node = unary()
        while peek() in (("op", "*"), ("op", "/")):
            op = eat()[1]
            node = ("bin", op, node, unary())
        return node

    def unary():
        negs = 0
        while peek() == ("op", "-"):
            eat()
            negs += 1
            if negs > MAX_PAREN_DEPTH:
                raise Unsupported("too many unary operators")
        node = atom()
        for _ in range(negs):
            node = ("neg", node)
        return node

    depth = 0

    def atom():
        nonlocal depth
        t = peek()
        if t[0] == "num":
            eat()
            return ("num", float(t[1]))
        if t[0] == "ref":
            eat()
            return ("ref", t[1])
        if t[0] == "fn" or t == ("op", "("):
            depth += 1
            if depth > MAX_PAREN_DEPTH:
                raise Unsupported("expression nested too deeply")
            try:
                if t[0] == "fn":
                    eat()
                    args = [expr()]
                    while peek() == ("op", ","):
                        eat()
                        args.append(expr())
                    eat("op", ")")
                    return ("fn", t[1], args)
                eat()
                n = expr()
                eat("op", ")")
                return n
            finally:
                depth -= 1
        raise Unsupported(f"unexpected {t}")

    node = expr()
    if i != len(tokens):
        raise Unsupported("trailing tokens")
    return node


def evaluate(f: str, lookup: Callable[[int, int], Any], budget: "Budget | None" = None) -> float:
    """Evaluate ``f`` where ``lookup(col, row)`` returns a cell value (number, None or other).

    Fails closed: arithmetic faults (decimal.InvalidOperation, overflow), RecursionError and budget exhaustion all become
    ``Unsupported`` (a ValueError); only a genuine division by zero still raises ``ZeroDivisionError`` (#DIV/0!)."""
    try:
        return _evaluate(f, lookup, budget if budget is not None else Budget())
    except ZeroDivisionError:
        raise
    except RecursionError:
        raise Unsupported("formula/reference chain nested too deeply") from None
    except ArithmeticError as exc:  # decimal.InvalidOperation, OverflowError, FloatingPointError
        raise Unsupported(f"arithmetic error ({type(exc).__name__})") from None


def _evaluate(f: str, lookup: Callable[[int, int], Any], budget: Budget) -> float:
    ast = parse(tokenize(f))

    def cells(ref: str) -> list[Any]:
        if ":" in ref:
            a, b = ref.split(":")
            (c1, r1), (c2, r2) = split_ref(a), split_ref(b)
            if c1 > c2 or r1 > r2 or (c2 - c1 + 1) * (r2 - r1 + 1) > 1_000_000:
                raise Unsupported("bad range")
            budget.spend((c2 - c1 + 1) * (r2 - r1 + 1))
            return [lookup(c, r) for r in range(r1, r2 + 1) for c in range(c1, c2 + 1)]
        c, r = split_ref(ref)
        budget.spend(1)
        return [lookup(c, r)]

    def num(v):
        if v is None:
            return 0.0
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            raise Unsupported("non-numeric operand")
        return float(v)

    def ev(n):
        k = n[0]
        if k == "num":
            return n[1]
        if k == "ref":
            return num(cells(n[1])[0])
        if k == "neg":
            return -ev(n[1])
        if k == "bin":
            a, b = ev(n[2]), ev(n[3])
            if n[1] == "+":
                return a + b
            if n[1] == "-":
                return a - b
            if n[1] == "*":
                return a * b
            if b == 0:
                raise ZeroDivisionError("#DIV/0!")
            return a / b
        name, args = n[1], n[2]
        if name == "ROUND":
            if len(args) != 2:
                raise Unsupported("ROUND needs 2 args")
            nd = ev(args[1])
            if nd != nd or abs(nd) > MAX_ROUND_DIGITS:
                raise Unsupported(f"ROUND digits must be within +/-{MAX_ROUND_DIGITS}")
            return round_half_up(ev(args[0]), int(nd))
        vals: list[float] = []
        for a in args:
            if a[0] == "ref":
                vals += [float(v) for v in cells(a[1]) if isinstance(v, (int, float)) and not isinstance(v, bool)]
            else:
                vals.append(ev(a))
        if name == "COUNT":
            return float(len(vals))
        if name == "SUM":
            return float(sum(vals))
        if not vals:
            if name == "AVERAGE":
                raise ZeroDivisionError("#DIV/0!")
            return 0.0
        return {"AVERAGE": lambda: sum(vals) / len(vals), "MIN": lambda: min(vals), "MAX": lambda: max(vals)}[name]()

    return ev(ast)


def round_half_up(x: float, nd: int) -> float:
    from decimal import ROUND_HALF_UP, Decimal
    if not isinstance(nd, int) or abs(nd) > MAX_ROUND_DIGITS or x != x or x in (float("inf"), float("-inf")):
        raise Unsupported(f"cannot round {x!r} to {nd!r} digits")
    q = Decimal(1).scaleb(-nd)
    return float(Decimal(repr(x)).quantize(q, rounding=ROUND_HALF_UP))
