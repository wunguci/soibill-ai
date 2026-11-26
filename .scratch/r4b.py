import sys, json
log = open(".scratch/log.txt", "w", encoding="utf-8"); sys.stdout = log; sys.stderr = log
try:
    import numpy as np, pandas as pd, os, re
    from sklearn.metrics import roc_auc_score
    SKIP=["it/s]","s/it]","Warning","warnings.warn","chained","Copy-on","df[\"col\"]","df.loc[row","caveats","typical example","include_groups","Use `df","is_causal","torch.onnx.export","reconstructing","downloading bytes","config.json"]
    nb = json.load(open("notebooks/04b-forensics-training-v2.ipynb", encoding="utf-8"))
    for i, x in enumerate(nb["cells"]):
        if x["cell_type"] != "code": continue
        src = "".join(x["source"])
        print(f"\n===== cell {i} (exec {x.get('execution_count')}): {src.splitlines()[0][:60]}")
        for o in x.get("outputs", []):
            t = o.get("output_type")
            if t == "stream": txt = "".join(o.get("text", ""))
            elif t in ("execute_result", "display_data"):
                d = o.get("data", {}); txt = "".join(d.get("text/plain", "")) if "text/plain" in d else "[%s]" % ",".join(d.keys())
            elif t == "error": txt = "ERROR " + o.get("ename", "") + ": " + o.get("evalue", "")
            else: txt = t
            txt = "\n".join(l for l in txt.splitlines() if not any(k in l for k in SKIP))
            if "LOAD REPORT" in txt: txt = txt.split("LOAD REPORT")[0] + "[load report cut]"
            if txt.strip(): print(txt if len(txt) < 2500 else txt[:1200] + "\n...[cut]...\n" + txt[-1200:])
    t2 = json.load(open("data/metrics/forensics-training-v2.json", encoding="utf-8"))
    print("\n#### training-v2 json:", t2.get("run_date"), t2.get("run_mode"), t2.get("version"), "| epochs", t2["train"]["epochs_done"], "| test used", t2.get("test_split_used"))
    print("val_full_best:", json.dumps(t2["val_full_best"]))
    print("onnx:", t2["onnx"])
    print("contract:", json.dumps(json.load(open("data/metrics/inference_contract.json"))))
    s1 = pd.read_csv("data/metrics/forensics-val-scores-v1.csv"); s2 = pd.read_csv("data/metrics/forensics-val-scores-v2.csv")
    print("\nrows v1", len(s1), "v2", len(s2), "same img set:", set(s1.img) == set(s2.img))
    meta = {}
    for l in open("data/raw/aiforge-doc/metadata.jsonl", encoding="utf-8"):
        r = json.loads(l); meta[r["image"]] = (r["source_dataset"], r["assigned_tool"])
    def src_(r):
        p = r.img.replace("aiforge-doc-v1/", "")
        if r.domain != "aiforge": return "soibill_vn"
        if r.label == 1: return meta.get(p, ("?", "?"))[0]
        n = os.path.basename(p).lower()
        for k in ("cord", "wildreceipt", "sroie", "xfund"):
            if n.startswith(k): return k
        if re.match(r"^x\d", n): return "sroie"
        if re.match(r"^[0-9a-f]{40}\.", n): return "wildreceipt"
        return "unknown"
    def catch(y, s, f):
        a = np.sort(s[y == 0]); k = int(np.floor(f * len(a)))
        return float((s[y == 1] >= np.nextafter(a[-k - 1], 1)).mean())
    for name, s in [("v1", s1), ("v2", s2)]:
        s = s.copy(); s["src"] = [src_(r) for r in s.itertuples()]
        print(f"\n--- {name}")
        for d, g in s.groupby("domain"):
            y, sc = g.label.values, g.score.values
            print(f"  {d:11s} AUC {roc_auc_score(y, sc):.4f} | bat @1% {catch(y, sc, .01):.3f} @5% {catch(y, sc, .05):.3f} @10% {catch(y, sc, .10):.3f} | that trung vi {np.median(sc[y==0]):.3f} p95 {np.quantile(sc[y==0], .95):.3f} | sua trung vi {np.median(sc[y==1]):.3f}")
        a = s[s.domain == "aiforge"]
        print("  theo nguon:", {k: round(roc_auc_score(g.label, g.score), 3) for k, g in a.groupby("src") if g.label.nunique() == 2})
except BaseException:
    import traceback; traceback.print_exc()
log.close()