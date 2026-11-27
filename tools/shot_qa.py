#!/usr/bin/env python3
"""shot_qa.py — 纯 ffmpeg + Pillow 的 AI 镜头审片 / 看视频工具（crv 的等价实现 + 审片指标）。

子命令
  watch <video> [-o OUT] [--scene 0.30] [--fps-floor 1.0] [--dedup 8] [--window 4] [--width 640]
        场景切换 + 密度下限抽帧 → 16x16 RGB 签名滑窗去重（crv 默认算法的简化版，无 settled/action 通道）
        → frames/*.jpg + frames.json + grids/grid_XX.jpg(3x3, 带时间码) + MANIFEST.txt
  qa <video> [-o OUT] [--sheet 12] [--cols 4] [--cell 270]
        逐帧指标：YAVG(亮度) YDIF(帧差) SATAVG(饱和度) scene_score
        → metrics.csv + qa.json(问题清单) + sheet.jpg(均匀抽 N 帧带时间码) + fml.jpg(首/中/尾大图) + curve.png
  cut <a.mp4> <b.mp4> [-o OUT]
        剪切点一致性：A 的最后一帧 vs B 的第一帧并排 + 亮度/饱和度/色相差 → cut.jpg + cut.json
只读源视频，不修改输入文件。
"""
import argparse, json, os, re, statistics, subprocess, sys, glob, shutil

from PIL import Image, ImageDraw, ImageFont

FONT = None
for p in ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]:
    if os.path.exists(p):
        FONT = ImageFont.truetype(p, 18)
FONT = FONT or ImageFont.load_default()


def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True, errors="replace")


def probe(video):
    r = run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
             "stream=width,height,r_frame_rate,nb_frames:format=duration", "-of", "json", video])
    j = json.loads(r.stdout or "{}")
    s = (j.get("streams") or [{}])[0]
    num, den = (s.get("r_frame_rate", "24/1").split("/") + ["1"])[:2]
    fps = float(num) / float(den or 1)
    return {"w": s.get("width"), "h": s.get("height"), "fps": fps,
            "dur": float(j.get("format", {}).get("duration", 0) or 0),
            "nb_frames": int(s.get("nb_frames") or 0)}


def fmt(t):
    m, s = divmod(max(0.0, t), 60)
    return f"{int(m):02d}:{s:06.3f}"


# ---------------------------------------------------------------- metrics
def frame_metrics(video):
    """一次 ffmpeg：每帧 scene_score + signalstats(YAVG/YDIF/SATAVG/HUEMED)。"""
    vf = "select='gte(scene,0)',signalstats,metadata=print:file=-"
    r = run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", video, "-vf", vf, "-f", "null", "-"])
    rows, cur = [], None
    for line in r.stdout.splitlines():
        m = re.match(r"frame:(\d+)\s+pts:\S+\s+pts_time:([0-9.]+)", line)
        if m:
            cur = {"n": int(m.group(1)), "t": float(m.group(2))}
            rows.append(cur)
            continue
        if cur is None or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.replace("lavfi.", "").replace("signalstats.", "")
        if k in ("scene_score", "YAVG", "YDIF", "SATAVG", "HUEMED", "YMIN", "YMAX"):
            try:
                cur[k] = float(v)
            except ValueError:
                pass
    return rows


