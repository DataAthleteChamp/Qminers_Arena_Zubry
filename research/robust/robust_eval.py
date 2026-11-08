"""Multi-tape robustness evaluation with continuous-inventory 3000 s blocks.

Usage: uv run --locked python research/robust/robust_eval.py TAG strategy.py [strategy2.py ...]
Each (strategy, tape) runs through tools.run_experiment (recorded, --no-logs keeps pnl.csv).
Block PnL is read from logs/<id>/pnl.csv (one-second marked-to-market curve), mirroring the
server validation report's 3000 s blocks. Public tapes are not the hidden evaluation.
"""

from __future__ import annotations

import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd

TAPES = {
    "r2pub": ("data/round0/round2_public.csv", "round2"),
    "r3pub": ("data/round0/round3_public.csv", "round3"),
    "r4pub": ("data/round0/round4_public.csv", "round4"),
    "r1": ("data/round1.csv", "round1"),
    "s2": ("data/round0/sample_v2.csv", "round0"),
    "s1": ("data/round0/sample.csv", "round0"),
    # derived price-mirrored tapes (research/robust/make_mirror.py): same microstructure, reversed trend
    "r2m": ("data/derived/round2_public_mirror.csv", "round2"),
    "r1m": ("data/derived/round1_mirror.csv", "round1"),
}
DEFAULT_TAPES = ["r2pub", "r1", "s2", "s1"]
BLOCK_S = 3000
ROOT = Path(__file__).resolve().parents[2]


def run(tag: str, strat: str, tape: str) -> dict:
    path, rnd = TAPES[tape]
    eid = f"rob-{tag}-{Path(strat).stem}-{tape}".replace("_", "-").replace("+", "p")
    exp = ROOT / "research" / "experiments" / eid
    if not (exp / "outcome.json").exists():
        subprocess.run(
            ["uv", "run", "--locked", "python", "-m", "tools.run_experiment", "--id", eid, "--owner", "claude",
             "--round", rnd, "--strategy", strat, "--backtest", path,
             "--hypothesis", f"Robustness block evaluation of {Path(strat).name} on {tape}",
             "--reject-if", "breach_penalty > 0 or worst 3000 s block strongly negative"],
            cwd=ROOT, capture_output=True, text=True, check=False)
    out = json.loads((exp / "outcome.json").read_text())
    res = {"id": eid, "status": out["status"]}
    if out["status"] != "success":
        res["err"] = out.get("stderr", "")[-300:]
        return res
    kv = dict(l.split("=", 1) for l in out["stdout"].splitlines() if "=" in l)
    res.update(pnl=float(kv["pnl"]), pen=float(kv["breach_penalty"]), q95=int(kv["abs_inventory_q95"]))
    curve = pd.read_csv(ROOT / "logs" / eid / "pnl.csv")
    p = curve.set_index("elapsed_s").pnl
    edges = list(range(0, int(p.index.max()) + 1, BLOCK_S))
    if edges[-1] < p.index.max():
        edges.append(int(p.index.max()))
    blocks = []
    for a, b in zip(edges[:-1], edges[1:]):
        if b - a < 600:
            continue
        blocks.append(float(p.asof(b) - p.asof(a)))
    res["blocks"] = blocks
    res["mdd"] = float((p.cummax() - p).max())
    return res


def main() -> None:
    args = sys.argv[1:]
    tapes = DEFAULT_TAPES
    if args[0].startswith("--tapes="):
        tapes = args.pop(0).split("=", 1)[1].split(",")
    tag, strats = args[0], args[1:]
    jobs = [(s, t) for s in strats for t in tapes]
    with ThreadPoolExecutor(max_workers=6) as ex:
        results = list(ex.map(lambda st: run(tag, *st), jobs))
    rows = []
    for (s, t), r in zip(jobs, results):
        if r["status"] != "success":
            print(f"FAIL {s} {t}: {r.get('err')}")
            continue
        rows.append({"strategy": Path(s).stem, "tape": t, "pnl": r["pnl"], "pen": r["pen"], "q95": r["q95"],
                     "mdd": r["mdd"], "blocks": " ".join(f"{b:+.0f}" for b in r["blocks"])})
    df = pd.DataFrame(rows)
    pd.set_option("display.width", 250)
    print(df.to_string(index=False))
    agg = []
    for s, d in df.groupby("strategy", sort=False):
        bl = [float(x) for row in d.blocks for x in row.split()]
        agg.append({"strategy": s, "sum_pnl": d.pnl.sum(), "n_blocks": len(bl), "pos_blocks": sum(b > 0 for b in bl),
                    "worst_block": min(bl), "median_block": float(pd.Series(bl).median()),
                    "r2pub": float(d[d.tape == "r2pub"].pnl.sum()), "max_mdd": d.mdd.max()})
    print()
    print(pd.DataFrame(agg).to_string(index=False))
    out = ROOT / "research" / "robust" / f"summary_{tag}.csv"
    df.to_csv(out, index=False)


if __name__ == "__main__":
    main()
