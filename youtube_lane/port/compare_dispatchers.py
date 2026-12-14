"""List the job names each of the team's two _run_job dispatchers accepts.

internal_api._run_job is what the scheduler calls; api.utils._run_job is what
POST /jobs/run and /jobs/run-now call (metrics.py imports it from api.utils).
Reads the source with ast, so it counts `j == "name"` and `job == "name"` tests.
"""

import ast
import pathlib

here = pathlib.Path(__file__).resolve().parent.parent


def names(path):
    tree = ast.parse((here / path).read_text(encoding="utf-8"))
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_run_job")
    out = set()
    for node in ast.walk(fn):
        if (
            isinstance(node, ast.Compare)
            and isinstance(node.left, ast.Name)
            and node.left.id in ("j", "job")
        ):
            for comp in node.comparators:
                if isinstance(comp, ast.Constant) and isinstance(comp.value, str):
                    out.add(comp.value)
                if isinstance(comp, (ast.Set, ast.Tuple, ast.List)):
                    out |= {e.value for e in comp.elts if isinstance(e, ast.Constant)}
    return out


sched = names("src/internal_api.py")
manual = names("src/api/utils.py")
print(f"scheduler dispatcher knows {len(sched)} jobs; run-now dispatcher knows {len(manual)}")
print("scheduler only:", sorted(sched - manual))
print("run-now only:  ", sorted(manual - sched))
