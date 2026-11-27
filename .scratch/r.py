import sys, json, glob
log = open(".scratch/l.txt", "w", encoding="utf-8"); sys.stdout = log; sys.stderr = log
try:
    import pandas as pd, numpy as np
    f = glob.glob("notebooks/06b*.ipynb"); print("notebook:", f)
    nb = json.load(open(f[0], encoding="utf-8"))
    SKIP = ["it/s]", "s/it]", "Warning", "warnings.warn", "reconstructing", "downloading bytes", "config.json", "LOAD REPORT", "num_labels"]
    for i, x in enumerate(nb["cells"]):
        if x["cell_type"] != "code": continue
        for o in x.get("outputs", []):
            t = o.get("output_type")
            if t == "stream": txt = "".join(o.get("text", ""))
            elif t == "error": txt = "ERROR " + o.get("ename", "") + ": " + o.get("evalue", "")
            else: continue
            txt = "\n".join(l for l in txt.splitlines() if not any(k in l for k in SKIP))
            if '"locked_on"' in txt: continue
            if txt.strip(): print(f"--- cell {i} (exec {x.get('execution_count')})\n" + (txt if len(txt) < 3500 else txt[:1800] + "\n...\n" + txt[-1500:]))
    print("\n#### thresholds.json in src:"); print(open("src/soibill/forensics/thresholds.json").read())
    L = json.load(open("data/metrics/forensics-lock-v2-cpu.json"))
    print("lock keys:", list(L.keys())); print("runtime", L["runtime"]); print("val_report", json.dumps(L["val_report"]))
    v = pd.read_csv("data/metrics/val_scores_fp32.csv")
    print("val_scores_fp32:", v.shape, list(v.columns)[:30])
    d = (v.new_image - v.ref_image).abs()
    print("fp32 vs fp16 image: max", d.max(), "median", d.median(), "| field max", (v.new_field - v.ref_field).abs().max())
except BaseException:
    import traceback; traceback.print_exc()
log.close()