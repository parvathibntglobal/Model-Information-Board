"""Comment out internal_api.py router imports/includes that are not ported yet.

Usage: gate_routers.py <internal_api.py> <comma-separated router variable names to keep>
Only lines in the router-import block (from '# Import all route modules' to the
'from src.api.utils import' line) and 'app.include_router(...)' lines change.
A changed line gets the prefix '# NOT PORTED YET: '. Re-running is idempotent,
and a router added to the keep list is switched back on.
"""

import re
import sys

path, keep = sys.argv[1], set(sys.argv[2].split(","))
PREFIX = "# NOT PORTED YET: "
with open(path, encoding="utf-8", newline="") as src:
    lines = src.read().split("\n")

out, in_block, changed = [], False, 0
pending_multi = None  # names of a multi-line import being collected
for line in lines:
    raw = line[len(PREFIX) :] if line.startswith(PREFIX) else line
    if raw.startswith("# Import all route modules"):
        in_block = True
        out.append(raw)
        continue
    if in_block and raw.startswith("from src.api.utils import"):
        in_block = False
    if in_block and (raw.startswith("from ") or pending_multi is not None):
        names = re.findall(r"\bas (\w+)", raw)
        if raw.rstrip().endswith("("):
            pending_multi = []
            out.append(("MULTI", raw))
            continue
        if pending_multi is not None:
            pending_multi.extend(names)
            out.append(("MULTI", raw))
            if raw.strip() == ")":
                on = any(n in keep for n in pending_multi)
                for i in range(len(out) - 1, -1, -1):
                    if isinstance(out[i], tuple):
                        out[i] = out[i][1] if on else PREFIX + out[i][1]
                        changed += 0 if on else 1
                    else:
                        break
                pending_multi = None
            continue
        on = any(n in keep for n in names)
        out.append(raw if on else PREFIX + raw)
        changed += 0 if on else 1
        continue
    m = re.match(r"app\.include_router\((\w+)\)", raw)
    if m:
        on = m.group(1) in keep
        out.append(raw if on else PREFIX + raw)
        changed += 0 if on else 1
        continue
    out.append(line)

with open(path, "w", encoding="utf-8", newline="") as dst:
    dst.write("\n".join(out))
print(f"lines commented out: {changed}; kept routers: {sorted(keep)}")
