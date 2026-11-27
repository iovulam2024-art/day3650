import os, sys, subprocess, glob, json, time
os.environ["PYTORCH_CUDA_ALLOC_CONF"]="expandable_segments:True"
W, H, NF, STEPS, CFG = 544, 960, 97, 30, 5.0
MID = "Wan-AI/Wan2.2-TI2V-5B-Diffusers"
OUT = "/kaggle/working/clips"
STYLE = "hand-painted watercolor animation, Studio Ghibli style, gentle natural motion, smooth, consistent character"
NEG = "static, frozen, still image, morphing, distorted face, extra limbs, flicker, flashing lights, glowing spots, sparkles, light flashes on clothes, glowing body, shimmering clothes, sliding feet, foot skating, feet melting into ground, smeared legs, warping, text, subtitles, watermark, blurry, lowres, jpeg artifacts, overexposed, 3d render, photorealistic"
M = {
"s01": "heavy rain falls steadily, rain ripples spread across puddles, the street lamp shines steadily, the small robot holds the yellow umbrella out toward the road, camera slowly pushes in",
"s02": "raindrops run down the robot's visor, its glowing cyan eyes blink slowly once, water drips from its lid, background stays steady",
"s03": "the little girl gently places the yellow umbrella handle into the robot's small metal hand, she smiles, the robot's eyes brighten, warm sunset light, leaves sway",
"s04": "the bus begins to pull away, the girl waves her hand out of the window, the robot waves back with its tiny arm, dust drifts in the golden light",
"s05": "the old bus drives slowly away into the sunset and gets smaller, the little robot stands still holding its yellow umbrella, clouds drift, grass sways",
"s06": "cherry blossom petals drift down and swirl in the breeze, a petal lands on the robot's lid, branches sway gently, the robot stands alone",
"s07": "a dragonfly hovers near the robot, tree leaves sway, clouds drift slowly, dappled sunlight moves softly across the road",
"s08": "red maple leaves fall and tumble through the air, a gust of wind swirls leaves around the robot's feet, warm light",
"s09": "heavy snow falls quietly, snowflakes drift past the street lamp, snow slowly accumulates on the umbrella, the robot's eyes glow softly",
"s10": "blurred passersby move in the far background, neon signs stay lit, the old robot stands completely still with its faded umbrella, rain falls, slow camera drift",
"s11": "rain streams down, one of the robot's eyes flickers and dims, the small red battery light blinks on and off",
"s12": "heavy rain, the tired robot slowly lowers its yellow umbrella to the ground and its head droops, puddles ripple",
"s13": "the old woman's shoes stand still and planted at the edge of the puddle, raindrops ripple the reflection, the coat hem sways slightly in the wind",
"s14": "the old woman slowly bends down and holds her yellow umbrella over the robot, rain falls around them, she smiles gently",
"s15": "the robot's eyes glow brighter and brighter, raindrops slide down the visor, the reflection of the old woman holding a yellow umbrella",
"s16": "the old woman and the small robot stand still side by side under one yellow umbrella, she tilts the umbrella gently toward the robot, rain falls lightly, puddle ripples, camera slowly rises and pulls back",
}

def ping(msg):
    try: subprocess.run(["curl","-s","-m","30","-d",msg,"https://ntfy.sh/d3650-lam-470e9e57"],capture_output=True)
    except Exception: pass
def push(path, k):
    for _ in range(2):
        r = subprocess.run(["curl","-s","-m","300","-F",f"file=@{path}","https://temp.sh/upload"],capture_output=True,text=True)
        u = r.stdout.strip()
        if u.startswith("http"): ping(f"CLIP {k} {u}"); return
    for _ in range(2):
        r = subprocess.run(["curl","-s","-m","300","-F",f"files[]=@{path}","https://uguu.se/upload"],capture_output=True,text=True)
        try:
            u = json.loads(r.stdout)["files"][0]["url"]
            if u.startswith("http"): ping(f"CLIP {k} {u}"); return
        except Exception: pass
    r = subprocess.run(["curl","-s","-m","300","-T",path,"-H",f"Filename: {k}.mp4","https://ntfy.sh/d3650-lam-470e9e57"],capture_output=True,text=True)
    try:
        u = json.loads(r.stdout)["attachment"]["url"]; ping(f"CLIP {k} {u}"); return
    except Exception: pass
    ping(f"UPLOADFAIL {k}")

def done_keys():
    try:
        r = subprocess.run(["curl","-s","-m","30","https://ntfy.sh/d3650-lam-470e9e57/json?poll=1&since=all"],capture_output=True,text=True)
        ks=set()
        for l in r.stdout.splitlines():
            m=json.loads(l).get("message","")
            if m.startswith("CLIP "): ks.add(m.split()[1])
            elif m.startswith("REDO "): ks.discard(m.split()[1])
        return ks | set(os.environ.get("SKIP","s13,s14,s15,s16").split(","))
    except Exception: return set(os.environ.get("SKIP","s13,s14,s15,s16").split(","))