def analyse(rows, fps):
    issues = []
    Y = [r.get("YAVG", 0) for r in rows]
    D = [r.get("YDIF", 0) for r in rows]
    S = [r.get("SATAVG", 0) for r in rows]
    sc = [r.get("scene_score", 0) for r in rows]
    n = len(rows)
    if n < 3:
        return issues, {}
    medD = statistics.median(D[1:]) if n > 1 else 0
    # 1) 闪烁：亮度偏离 ±3 帧中位数（孤立尖峰）
    for i in range(n):
        lo, hi = max(0, i - 3), min(n, i + 4)
        nb = [Y[j] for j in range(lo, hi) if j != i]
        dev = Y[i] - statistics.median(nb)
        if abs(dev) >= 6:
            issues.append({"type": "flicker", "t": rows[i]["t"], "frame": rows[i]["n"],
                           "detail": f"YAVG {Y[i]:.1f} 偏离邻域中位数 {dev:+.1f}"})
    # 2) 帧差尖峰：YDIF 远大于本镜头常态 → 跳变/肢体或背景突变/形变
    for i in range(1, n):
        if D[i] > max(8.0, 3.5 * medD) and sc[i] < 0.30:
            issues.append({"type": "jump", "t": rows[i]["t"], "frame": rows[i]["n"],
                           "detail": f"YDIF {D[i]:.1f} vs 中位数 {medD:.1f}（突变/形变，看该帧前后）"})
    # 3) 镜头内硬切：生成镜头内部不该有 scene>0.3
    for i in range(1, n):
        if sc[i] >= 0.30:
            issues.append({"type": "hidden_cut", "t": rows[i]["t"], "frame": rows[i]["n"],
                           "detail": f"scene_score {sc[i]:.2f}（镜头内硬切/瞬移/重绘）"})
    # 4) 冻结/卡帧：连续 ≥ 0.25s YDIF<0.3
    run_start = None
    min_run = max(4, round(fps * 0.25))
    for i in range(1, n + 1):
        frozen = i < n and D[i] < 0.3
        if frozen and run_start is None:
            run_start = i
        if not frozen and run_start is not None:
            if i - run_start >= min_run:
                issues.append({"type": "freeze", "t": rows[run_start]["t"], "frame": rows[run_start]["n"],
                               "detail": f"{i - run_start} 帧几乎无变化（卡帧/补帧重复）"})
            run_start = None
    # 5) 曝光 / 饱和度漂移：首尾 0.5s 均值比较
    k = max(2, round(fps * 0.5))
    dy = statistics.mean(Y[-k:]) - statistics.mean(Y[:k])
    ds = statistics.mean(S[-k:]) - statistics.mean(S[:k])
    if abs(dy) >= 12:
        issues.append({"type": "exposure_drift", "t": rows[-1]["t"], "detail": f"首→尾亮度 {dy:+.1f}"})
    if abs(ds) >= 10:
        issues.append({"type": "saturation_drift", "t": rows[-1]["t"], "detail": f"首→尾饱和度 {ds:+.1f}"})
    summary = {"frames": n, "YAVG_min": min(Y), "YAVG_max": max(Y), "YAVG_first": Y[0], "YAVG_last": Y[-1],
               "YDIF_median": medD, "YDIF_max": max(D[1:]), "SAT_first": S[0], "SAT_last": S[-1],
               "scene_max": max(sc[1:]), "exposure_drift": dy, "saturation_drift": ds}
    return issues, summary


# ---------------------------------------------------------------- frames & sheets
def grab(video, t, path, width):
    run(["ffmpeg", "-v", "error", "-y", "-ss", f"{t:.3f}", "-i", video, "-frames:v", "1",
         "-vf", f"scale={width}:-2", path])
    return path


