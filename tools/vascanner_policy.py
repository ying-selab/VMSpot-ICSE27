"""
VAScanner row of Table IV: VAScanner's published all-patched policy, which reports every method edited by the
vulnerability-fixing commit as vulnerable.

The policy returns an unordered set, so MAP and MRR are computed as macro precision and macro recall:
for each entry, precision = (ground-truth VMs in the set) / (edited methods), recall = (ground-truth VMs in the set) /
(ground-truth VMs), averaged over the entries of each group.

Edited methods are counted from the AST diffs with the same rules as the original count:
  * modified methods (methods in test files go to the test bucket),
  * removed methods (no test filter),
  * added methods (methods annotated with @Test or in test files go to the test bucket),
  * test methods (the test bucket above),
  * one overridden method of row 183 that the AST diff does not report.
On the development dataset this gives 4,274 edited methods (1,874 for single-VM and 2,400 for multi-VM entries).

Usage (from the project root):
    PYTHONPATH=. python tools/vascanner_policy.py                 # development dataset
    PYTHONPATH=. python tools/vascanner_policy.py --holdout       # holdout dataset
"""
import argparse
import copy
import csv
import json
import os

from tools.calculate_score import api_matches

# Row 183 (development dataset): the vulnerable method is an overridden method that the AST diff does not report;
# the original count adds it by hand
OVERRIDDEN = {183: ["SpringVaultClientConfiguration.sessionManager()"]}

# Holdout row 23 (CVE-2026-59323): the label names the class as W3CPropagation; the edited method is
# W3CBaggagePropagator.injector(...). The paper's VAScanner numbers use the corrected name
GT_ALIASES = {"W3CPropagation.injector": "W3CBaggagePropagator.injector(Propagation.Setter<R, String> setter)"}


def is_test_path(change, key):
    return "/test" in (change.get(key) or "").lower()


def edited_methods(changes, row, dataset):
    methods = [c for c in changes if "method" in (c.get("kind") or "").lower()]
    added, modified, removed, test = [], [], [], []
    for c in methods:
        if c["change_type"] == "modified":
            if is_test_path(c, "before_path") or is_test_path(c, "after_path"):
                test.append(c["symbol"])
            else:
                modified.append(c["symbol"])
        elif c["change_type"] == "removed":
            removed.append(c["symbol"])
    for c in methods:
        if "@Test" in (c.get("description") or "") or is_test_path(c, "path"):
            test.append(c["symbol"])
        elif c["change_type"] == "added":
            added.append(c["symbol"])
    overridden = OVERRIDDEN.get(row, []) if dataset == "dev" else []
    return added + modified + removed + overridden + test


def ground_truth(text, dataset):
    gt = [line.strip() for line in text.split("\n") if line.strip()]
    if dataset == "hd":
        gt = [next((v for k, v in GT_ALIASES.items() if g.startswith(k)), g) for g in gt]
    return gt


def main():
    p = argparse.ArgumentParser(description="Evaluate VAScanner's all-patched policy (macro precision / macro recall).")
    p.add_argument("--holdout", action="store_true", help="use data/holdout.csv and ast_diff_output_holdout/")
    args = p.parse_args()
    dataset = "hd" if args.holdout else "dev"
    csv_path, ast_dir = (("data/holdout.csv", "ast_diff_output_holdout") if args.holdout
                         else ("data/dataset.csv", "ast_diff_output"))

    records = []
    with open(csv_path, newline="", encoding="utf-8") as f:
        for row, entry in enumerate(csv.DictReader(f), start=2):
            gt = ground_truth(entry["Root cause description"], dataset)
            with open(os.path.join(ast_dir, f"{row}.json"), encoding="utf-8") as af:
                flagged = edited_methods(json.load(af), row, dataset)
            remaining, hits = copy.deepcopy(gt), 0
            for symbol in flagged:
                for g in remaining:
                    if api_matches(g, symbol):
                        remaining.remove(g)
                        hits += 1
                        break
            records.append({"row": row, "gt": len(gt), "edited": len(flagged), "hits": hits,
                            "group": "single" if len(gt) == 1 else "multi"})

    print(f"{'Group':14s} {'Entries':>7} {'VMs':>5} {'Edited':>7}  {'MAP (macro precision)':>22}  {'MRR (macro recall)':>19}")
    for group, label in (("single", "Single VM"), ("multi", "Multiple VMs"), ("total", "Total")):
        sel = [r for r in records if group == "total" or r["group"] == group]
        precision = sum(r["hits"] / r["edited"] for r in sel) / len(sel)
        recall = sum(r["hits"] / r["gt"] for r in sel) / len(sel)
        print(f"{label:14s} {len(sel):>7} {sum(r['gt'] for r in sel):>5} {sum(r['edited'] for r in sel):>7}"
              f"  {precision:>22.4f}  {recall:>19.4f}")


if __name__ == "__main__":
    main()