def find_imgs():
    fs = glob.glob("/kaggle/input/**/s??.jpg", recursive=True)
    if not fs:
        for z in glob.glob("/kaggle/input/**/*.zip", recursive=True):
            subprocess.run(f"mkdir -p /kaggle/tmp/kf && unzip -oq {z} -d /kaggle/tmp/kf", shell=True)
        fs = glob.glob("/kaggle/tmp/kf/**/s??.jpg", recursive=True)
    return {os.path.basename(f)[:3]: f for f in fs}

def encode():
    import torch
    from transformers import AutoTokenizer, UMT5EncoderModel
    tok = AutoTokenizer.from_pretrained(MID, subfolder="tokenizer")
    te = UMT5EncoderModel.from_pretrained(MID, subfolder="text_encoder", torch_dtype=torch.bfloat16, low_cpu_mem_usage=True, device_map={"": "cuda:0"})
    def enc(t):
        ids = tok([t], padding="max_length", max_length=512, truncation=True, add_special_tokens=True, return_attention_mask=True, return_tensors="pt")
        with torch.no_grad():
            e = te(ids.input_ids.to("cuda:0"), ids.attention_mask.to("cuda:0")).last_hidden_state
        n = int(ids.attention_mask.sum())
        e = e[0, :n]
        e = torch.cat([e, e.new_zeros(512 - n, e.size(1))]).unsqueeze(0)
        return e.float().cpu()
    d = {k: enc(f"{v}, {STYLE}") for k, v in M.items()}
    d["__neg"] = enc(NEG)
    torch.save(d, "/kaggle/tmp/emb.pt"); print("encoded", flush=True)

OFF = False
def work(gpu, keys):
    import torch, numpy as np
    from diffusers import WanImageToVideoPipeline, AutoencoderKLWan
    from diffusers.utils import load_image, export_to_video
    emb = torch.load("/kaggle/tmp/emb.pt")
    imgs = find_imgs()
    dev = f"cuda:{gpu}"
    def load(dt):
        vae = AutoencoderKLWan.from_pretrained(MID, subfolder="vae", torch_dtype=torch.bfloat16)
        from diffusers import WanTransformer3DModel
        tr = WanTransformer3DModel.from_pretrained(MID, subfolder="transformer", torch_dtype=dt, low_cpu_mem_usage=True, device_map={"": "cpu" if OFF else dev})
        p = WanImageToVideoPipeline.from_pretrained(MID, vae=vae, transformer=tr, text_encoder=None, tokenizer=None, torch_dtype=dt)
        if OFF: p.enable_model_cpu_offload(gpu_id=gpu)
        else: p.to(dev)
        try: p.vae.enable_tiling()
        except Exception as e: print("no tiling", e)
        return p, dt
    global OFF
    OFF = False
    pipe, dt = load(torch.float16)
    for k in keys:
        if os.path.exists(f"{OUT}/{k}.mp4") or (not os.environ.get("ONLY") and k in done_keys()): continue
        t0 = time.time()
        img = load_image(imgs[k]).resize((W, H))
        for attempt in range(3):
            g = torch.Generator(dev).manual_seed(int(os.environ.get("SEED","42")) + attempt)
            try:
              fr = pipe(image=img, prompt_embeds=emb[k].to(dev, dt), negative_prompt_embeds=emb["__neg"].to(dev, dt),
                      height=H, width=W, num_frames=NF, num_inference_steps=STEPS, guidance_scale=CFG,
                      generator=g, output_type="np").frames[0]
            except torch.OutOfMemoryError:
              print(k, "OOM -> cpu offload", flush=True)
              del pipe; import gc; gc.collect(); torch.cuda.empty_cache(); OFF = True; pipe, dt = load(dt); continue
            bad = (not np.isfinite(fr).all()) or fr.mean() < 0.02
            if not bad: break
            print(k, "NaN/black under", dt, "-> reload bf16", flush=True)
            del pipe; torch.cuda.empty_cache(); pipe, dt = load(torch.bfloat16)
        export_to_video(list(fr), f"{OUT}/{k}.mp4", fps=24)
        print(k, "done", round(time.time() - t0), "s", dt, flush=True)
        push(f"{OUT}/{k}.mp4", k)

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "enc": encode(); sys.exit()
    if len(sys.argv) > 1:
        g, n = int(sys.argv[1]), int(sys.argv[2]); ks = [k for k in sorted(M, reverse=os.environ.get("REV")=="1") if (k in os.environ["ONLY"].split(",") if os.environ.get("ONLY") else k not in done_keys())][g::n]; work(g, ks); sys.exit()
    subprocess.run("pip install -q -U diffusers transformers accelerate ftfy imageio imageio-ffmpeg", shell=True)
    os.makedirs(OUT, exist_ok=True); os.makedirs("/kaggle/tmp", exist_ok=True)
    print("imgs", sorted(find_imgs()), flush=True)
    import torch
    NG = max(1, torch.cuda.device_count()); print("gpus", NG, flush=True); ping(f"START gpus={NG}")
    me = os.path.abspath(__file__); print("me", me, flush=True)
    subprocess.run([sys.executable, me, "enc"], check=True)
    ps = [subprocess.Popen([sys.executable, me, str(i), str(NG)]) for i in range(NG)]
    [p.wait() for p in ps]
    subprocess.run(f"cd /kaggle/working && zip -qr clips.zip clips && ls -la clips", shell=True)
    print("done", flush=True); ping("ALLDONE")
