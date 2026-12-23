"""
Recompute the numbers in Tables IV-VI, Fig. 6(b) and Fig. 7 of the paper from the per-entry results in
data/Data-final-184.xlsx (development dataset) and data/Data-new-30.xlsx (holdout dataset).
The VAScanner row of Table IV comes from tools/vascanner_policy.py.

Metrics follow Section V-A: MAP and MRR are averaged over entries; Recall@k (R@k) pools the retrieved and the
ground-truth VMs of all entries. Entries whose request failed stay in the denominators with no retrieved VMs.

Usage (from the project root):
    PYTHONPATH=. python tools/make_tables.py
"""
import csv
import statistics
from decimal import Decimal, ROUND_HALF_UP

import openpyxl

from tools.calculate_score import parse_api_list, calculate_ap_rr, calculate_recall_at_k

WORKBOOKS = {"dev": "data/Data-final-184.xlsx", "hd": "data/Data-new-30.xlsx"}
DATASETS = {"dev": "data/dataset.csv", "hd": "data/holdout.csv"}
KS = (1, 5, 10, 50)

# Tab of every experiment in the two workbooks (the same tab names as in the makefile).
# Repeated runs carry the suffixes -1, -2 and -3.
RUNS = ("", "-1", "-2", "-3")
VMSPOT_RUNS = [f"VMSpot-gpt-oss-120b-high{s}" for s in RUNS]
TABLE4 = {  # approach: (development tab, holdout tab)
    "CVE": ("CVE-only-gpt-oss-120b-high", "CVE-only-gpt-oss-120b-high"),
    "VFC": ("commit-only-gpt-oss-120b-high", "commit-only-gpt-oss-120b-high"),
    "CVE+VFC": ("CVE+commit-gpt-oss-120b", "CVE+commit-gpt-oss-120b"),
    "CVE+VFC+Websearch": ("CVE+Commit+Websearch-gpt-oss", "CVE+Commit+Websearch-gpt-oss"),
    "Codex": ("Codex result", "Codex result"),
    "VMSpot": ("VMSpot-gpt-oss-120b-high", "VMSpot-gpt-oss-120b-high-1"),
}
TABLE5 = {  # configuration: the four runs on the development dataset
    "VMSpot": VMSPOT_RUNS,
    "w/o V1": [f"ablation_study-noStep1-high{s}" for s in RUNS],
    "w/o V2": [f"ablation_study-noStep2-high{s}" for s in RUNS],
    "w/o V3": [f"ablation_study-noStep3-high{s}" for s in RUNS],
    "Medium reasoning": [f"ablation_study-medium{s}" for s in RUNS],
    "Low reasoning": [f"ablation_study-low{s}" for s in RUNS],
}
TABLE6 = {  # LLM: (development tab, holdout tab, API price per 1M input/output tokens)
    "GPT-oss-120b": ("VMSpot-gpt-oss-120b-high", "VMSpot-gpt-oss-120b-high-1", None),
    "GPT-5.1": ("VMSpot-gpt5.1-high", "VMSpot-gpt5.1-high", (1.25, 10)),
    "Claude-4.5-Opus": ("VMSpot-claude4.5-high", "VMSpot-claude4.5-high-1", (5, 25)),
    "Gemini-3.1-Pro": ("VMSpot-gemini3.1-high-1", "VMSpot-gemini3.1-high", "gemini"),
}
CODEX_PRICE = (1.25, 0.125, 10)  # GPT-5.1-Codex-Max per 1M tokens: input, cached input, output

_books, _cache = {}, {}


def num(v):
    if v is None or v == "":
        return None
    try:
        return float(str(v).replace(",", ""))
    except ValueError:
        return None


def entries(ds, tab):
    """Per-entry results of one tab."""
    if (ds, tab) in _cache:
        return _cache[(ds, tab)]
    if ds not in _books:
        _books[ds] = openpyxl.load_workbook(WORKBOOKS[ds], read_only=True, data_only=True)
    with open(DATASETS[ds], newline="", encoding="utf-8") as f:
        n = sum(1 for _ in csv.DictReader(f))
    rows = [list(r) for r in _books[ds][tab].iter_rows(min_row=1, max_row=n + 1, values_only=True)]
    header = ["" if h is None else str(h) for h in rows[0]]

    def col(name):
        return next((i for i, h in enumerate(header) if h == name or h.startswith(name + " (")), None)

    codex = col("llm_result") is None and col("codex_cli_result") is not None
    i_res = col("codex_cli_result") if codex else col("llm_result")
    i_in, i_out, i_time = ((col("Input Tokens (CLI)"), col("Output Tokens (CLI)"), col("Duration (seconds, CLI)")) if codex
                           else (col("Input Tokens"), col("Output Tokens"), col("Duration (seconds)")))
    i_cached, i_gt = col("Cached Tokens (CLI)"), col("Root cause description")
    out = []
    for r in rows[1:]:
        r = r + [None] * (len(header) - len(r))
        text = lambda i: "" if i is None or r[i] is None else str(r[i])
        gt, res = parse_api_list(text(i_gt)), parse_api_list(text(i_res))
        ap, rr = calculate_ap_rr(gt, res)
        out.append({"gt": gt, "ap": ap, "rr": rr, "rec": {k: calculate_recall_at_k(gt, res, k)[0] for k in KS},
                    "tin": num(r[i_in]), "tout": num(r[i_out]), "time": num(r[i_time]),
                    "cached": num(r[i_cached]) if i_cached is not None else None,
                    "group": "single" if len(gt) == 1 else "multi"})
    _cache[(ds, tab)] = out
    return out


