# ruff: noqa: E501, E402 - a measurement script: SQL kept whole so it reads as the query that ran.
"""Read-only: which raw_blob rows no column or json/text value anywhere names, by namespace and month.

Refs are gathered client-side (the session is read-only, so no temp table)."""
import os
from collections import defaultdict

import psycopg

PAT = r"((?:raw|flattened)/sha256/[0-9a-f]{2}/[0-9a-f]{2}/[0-9a-f]{64})"

with psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=20, autocommit=True) as conn:
    conn.execute("SET statement_timeout = '600s'")
    conn.execute("SET default_transaction_read_only = on")
    cols = conn.execute(
        "SELECT table_name, column_name FROM information_schema.columns WHERE table_schema='public' "
        "AND table_name <> 'raw_blob' AND data_type IN ('text','jsonb','json','ARRAY')").fetchall()
    refs: set[str] = set()
    per = []
    for t, c in cols:
        try:
            got = conn.execute(
                f"""SELECT m[1] FROM "{t}", regexp_matches("{c}"::text, %s, 'g') AS m
                    WHERE "{c}"::text LIKE '%%sha256/%%'""", (PAT,)).fetchall()
        except Exception as e:  # noqa: BLE001
            print(f"  {t}.{c}: refused {type(e).__name__}")
            continue
        if got:
            per.append((len(got), f"{t}.{c}"))
            refs.update(r[0] for r in got)
    for n, tc in sorted(per, reverse=True):
        print(f"  refs in {tc}: {n}")
    print(f"distinct refs named anywhere: {len(refs)}")
    agg = defaultdict(lambda: [0, 0])
    for key, month, size in conn.execute(
            "SELECT key, to_char(stored_at, 'YYYY-MM'), octet_length(data) FROM raw_blob"):
        a = agg[(key.split("/", 1)[0], month, key in refs)]
        a[0] += 1
        a[1] += size
    print("\nnamespace | month | named | rows | stored MB")
    for (ns, month, named), (n, b) in sorted(agg.items()):
        print(f"{ns} | {month} | {named} | {n} | {b / 1e6:.0f}")
    # SHAPE ONLY (json top-level keys / html), never text: what the unnamed raw blobs are, by stored MB.
    import json
    import random
    import zlib
    from collections import Counter
    unnamed = [k for (k,) in conn.execute("SELECT key FROM raw_blob WHERE key LIKE 'raw/%%'") if k not in refs]
    random.seed(1221)
    sample = random.sample(unnamed, min(600, len(unnamed)))
    shapes, mb = Counter(), Counter()
    for _key, data in conn.execute("SELECT key, data FROM raw_blob WHERE key = ANY(%s)", (sample,)):
        raw = zlib.decompress(data)
        s = raw.lstrip()[:1]
        if s in (b"{", b"["):
            try:
                obj = json.loads(raw)
                sh = ("json{" + ",".join(k[:16] for k in sorted(obj)[:4]) + "}") if isinstance(obj, dict) else "json[list]"
            except ValueError:
                sh = "json? unparsed"
        elif s == b"<":
            sh = "html/xml"
        else:
            sh = "other"
        shapes[sh] += 1
        mb[sh] += len(data)
    print(f"\nunnamed raw blobs: {len(unnamed)}; shapes in a random sample of {len(sample)} (count, stored kB):")
    for sh, n in mb.most_common(10):
        print(f"  {shapes[sh]:4d}  {n // 1000:7d} kB  {sh}")
