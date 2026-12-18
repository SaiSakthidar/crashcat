"""Mutations that mimic what new releases do to stack traces."""
import random
import re

APP = "com.driftwood.journal"
_TOP_APP = re.compile(r"(\tat " + re.escape(APP) + r"\.(?:[\w$]+\.)*?)([A-Z][\w]*)((?:\$[\w$]+)?)\.([\w$<>]+)\(")


def blocks(text):
    return [b for b in re.split(r"(?m)^(?==== report)", text) if b.startswith("=== report")]


def label(block):
    m = re.search(r"(?m)^issue_id: (\S+)", block)
    return m.group(1) if m else None


def rid(block):
    return re.match(r"=== report (\S+) ===", block).group(1)


def new_id(block, prefix):
    return re.sub(r"^=== report (\S+) ===", lambda m: f"=== report {prefix}{m.group(1)} ===", block, count=1)


def shift_lines(block, delta=37):
    return re.sub(r":(\d+)\)", lambda m: f":{int(m.group(1)) + delta})", block)


def rename_top_frame(block):
    """Rename the class and method of the first app frame (callers untouched)."""
    return _TOP_APP.sub(lambda m: f"{m.group(1)}{m.group(2)}Renamed{m.group(3)}.{m.group(4)}V2(", block, count=1)


def wrap_runtime(block):
    head, _, trace = block.partition("\n\n")
    first = trace.split("\n", 1)[0]
    wrapper = f"java.lang.RuntimeException: {first}\n\tat {APP}.core.Dispatcher.run(Dispatcher.kt:12)\nCaused by: "
    return f"{head}\n\n{wrapper}{trace}"


def new_values(block, seed=0):
    rng = random.Random(seed)
    head, _, trace = block.partition("\n\n")
    lines = trace.split("\n")
    msg = lines[0]
    msg = re.sub(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
                 lambda m: "%08x-1111-2222-3333-%012x" % (rng.getrandbits(32), rng.getrandbits(48)), msg)
    msg = re.sub(r"(?<![\w.])\d+(?![\w.])", lambda m: str(rng.randint(0, 99999)), msg)
    msg = re.sub(r"'[^']*'", lambda m: f"'{rng.randint(0, 9999)}/x'", msg)
    return head + "\n\n" + "\n".join([msg] + lines[1:])
