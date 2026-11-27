#!/usr/bin/env python3
"""html2mp4.py — 把 HTML/Canvas/SVG/CSS 动画确定性地逐帧录制成 MP4（不掉帧、可断点续渲）。

三种取帧模式（--mode auto 时按顺序自动检测）：
  renderAt : 页面提供 window.renderAt(t)（code-animation-prompts 的标准接口，可 async）
  seek     : 页面提供 window.__seek(t) 或 window.__draw(t)（原素材 X7 / B6 示例用的接口）
  virtual  : 什么接口都没有 → 注入"虚拟时钟"：接管 requestAnimationFrame / performance.now /
             Date / setTimeout / setInterval / Math.random(带种子) / CSS 与 Web Animations，
             每帧把时钟精确推进 1/fps 秒再截图。适合 LLM 写出的普通 rAF 循环页面、带状态累积的动画。
任何模式下页面自身的 rAF 循环都被冻结（不会在截图前偷偷重画）。

用法示例：
  python3 html2mp4.py anim.html -o out.mp4 --width 1080 --height 1920 --fps 30 --duration 8
  python3 html2mp4.py anim.html -o out.mp4 -W 1080 -H 1920 --stills 0,2.5,6   # 只出关键帧 PNG 检查
  python3 html2mp4.py page.html -o out.mp4 --mode virtual --duration 12 --query ""
  python3 html2mp4.py anim.html -o out.mp4 --audio bgm.wav                       # 混入现成音频
  python3 html2mp4.py anim.html -o out.mp4 --transparent --format png            # 透明叠加层 → 另出 .mov(ProRes 4444)

断点续渲：默认 --budget 100 秒（适配单条命令 120s 限制）。超时会保存已渲帧并以退出码 3 结束，
原命令再跑一次即从断点继续；帧全部到齐后自动编码，成功后删除中间帧（--keep-frames 保留）。
依赖：pip install playwright && python3 -m playwright install chromium ；ffmpeg 在 PATH。
"""
import argparse, functools, http.server, json, math, os, shutil, subprocess, sys, threading, time
from pathlib import Path
from urllib.parse import quote

VIRTUAL_CLOCK_JS = r"""
(() => {
  if (window.__vt) return;
  const SEED = __SEED__;
  let now = 0;                       // 虚拟毫秒
  const T0 = 1767225600000;          // 固定的"墙钟"起点 2026-01-01
  const RealDate = Date;
  function VDate(...a) {
    if (!(this instanceof VDate)) return new RealDate(T0 + now).toString();
    return a.length ? new RealDate(...a) : new RealDate(T0 + now);
  }
  VDate.prototype = RealDate.prototype;
  VDate.now = () => T0 + now; VDate.parse = RealDate.parse; VDate.UTC = RealDate.UTC;
  window.Date = VDate;
  try { performance.now = () => now; } catch (e) {
    Object.defineProperty(performance, 'now', { value: () => now, configurable: true });
  }
  if (SEED !== null) {
    let a = SEED >>> 0;
    Math.random = () => { a = (a + 0x6D2B79F5) >>> 0; let t = a;
      t = Math.imul(t ^ (t >>> 15), t | 1); t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
  }
  let rafQ = [], rafId = 0;
  window.requestAnimationFrame = cb => { const id = ++rafId; rafQ.push([id, cb]); return id; };
  window.cancelAnimationFrame = id => { rafQ = rafQ.filter(x => x[0] !== id); };
  let timers = [], tid = 0;
  const addT = (cb, ms, args, rep) => { const id = ++tid;
    timers.push({ id, at: now + Math.max(0, +ms || 0), cb, args, rep: rep ? Math.max(1, +ms || 0) : 0 }); return id; };
  window.setTimeout = (cb, ms, ...args) => addT(cb, ms, args, false);
  window.setInterval = (cb, ms, ...args) => addT(cb, ms, args, true);
  window.clearTimeout = window.clearInterval = id => { timers = timers.filter(t => t.id !== id); };
  const animStart = new WeakMap();
  function syncAnimations() {
    if (!document.getAnimations) return;
    for (const an of document.getAnimations()) {
      if (!animStart.has(an)) animStart.set(an, now);
      try { an.pause(); an.currentTime = now - animStart.get(an); } catch (e) {}
    }
  }
  function syncMedia() {
    for (const v of document.querySelectorAll('video,audio')) { try { v.pause(); v.currentTime = now / 1000; } catch (e) {} }
  }
  window.__vt = {
    now: () => now,
    // 推进到 ms：先按时间顺序触发到期的 timer，再执行一次 rAF 队列，再同步 CSS 动画
    step(ms, runRaf = true) {
      for (let guard = 0; guard < 100000; guard++) {
        timers.sort((x, y) => x.at - y.at || x.id - y.id);
        const t = timers[0]; if (!t || t.at > ms) break;
        now = Math.max(now, t.at);
        if (t.rep) t.at += t.rep; else timers.shift();
        try { typeof t.cb === 'function' ? t.cb(...t.args) : eval(t.cb); } catch (e) { console.error(e); }
      }
      now = ms;
      if (runRaf) { const q = rafQ; rafQ = []; for (const [, cb] of q) { try { cb(now); } catch (e) { console.error(e); } } }
      syncAnimations(); syncMedia();
      return now;
    },
    syncOnly(ms) { now = ms; syncAnimations(); syncMedia(); }
  };
})();
"""


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def parse():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("html", type=Path)
    p.add_argument("-o", "--output", type=Path, required=True)
    p.add_argument("-W", "--width", type=int, default=1080)
    p.add_argument("-H", "--height", type=int, default=1920)
    p.add_argument("--fps", type=float, default=30)
    p.add_argument("-d", "--duration", type=float, default=8)
    p.add_argument("--start", type=float, default=0, help="动画内起始秒（跳过片头）")
    p.add_argument("--mode", choices=["auto", "renderAt", "seek", "virtual"], default="auto")
    p.add_argument("--query", default="export=1", help="附加到 URL 的查询串（默认 export=1，让页面关闭自播放）")
    p.add_argument("--seed", type=int, default=20260101, help="Math.random 种子；-1 = 不替换")
    p.add_argument("--scale", type=float, default=1, help="deviceScaleFactor（>1 超采样，输出仍按 -W/-H 缩放）")
    p.add_argument("--format", choices=["png", "jpeg"], default="jpeg", help="中间帧格式（jpeg 快，png 无损/透明）")
    p.add_argument("--quality", type=int, default=95)
    p.add_argument("--crf", type=int, default=16)
    p.add_argument("--preset", default="medium")
    p.add_argument("--audio", type=Path)
    p.add_argument("--transparent", action="store_true", help="透明背景，另输出 ProRes 4444 .mov（需 --format png）")
    p.add_argument("--frames-dir", type=Path)
    p.add_argument("--keep-frames", action="store_true")
    p.add_argument("--budget", type=float, default=100, help="本次运行的秒数上限，超时保存进度并退出码 3")
    p.add_argument("--wait", type=float, default=0.3, help="加载后等待秒数（字体/图片）")
    p.add_argument("--stills", help="只导出这些时间点的 PNG，例如 0,2.5,7.9（不编码视频）")
    p.add_argument("--force", action="store_true", help="输出已存在时覆盖")
    return p.parse_args()


