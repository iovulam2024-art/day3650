import os, subprocess, sys, json
subprocess.run("pip install -q -U diffusers transformers accelerate", shell=True)
STYLE="masterpiece, best quality, watercolor painting, studio ghibli style, hand-painted background, soft painterly light, film grain, cinematic composition, vertical"
ROBOT="small cute robot made from an old white rice cooker, round body, two big round glowing cyan eyes on a dark visor, short stubby legs, tiny arms"
NEG="lowres, bad anatomy, text, watermark, signature, logo, blurry, jpeg artifacts, deformed, extra limbs, nsfw, photo, 3d render"
SH=[
("s01",f"{ROBOT}, rusty and covered in moss, standing alone at a rural bus stop at night in heavy rain, holding a yellow umbrella out toward the empty road, street lamp glow, wet reflections, cold blue palette"),
("s02",f"close-up of {ROBOT}, rusty, moss on head, raindrops running down, glowing cyan eyes, night rain, blue tones"),
("s03",f"warm golden sunset, a little girl with short black hair in a red dress handing a yellow umbrella to a shiny new {ROBOT}, at a countryside bus stop, warm orange palette"),
("s04",f"a little girl with short black hair in a red dress waving from the window of an old green bus, a shiny {ROBOT} holding a yellow umbrella waving back, golden sunset"),
("s05",f"an old green bus driving away down a country road into the sunset, tiny {ROBOT} standing alone at the bus stop holding a yellow umbrella, long shadows, wide shot"),
("s06",f"spring, cherry blossom petals falling, {ROBOT} standing at a bus stop holding a yellow umbrella, pink petals on its head, soft pastel light"),
("s07",f"summer, lush green trees, bright sunlight, cumulonimbus clouds, {ROBOT} standing at a bus stop holding a yellow umbrella, children running past on the road"),
("s08",f"autumn, red maple leaves piled around {ROBOT} standing at a bus stop holding a yellow umbrella, golden afternoon light"),
("s09",f"winter, heavy snow covering {ROBOT} standing at a bus stop, snow piled on its yellow umbrella, quiet blue dusk, falling snowflakes"),
("s10",f"years later, modern town with tall buildings and neon signs, a new digital bus stop sign, old rusty {ROBOT} with moss still standing there holding a faded yellow umbrella, people with phones walking past, dusk"),
("s11",f"night rain, close-up of rusty {ROBOT}, one eye flickering dim, small red low-battery light blinking on its chest, sad mood, blue palette"),
("s12",f"night rain, rusty {ROBOT} slowly lowering its faded yellow umbrella, head drooping, at a lonely bus stop, street lamp, melancholic"),
("s13","close-up of an old woman's worn brown leather shoes stopping in a rain puddle at night, reflections of street lamp, ripples, watercolor"),
("s14",f"night rain, a kind white-haired old woman in a beige coat holding a yellow umbrella over a rusty {ROBOT} at a bus stop, gentle smile, side view, warm lamp light"),
("s15",f"extreme close-up of rusty {ROBOT} eyes glowing bright cyan again, reflection of an old woman and a yellow umbrella in its visor, raindrops"),
("s16",f"wide shot, night rain, an old woman and a small {ROBOT} standing together under one yellow umbrella at a glowing bus stop, warm light in cold blue night, peaceful"),
]
def work(gpu, items):
    import torch
    from diffusers import StableDiffusionXLPipeline, EulerAncestralDiscreteScheduler
    p=StableDiffusionXLPipeline.from_pretrained("cagliostrolab/animagine-xl-4.0",torch_dtype=torch.float16,use_safetensors=True).to(f"cuda:{gpu}")
    p.scheduler=EulerAncestralDiscreteScheduler.from_config(p.scheduler.config)
    p.enable_vae_slicing()
    os.makedirs("/kaggle/working/kf",exist_ok=True)
    for sid,pr in items:
        for seed in (11,22,33):
            g=torch.Generator(f"cuda:{gpu}").manual_seed(seed)
            im=p(prompt=f"{pr}, {STYLE}",negative_prompt=NEG,width=832,height=1216,num_inference_steps=28,guidance_scale=5.5,generator=g).images[0]
            im.save(f"/kaggle/working/kf/{sid}_{seed}.jpg",quality=92); print(sid,seed,flush=True)
if len(sys.argv)>1:
    g=int(sys.argv[1]); n=int(sys.argv[2]); work(g, SH[g::n]); sys.exit()
import torch
NG=max(1,torch.cuda.device_count())
ps=[subprocess.Popen([sys.executable,__file__,str(i),str(NG)]) for i in range(NG)]
[p.wait() for p in ps]
subprocess.run("cd /kaggle/working && zip -qr kf.zip kf && curl -s -F file=@kf.zip https://tmpfiles.org/api/v1/upload",shell=True)
print("done")
