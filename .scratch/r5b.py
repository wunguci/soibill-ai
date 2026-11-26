import sys, json
log = open(".scratch/log.txt", "w", encoding="utf-8"); sys.stdout = log; sys.stderr = log
try:
    import glob, os
    import pandas as pd, numpy as np
    cand = [p for p in glob.glob("notebooks/05b*.ipynb")]
    print("05b files:", cand)
    if cand:
        nb = json.load(open(cand[0], encoding="utf-8"))
        SKIP=["it/s]","s/it]","Warning","warnings.warn","chained","Copy-on","df[\"col\"]","df.loc[row","caveats","typical example","include_groups","Use `df","reconstructing","downloading bytes","config.json"]
        for i, x in enumerate(nb["cells"]):
            if x["cell_type"] != "code": continue
            src = "".join(x["source"])
            for o in x.get("outputs", []):
                t = o.get("output_type")
                if t == "stream": txt = "".join(o.get("text", ""))
                elif t == "error": txt = "ERROR " + o.get("ename", "") + ": " + o.get("evalue", "")
                else: continue
                txt = "\n".join(l for l in txt.splitlines() if not any(k in l for k in SKIP))
                if "LOAD REPORT" in txt: txt = txt.split("LOAD REPORT")[0]
                if '"aiforge_val"' in txt or '"n_images"' in txt: continue
                if txt.strip(): print(f"--- cell {i}\n" + (txt if len(txt) < 2500 else txt[:1100] + "\n...\n" + txt[-1300:]))
    m1 = json.load(open("data/metrics/milestone2-val.json", encoding="utf-8"))
    m2 = json.load(open("data/metrics/milestone2-val-v2.json", encoding="utf-8"))
    print("\n#### inputs v2:", m2["inputs"]["notebook04"], "| repro", m2["reproducibility_vs_notebook04"], "| trufor resized", m2["trufor"]["resized_images"])
    for k in ["aiforge_val", "soibill_vn_val"]:
        a, b = m1["milestone_2"][k], m2["milestone_2"][k]
        for f in ["ours_auc", "ours_auc_ci95", "trufor_auc", "diff_ci95", "ours_catch_at_fpr1", "ours_catch_at_fpr5", "trufor_catch_at_fpr1"]:
            print(f"{k:15s} {f:22s} v1 {a[f]}  v2 {b[f]}")
    print("milestone v2:", m2["milestone_2"]["milestone_2"])
    print("by source v2:", m2["milestone_2"]["aiforge_by_source"])
    print("by tool v2:", m2["milestone_2"]["aiforge_by_tool"])
    for k in ["ours/aiforge", "ours/soibill_vn"]:
        for name, m in [("v1", m1), ("v2", m2)]:
            h = m["h1"][k]
            print(f"H1 {k:16s} {name}:", {c: v["auc"] for c, v in h.items() if isinstance(v, dict)}, "| catch1:", {c: v["catch_at_fpr1"] for c, v in h.items() if isinstance(v, dict)}, "| supported", h["h1_supported"], "| field-best", h["field_minus_best_whole"], h["field_minus_best_whole_ci95"])
    print("pixel v2:", m2["pixel"]["ours/aiforge"], m2["pixel"]["ours/soibill_vn"])
    d1, d2 = m1["diagnostics_soibill_vn"], m2["diagnostics_soibill_vn"]
    print("region v1:", list(d1["top_pixel_region_genuine_ours"].items())[:5])
    print("region v2:", list(d2["top_pixel_region_genuine_ours"].items())[:6])
    for col in ["kind", "brand", "theme", "fmt", "recapture"]:
        print(f"diag {col}: v1", {k: v["ours_median"] for k, v in d1[col].items()}, "| v2", {k: (v["ours_median"], v["ours_field_median"]) for k, v in d2[col].items()})
    t1 = pd.read_csv("data/metrics/trufor-val-scores.csv"); t2 = pd.read_csv("data/metrics/trufor-val-scores-v2.csv")
    mm = t1[["id", "tru_trufor_score"]].merge(t2[["id", "tru_trufor_score"]], on="id")
    print("trufor v1 vs v2 csv: rows", len(t1), len(t2), "max diff", float((mm.iloc[:, 1] - mm.iloc[:, 2]).abs().max()))
    o = pd.read_csv("data/metrics/forensics-val-scores-v2-all.csv")
    g = o[(o.domain == "soibill_vn") & (o.kind == "genuine")].sort_values("ours_agg_top0_5", ascending=False)
    print("top genuine v2:", g[["id", "brand", "theme", "fmt", "ours_agg_top0_5", "ours_agg_field"]].head(8).to_string())
    print("genuine score quantiles v2:", np.round(g.ours_agg_top0_5.quantile([.5, .75, .9, .95, .99]).values, 3))
    rc = [c for c in o.columns if c.startswith("ours_region_")]
    hi = g[g.ours_agg_top0_5 > 0.9]
    print("n genuine >0.9:", len(hi), "/", len(g), "| region of these:", {c.replace("ours_region_", ""): round(float(hi[c].fillna(0).mean()), 3) for c in rc if hi[c].fillna(0).mean() > 0.01})
except BaseException:
    import traceback; traceback.print_exc()
log.close()