def sheet(paths, labels, out, cols, cell):
    ims = [Image.open(p).convert("RGB") for p in paths if os.path.exists(p)]
    if not ims:
        return None
    cw = cell
    ch = int(ims[0].height * cw / ims[0].width)
    lab = 26
    rows = (len(ims) + cols - 1) // cols
    sh = Image.new("RGB", (cols * cw, rows * (ch + lab)), "black")
    d = ImageDraw.Draw(sh)
    for i, im in enumerate(ims):
        x, y = (i % cols) * cw, (i // cols) * (ch + lab)
        sh.paste(im.resize((cw, ch)), (x, y + lab))
        d.text((x + 6, y + 3), labels[i], fill="yellow", font=FONT)
    sh.save(out, quality=88)
    return out


def curve(rows, out, issues):
    W, H, pad = 900, 300, 30
    im = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(im)
    if not rows:
        return
    T = rows[-1]["t"] or 1
    def xy(t, v, vmax):
        return pad + (W - 2 * pad) * t / T, H - pad - (H - 2 * pad) * min(v, vmax) / vmax
    for key, col, vmax in (("YAVG", "black", 255), ("SATAVG", "purple", 128), ("YDIF", "red", 40)):
        pts = [xy(r["t"], r.get(key, 0), vmax) for r in rows]
        d.line(pts, fill=col, width=2)
    for it in issues:
        x, _ = xy(it["t"], 0, 1)
        d.line([(x, pad), (x, H - pad)], fill="orange", width=1)
    d.text((pad, 5), "black=YAVG/255  purple=SATAVG/128  red=YDIF/40  orange=issue", fill="black", font=FONT)
    im.save(out)


# ---------------------------------------------------------------- commands
def cmd_qa(a):
    os.makedirs(a.out, exist_ok=True)
    info = probe(a.video)
    rows = frame_metrics(a.video)
    issues, summ = analyse(rows, info["fps"])
    with open(os.path.join(a.out, "metrics.csv"), "w") as f:
        f.write("frame,t,YAVG,YDIF,SATAVG,HUEMED,scene\n")
        for r in rows:
            f.write(f"{r['n']},{r['t']:.3f},{r.get('YAVG',0):.2f},{r.get('YDIF',0):.2f},"
                    f"{r.get('SATAVG',0):.2f},{r.get('HUEMED',0):.1f},{r.get('scene_score',0):.3f}\n")
    dur = info["dur"] or (rows[-1]["t"] if rows else 0)
    fdir = os.path.join(a.out, "frames"); os.makedirs(fdir, exist_ok=True)
    ts = [min(dur - 0.05, (i + 0.5) * dur / a.sheet) for i in range(a.sheet)]
    # 问题帧也抽出来（前一帧 + 问题帧），去重后合进审片表
    bad = sorted({round(it["t"], 3) for it in issues if it["type"] in ("flicker", "jump", "hidden_cut")})[:8]
    paths, labels = [], []
    for i, t in enumerate(ts):
        paths.append(grab(a.video, t, os.path.join(fdir, f"s{i:02d}.jpg"), a.cell * 2)); labels.append(fmt(t))
    sheet(paths, labels, os.path.join(a.out, "sheet.jpg"), a.cols, a.cell)
    if bad:
        bp, bl = [], []
        step = 1.0 / (info["fps"] or 24)
        for t in bad:
            for tt, tag in ((max(0, t - step), "prev"), (t, "ISSUE")):
                bp.append(grab(a.video, tt, os.path.join(fdir, f"b_{tt:.3f}.jpg"), a.cell * 2)); bl.append(f"{tag} {fmt(tt)}")
        sheet(bp, bl, os.path.join(a.out, "issues.jpg"), 4, a.cell)
    fml = [grab(a.video, t, os.path.join(fdir, f"fml{i}.jpg"), 540)
           for i, t in enumerate([0.0, dur / 2, max(0, dur - 0.05)])]
    sheet(fml, ["first " + fmt(0), "mid " + fmt(dur / 2), "last " + fmt(dur - 0.05)],
          os.path.join(a.out, "fml.jpg"), 3, 420)
    curve(rows, os.path.join(a.out, "curve.png"), issues)
    res = {"video": a.video, "info": info, "summary": summ, "issues": issues,
           "outputs": {k: os.path.join(a.out, v) for k, v in
                       (("sheet", "sheet.jpg"), ("first_mid_last", "fml.jpg"), ("curve", "curve.png"),
                        ("metrics", "metrics.csv"), ("issues_sheet", "issues.jpg" if bad else ""))}}
    json.dump(res, open(os.path.join(a.out, "qa.json"), "w"), ensure_ascii=False, indent=1)
    print(json.dumps({"summary": summ, "issue_count": len(issues),
                      "issues": issues[:15], "out": a.out}, ensure_ascii=False, indent=1))


def cmd_cut(a):
    os.makedirs(a.out, exist_ok=True)
    ia, ib = probe(a.a), probe(a.b)
    pa = grab(a.a, max(0, ia["dur"] - 1.5 / (ia["fps"] or 24)), os.path.join(a.out, "a_last.jpg"), 540)
    pb = grab(a.b, 0.0, os.path.join(a.out, "b_first.jpg"), 540)
    def stats(p):
        r = run(["ffmpeg", "-v", "error", "-i", p, "-vf", "signalstats,metadata=print:file=-", "-f", "null", "-"])
        o = {}
        for k in ("YAVG", "SATAVG", "HUEMED", "UAVG", "VAVG"):
            m = re.search(rf"signalstats\.{k}=([0-9.]+)", r.stdout)
            o[k] = float(m.group(1)) if m else None
        return o
    sa, sb = stats(pa), stats(pb)
    diff = {k: (sb[k] - sa[k]) if sa[k] is not None and sb[k] is not None else None for k in sa}
    flags = []
    if diff["YAVG"] is not None and abs(diff["YAVG"]) > 15: flags.append(f"亮度跳 {diff['YAVG']:+.1f}")
    if diff["SATAVG"] is not None and abs(diff["SATAVG"]) > 12: flags.append(f"饱和度跳 {diff['SATAVG']:+.1f}")
    if diff["UAVG"] is not None and (abs(diff["UAVG"]) > 6 or abs(diff["VAVG"]) > 6): flags.append("色温/色偏跳")
    sheet([pa, pb], [f"A last  {os.path.basename(a.a)}", f"B first {os.path.basename(b_name(a.b))}"],
          os.path.join(a.out, "cut.jpg"), 2, 480)
    res = {"a": a.a, "b": a.b, "a_last": sa, "b_first": sb, "diff": diff, "flags": flags,
           "sheet": os.path.join(a.out, "cut.jpg")}
    json.dump(res, open(os.path.join(a.out, "cut.json"), "w"), ensure_ascii=False, indent=1)
    print(json.dumps(res, ensure_ascii=False, indent=1))


def b_name(p):
    return p


def cmd_watch(a):
    os.makedirs(a.out, exist_ok=True)
    fdir = os.path.join(a.out, "frames")
    shutil.rmtree(fdir, ignore_errors=True); os.makedirs(fdir)
    info = probe(a.video)
    every_n = max(1, round(info["fps"] * a.fps_floor))
    sel = f"gt(scene,{a.scene})+not(mod(n,{every_n}))"
    r = run(["ffmpeg", "-hide_banner", "-i", a.video, "-vf", f"select='{sel}',showinfo,scale={a.width}:-2",
             "-fps_mode", "vfr", os.path.join(fdir, "raw_%05d.jpg"), "-loglevel", "info"])
    times = [float(x) for x in re.findall(r"pts_time:([0-9.]+)", r.stderr)]
    raws = sorted(glob.glob(os.path.join(fdir, "raw_*.jpg")))
    if len(times) != len(raws):
        times = [None] * len(raws)
    def sig(p):
        return list(Image.open(p).convert("RGB").resize((16, 16)).getdata())
    def pct(x, y, tol=25):
        return 100.0 * sum(max(abs(p[0]-q[0]), abs(p[1]-q[1]), abs(p[2]-q[2])) > tol for p, q in zip(x, y)) / len(x)
    recent, kept = [], []
    for p, t in zip(raws, times):
        s = sig(p)
        d = min((pct(s, k) for k in recent), default=None)
        if d is None or d > a.dedup:
            kept.append((p, t, d)); recent.append(s); recent = recent[-a.window:]
        else:
            os.remove(p)
    recs = []
    for i, (p, t, d) in enumerate(kept, 1):
        nm = f"frame_{i:03d}.jpg"; os.rename(p, os.path.join(fdir, nm))
        recs.append({"file": nm, "timestamp_sec": t, "timestamp": fmt(t) if t is not None else None,
                     "diff_pct": d})
    json.dump({"frames": recs}, open(os.path.join(a.out, "frames.json"), "w"), indent=1)
    gdir = os.path.join(a.out, "grids"); os.makedirs(gdir, exist_ok=True)
    for g in range(0, len(recs), 9):
        b = recs[g:g + 9]
        sheet([os.path.join(fdir, r["file"]) for r in b], [f"{r['file'][6:9]} {r['timestamp']}" for r in b],
              os.path.join(gdir, f"grid_{g // 9 + 1:02d}.jpg"), 3, 320)
    with open(os.path.join(a.out, "MANIFEST.txt"), "w") as f:
        f.write(f"source: {a.video}\nduration: {info['dur']:.2f}s fps {info['fps']:.2f} {info['w']}x{info['h']}\n")
        f.write(f"frames: {len(recs)} kept of {len(raws)} extracted (scene>{a.scene} or every {a.fps_floor}s; dedup {a.dedup}% window {a.window})\n")
        for r in recs:
            f.write(f"  {r['file']}  {r['timestamp']}\n")
    print(open(os.path.join(a.out, "MANIFEST.txt")).read())


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    w = sp.add_parser("watch"); w.add_argument("video"); w.add_argument("-o", "--out", default="watch-out")
    w.add_argument("--scene", type=float, default=0.30); w.add_argument("--fps-floor", type=float, default=1.0)
    w.add_argument("--dedup", type=float, default=8); w.add_argument("--window", type=int, default=4)
    w.add_argument("--width", type=int, default=640)
    q = sp.add_parser("qa"); q.add_argument("video"); q.add_argument("-o", "--out", default="qa-out")
    q.add_argument("--sheet", type=int, default=12); q.add_argument("--cols", type=int, default=4)
    q.add_argument("--cell", type=int, default=270)
    c = sp.add_parser("cut"); c.add_argument("a"); c.add_argument("b"); c.add_argument("-o", "--out", default="cut-out")
    a = ap.parse_args()
    {"watch": cmd_watch, "qa": cmd_qa, "cut": cmd_cut}[a.cmd](a)


if __name__ == "__main__":
    main()