def main():
    a = parse()
    t_begin = time.time()
    src = a.html.resolve()
    if not src.is_file():
        sys.exit(f"HTML 不存在: {src}")
    if a.width % 2 or a.height % 2:
        sys.exit("宽高必须是偶数（yuv420p 要求）")
    if a.transparent:
        a.format = "png"
    out = a.output.resolve()
    if out.exists() and not a.force and not a.stills:
        sys.exit(f"输出已存在: {out}（加 --force 覆盖）")
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg and not a.stills:
        sys.exit("缺 ffmpeg")
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        sys.exit("缺 playwright：pip install playwright && python3 -m playwright install chromium")

    fps = a.fps
    N = max(1, round(a.duration * fps))
    times = [a.start + i / fps for i in range(N)]
    still_times = [float(x) for x in a.stills.split(",")] if a.stills else None
    fdir = (a.frames_dir or out.with_suffix(".frames")).resolve()
    if not still_times:
        fdir.mkdir(parents=True, exist_ok=True)
    ext = "png" if a.format == "png" else "jpg"
    meta_path = fdir / "_meta.json"
    meta = dict(html=str(src), w=a.width, h=a.height, fps=fps, start=a.start, n=N, mode=a.mode,
                seed=a.seed, scale=a.scale, query=a.query)
    if not still_times:
        if meta_path.exists() and json.loads(meta_path.read_text()) != meta:
            print("参数与已有中间帧不一致 → 清空重渲", flush=True)
            shutil.rmtree(fdir); fdir.mkdir(parents=True)
        meta_path.write_text(json.dumps(meta))
    fname = lambda i: fdir / f"f{i:06d}.{ext}"
    todo = [] if still_times else [i for i in range(N) if not fname(i).exists()]

    if not still_times and todo:
        handler = functools.partial(QuietHandler, directory=str(src.parent))
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
    elif still_times:
        handler = functools.partial(QuietHandler, directory=str(src.parent))
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
    else:
        srv = None

    partial = False
    if todo or still_times:
        with sync_playwright() as pw:
            br = pw.chromium.launch(args=["--disable-gpu-vsync", "--disable-frame-rate-limit",
                                          "--font-render-hinting=none", "--force-color-profile=srgb"])
            ctx = br.new_context(viewport={"width": a.width, "height": a.height}, device_scale_factor=a.scale)
            seed = "null" if a.seed < 0 else str(a.seed)
            ctx.add_init_script(VIRTUAL_CLOCK_JS.replace("__SEED__", seed))
            page = ctx.new_page()
            errs = []
            page.on("pageerror", lambda e: errs.append(str(e)))
            page.on("console", lambda m: m.type == "error" and errs.append("console: " + m.text))
            url = f"http://127.0.0.1:{srv.server_port}/{quote(src.name)}" + (f"?{a.query}" if a.query else "")
            page.goto(url, wait_until="load")
            page.evaluate("document.fonts && document.fonts.ready.then(()=>1)")
            # 等待字体/图片：用真实时间 sleep，虚拟时钟不动
            time.sleep(a.wait)
            page.evaluate("window.__vt.syncOnly(0)")   # CSS 动画起点锁在虚拟 0 秒
            mode = a.mode
            if mode == "auto":
                mode = page.evaluate("""() => typeof window.renderAt === 'function' ? 'renderAt'
                    : (typeof window.__seek === 'function' || typeof window.__draw === 'function') ? 'seek' : 'virtual'""")
            print(f"mode={mode}  {a.width}x{a.height}@{fps}fps  frames={N}  todo={len(todo) if todo else len(still_times)}", flush=True)
            if mode == "renderAt":
                go = "async t => { window.__vt.syncOnly(t*1000); await window.renderAt(t); }"
            elif mode == "seek":
                go = "async t => { window.__vt.syncOnly(t*1000); (window.__seek || window.__draw)(t); }"
            else:
                go = "t => { window.__vt.step(t*1000); }"
            shot_kw = dict(type=a.format, scale="css" if a.scale == 1 else "device", omit_background=a.transparent)
            if a.format == "jpeg":
                shot_kw["quality"] = a.quality

            def snap(path):
                page.screenshot(path=str(path), **shot_kw)

            if still_times:
                stdir = out.parent / (out.stem + "_stills"); stdir.mkdir(parents=True, exist_ok=True)
                if mode == "virtual":
                    st_sorted = sorted(still_times); k = 0; t = 0.0
                    while k < len(st_sorted):
                        nxt = min(t + 1 / fps, st_sorted[k])
                        page.evaluate(go, nxt); t = nxt
                        if abs(t - st_sorted[k]) < 1e-9:
                            snap(stdir / f"t{st_sorted[k]:07.3f}.png".replace(".", "_", 1)); k += 1
                else:
                    for t in still_times:
                        page.evaluate(go, t); snap(stdir / f"t{t:07.3f}.png".replace(".", "_", 1))
                print("stills →", stdir)
                for e in errs[:5]: print("PAGE ERROR:", e)
                br.close(); srv.shutdown(); return 0
            first = todo[0]
            if mode == "virtual":
                # 有状态动画必须从 0 顺序回放到断点（不截图，很快）
                for i in range(first):
                    page.evaluate(go, times[i])
            done = 0
            for i in range(first, N):
                page.evaluate(go, times[i])
                if not fname(i).exists():
                    tmp = fdir / f".tmp.{ext}"; snap(tmp); tmp.rename(fname(i)); done += 1
                if errs:
                    print("PAGE ERROR:", errs[0], flush=True); errs.clear()
                if i % max(1, int(fps)) == 0:
                    el = time.time() - t_begin
                    print(f"  frame {i}/{N}  ({el:.0f}s)", flush=True)
                if time.time() - t_begin > a.budget and i < N - 1:
                    partial = True; break
            br.close()
        srv.shutdown()
    have = sum(1 for i in range(N) if fname(i).exists())
    if partial or have < N:
        print(f"PARTIAL {have}/{N} 帧已保存在 {fdir}；原命令再运行一次即续渲。", flush=True)
        return 3

    # 编码
    out.parent.mkdir(parents=True, exist_ok=True)
    pattern = str(fdir / f"f%06d.{ext}")
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-framerate", f"{fps}", "-i", pattern]
    if a.audio:
        cmd += ["-i", str(a.audio.resolve()), "-map", "0:v:0", "-map", "1:a:0", "-af", "apad", "-c:a", "aac", "-b:a", "192k"]
    vf = f"scale={a.width}:{a.height}:flags=lanczos" if a.scale != 1 else "null"
    cmd += ["-vf", vf, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", str(a.crf), "-preset", a.preset,
            "-r", f"{fps}", "-frames:v", str(N), "-movflags", "+faststart"]
    if a.audio:
        cmd += ["-t", f"{N / fps:.6f}"]
    cmd += [str(out)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        sys.exit("ffmpeg 失败:\n" + r.stderr)
    if a.transparent:
        mov = out.with_suffix(".mov")
        r = subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-framerate", f"{fps}", "-i", pattern,
                            "-c:v", "prores_ks", "-profile:v", "4444", "-pix_fmt", "yuva444p10le", str(mov)],
                           capture_output=True, text=True)
        print("透明版:", mov if r.returncode == 0 else r.stderr)
    if not a.keep_frames:
        shutil.rmtree(fdir, ignore_errors=True)
    probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames", "-show_entries",
                            "stream=width,height,r_frame_rate,nb_read_frames", "-show_entries", "format=duration",
                            "-of", "json", str(out)], capture_output=True, text=True).stdout
    print("DONE", out, probe.replace("\n", " "))
    return 0


if __name__ == "__main__":
    sys.exit(main())