def summarize(es):
    def group(sel):
        vms = sum(len(e["gt"]) for e in sel)
        return {"map": sum(e["ap"] for e in sel) / len(sel), "mrr": sum(e["rr"] for e in sel) / len(sel),
                "hits": {k: sum(e["rec"][k] for e in sel) for k in KS},
                "recall": {k: sum(e["rec"][k] for e in sel) / vms for k in KS}}
    times = [e["time"] for e in es if e["time"] is not None]
    return {"single": group([e for e in es if e["group"] == "single"]), "multi": group([e for e in es if e["group"] == "multi"]),
            "total": group(es), "suc": sum(e["tin"] is not None for e in es),
            "tin": sum(e["tin"] or 0 for e in es), "tout": sum(e["tout"] or 0 for e in es),
            "cached": sum(e["cached"] or 0 for e in es), "time": sum(times) / len(times)}


def r(x, places=2):
    q = Decimal(1).scaleb(-places)
    d = Decimal(repr(x)).quantize(q, ROUND_HALF_UP)
    return f"{d}".lstrip("0") if places == 2 and d < 1 else f"{d}"


def tokens(x):
    if x >= 1e7:
        return f"{r(x / 1e6, 1)}M"
    return f"{r(x / 1e6)}M" if x >= 1e6 else f"{r(x / 1e3, 0)}K"


def table4():
    print("TABLE IV (VAScanner row: tools/vascanner_policy.py)")
    print(f"{'Approach':18s} {'Data':4s} {'Suc':>3}  {'Single VM: MAP MRR R@1 R@5 R@10 R@50':38s}  {'Multiple VMs':30s}  {'Total':30s}  In-Tok Out-Tok  Time(s)")
    for approach, tabs in TABLE4.items():
        for ds, tab in zip(("dev", "hd"), tabs):
            s = summarize(entries(ds, tab))
            cells = []
            for g in ("single", "multi", "total"):
                cells.append(" ".join([r(s[g]["map"]), r(s[g]["mrr"])] + [r(s[g]["recall"][k]) for k in KS]))
            cost = ""
            if approach == "Codex":
                p_in, p_cached, p_out = CODEX_PRICE
                cost = f"  cost ${((s['tin'] - s['cached']) * p_in + s['cached'] * p_cached + s['tout'] * p_out) / 1e6:.2f}"
            print(f"{approach:18s} {ds:4s} {s['suc']:>3}  {cells[0]:38s}  {cells[1]:30s}  {cells[2]:30s}  "
                  f"{tokens(s['tin']):>6} {tokens(s['tout']):>7}  {r(s['time'], 1):>7}{cost}")


def table5():
    print("\nTABLE V (development dataset, mean ± standard deviation across four runs; R@k as numbers of VMs)")
    for config, tabs in TABLE5.items():
        runs = [summarize(entries("dev", t))["total"] for t in tabs]
        ms = lambda xs, p: f"{r(statistics.mean(xs), p)}±{r(statistics.stdev(xs), p)}"
        cells = [ms([x["map"] for x in runs], 2), ms([x["mrr"] for x in runs], 2)] + [ms([x["hits"][k] for x in runs], 1) for k in KS]
        print(f"{config:18s} " + "  ".join(cells))


def table6_fig7():
    print("\nTABLE VI and Fig. 7 (tokens in thousands; API cost of the development run)")
    for model, (dev_tab, hd_tab, price) in TABLE6.items():
        for ds, tab in (("dev", dev_tab), ("hd", hd_tab)):
            s = summarize(entries(ds, tab))
            t = s["total"]
            cells = " ".join([r(t["map"]), r(t["mrr"])] + [r(t["recall"][k]) for k in KS])
            cost = ""
            if ds == "dev" and price == "gemini":
                # Gemini 3.1 Pro: $2/$12 per 1M tokens, or $4/$18 for requests whose input exceeds 200K tokens
                per_request = sum((e["tin"] or 0) * (4 if (e["tin"] or 0) > 200_000 else 2) +
                                  (e["tout"] or 0) * (18 if (e["tin"] or 0) > 200_000 else 12) for e in entries(ds, tab)) / 1e6
                by_total = (s["tin"] * 4 + s["tout"] * 18) / 1e6 if s["tin"] > 200_000 else (s["tin"] * 2 + s["tout"] * 12) / 1e6
                cost = f"  cost ${per_request:.2f} (tier per request) / ${by_total:.2f} (tier by total input)"
            elif ds == "dev" and price:
                cost = f"  cost ${(s['tin'] * price[0] + s['tout'] * price[1]) / 1e6:.2f}"
            print(f"{model:16s} {ds:4s} {s['suc']:>3}  {cells}  {r(s['time'], 1):>5}s  "
                  f"tokens {s['tin'] / 1e3:.0f}K/{s['tout'] / 1e3:.0f}K{cost}")


def fig6b():
    print("\nFig. 6(b): Recall@50 of VMSpot by ground-truth VM count (multiple-VM entries, development dataset)")
    multi = [e for e in entries("dev", TABLE4["VMSpot"][0]) if e["group"] == "multi"]
    for label, lo, hi in (("1-2", 1, 2), ("3-4", 3, 4), ("5-6", 5, 6), ("7-10", 7, 10), (">10", 11, 10 ** 9)):
        sel = [e for e in multi if lo <= len(e["gt"]) <= hi]
        vms, hits = sum(len(e["gt"]) for e in sel), sum(e["rec"][50] for e in sel)
        print(f"  {label:5s} n={len(sel):2d}  {hits}/{vms} = {hits / vms * 100:.1f}%")


if __name__ == "__main__":
    table4()
    table5()
    table6_fig7()
    fig6b()
