"""Extract evaluated application macro initializers from exact compiler inputs.

The inspector never receives this preprocessed source, build map, or reference
symbol table. Linker addresses are used only to compare the identified objects
across the three representations of exactly the same machine code.
"""

import argparse
import ast
import json
import operator
from pathlib import Path
import re
import shlex
import subprocess
from concurrent.futures import ThreadPoolExecutor

START = re.compile(r"struct (_static_thread_data|k_sem) (\w+) __attribute__\(\(section")
OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.USub: operator.neg,
    ast.Mult: operator.mul,
    ast.LShift: operator.lshift,
    ast.RShift: operator.rshift,
    ast.BitOr: operator.or_,
    ast.BitAnd: operator.and_,
    ast.Invert: operator.invert,
}


def integer(expr):
    if expr is None:
        return None
    expr = re.sub(r"(?<=[0-9a-fA-F])[uUlL]+\b", "", expr)
    expr = re.sub(r"\((?:u?int(?:8|16|32)_t|unsigned|int)\)", "", expr).strip()

    def ev(node):
        if isinstance(node, ast.Constant) and type(node.value) is int:
            return node.value
        if isinstance(node, ast.UnaryOp) and type(node.op) in OPS:
            return OPS[type(node.op)](ev(node.operand))
        if isinstance(node, ast.BinOp) and type(node.op) in OPS:
            return OPS[type(node.op)](ev(node.left), ev(node.right))
        raise ValueError

    try:
        return ev(ast.parse(expr, mode="eval").body)
    except (ValueError, SyntaxError):
        return None


def fields(src):
    result = {}
    for name, value in re.findall(
        r"\.(init_prio|init_entry|count|limit)\s*=\s*([^,}]+)", src
    ):
        result[name] = value.strip()
    return result


def scan_image(row, work):
    image = work / row["elf"]
    build = image.parents[1]
    commands = json.loads((build / "compile_commands.json").read_text())
    app = (work / "zephyr/samples" / row["app"]).resolve()
    sym = {}
    for line in subprocess.check_output(
        ["arm-none-eabi-nm", image], text=True
    ).splitlines():
        fs = line.split()
        if len(fs) == 3:
            sym[fs[2]] = int(fs[0], 16)
    facts = {}
    dropped = []
    for cc in commands:
        source = Path(cc["file"])
        if not source.is_relative_to(app):
            continue
        cmd = shlex.split(cc["command"])
        i = cmd.index("-o")
        del cmd[i : i + 2]
        cmd[cmd.index("-c")] = "-E"
        pp = subprocess.check_output(cmd, cwd=cc["directory"], text=True)
        # Track the expansion origin and skip declarations from included headers.
        lines = []
        owner = False
        for line in pp.splitlines():
            loc = re.match(r'^# \d+ "([^"]+)"', line)
            if loc:
                owner = Path(loc[1]).is_relative_to(app)
            elif (
                owner
                or lines
                and line.startswith(
                    ("((void *)0)", "4294967295", "0xffffffff", "(0xffffffff")
                )
            ):
                lines.append(line)
        s = " ".join(lines)
        for match in START.finditer(s):
            typ, name = match.groups()
            statement = s[match.start() : s.find(";", match.end())]
            if name not in sym:
                dropped.append(name)
                continue
            f = fields(statement)
            if typ == "_static_thread_data":
                entry = re.search(r"([A-Za-z_]\w*)\s*\)?$", f.get("init_entry", ""))
                if not entry:
                    raise ValueError(f"missing preprocessed entry {name}")
                rec = dict(
                    kind="task",
                    site=sym[name],
                    priority=integer(f.get("init_prio")),
                    entry=sym.get(entry[1]),
                    entry_name=entry[1],
                )
            else:
                rec = dict(
                    kind="semaphore",
                    site=sym[name],
                    initial_count=integer(f.get("count")),
                    limit=integer(f.get("limit")),
                )
            rec.update(symbol=name, source=str(source.relative_to(work / "zephyr")))
            facts[name] = rec
    return dict(
        elf=row["elf"],
        app=row["app"],
        board=row["board"],
        declarations=list(facts.values()),
        declared_but_unlinked=sorted(set(dropped)),
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("work", type=Path)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    rows = [
        r
        for r in json.loads((args.work / "zephyr-builds.json").read_text())
        if "elf" in r
    ]
    with ThreadPoolExecutor(max_workers=5) as pool:
        data = list(pool.map(lambda r: scan_image(r, args.work), rows))
    args.output.write_text(json.dumps(data, indent=2) + "\n")


if __name__ == "__main__":
    main()
