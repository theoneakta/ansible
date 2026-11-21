"""Generate ComfyUI workflow 06_nyrahx_video (UI format): Wan 2.2 14B image-to-video with the lightx2v 4-step LoRAs.
Same graph as comfyui/wan_i2v.ps1. Usage: gen06.py <out.json>"""
import json, sys

MOTION = ("the woman smiles at the camera, slowly brushes her hair back with one hand, shifts her weight, "
          "slow natural movement, static camera, realistic")
NEG = ("static image, frozen, blurry, low quality, distorted face, deformed hands, extra fingers, extra limbs, "
       "flicker, watermark, text, subtitles, teen, young-looking, childlike")
NOTE = ("NYRAHX VIDEO - animate one picture of her\n"
        "1. Make the picture first with workflow 05_nyrahx (or pick any picture of her).\n"
        "2. 'Start picture' box: click 'choose file to upload', or drag a picture from the\n"
        "   Queue/Assets panel onto it.\n"
        "3. Green 'Motion' box: describe WHAT SHE DOES, one action per clip. Describe her too\n"
        "   (curly shoulder-length dark brown hair, warm brown skin, outfit) so she doesn't drift.\n"
        "   Words like 'very slowly', 'gradually' slow the motion.\n"
        "4. Click Run. About 3 minutes per clip.\n"
        "- Length 81 = 5 s at 16 fps. Don't go above 81: Wan 2.2 drifts and runs out of memory.\n"
        "- Longer videos: right-click the finished video > save the LAST frame, use it as the\n"
        "  next start picture, and write the next action. (Or ask Claude to chain and join them.)\n"
        "- Width/height must match the picture shape: 480x704 for portrait pictures.\n"
        "- Samplers: 6 steps, switch at step 3. Sampler 1 (high) decides the MOTION: its cfg 3.0 makes\n"
        "  her follow the Motion box. cfg 1.0 = faster but she mostly ignores the prompt; above 4 = harsh colours.\n"
        "- Green box top-left = her video LoRA (noirhx_wan_v1): keeps noirhx's face and skin. Strength 0 for any other woman.\n"
        "- Motion box tips: plain sentences, in order (first ..., then ...), one or two actions per 5 s.\n"
        "  No (word:1.3) weights - Wan ignores them. Put what she must NOT do in the Negative box.\n"
        "  The action must be possible from the start picture (sitting -> stand up first).\n"
        "- Output: C:\\comfyui\\output\\video\\nyrahx_*.mp4")

nodes, links, lid = [], [], [0]

def out(name, typ, slot):
    return {"name": name, "type": typ, "links": [], "slot_index": slot}

def inp(name, typ, widget=False, optional=False):
    x = {"name": name, "type": typ, "link": None}
    if widget: x["widget"] = {"name": name}
    if optional: x["shape"] = 7
    return x

def node(i, typ, pos, size, inputs, outputs, widgets=None, title=None, color=None):
    n = {"id": i, "type": typ, "pos": pos, "size": size, "flags": {}, "order": i, "mode": 0,
         "inputs": inputs, "outputs": outputs, "properties": {"Node name for S&R": typ}}
    if widgets is not None: n["widgets_values"] = widgets
    if title: n["title"] = title
    if color: n["color"], n["bgcolor"] = color
    nodes.append(n)

def connect(src, sslot, dst, dname):
    s = next(n for n in nodes if n["id"] == src); d = next(n for n in nodes if n["id"] == dst)
    k = next(k for k, x in enumerate(d["inputs"]) if x["name"] == dname)
    lid[0] += 1
    typ = s["outputs"][sslot]["type"]
    links.append([lid[0], src, sslot, dst, k, typ])
    s["outputs"][sslot]["links"].append(lid[0]); d["inputs"][k]["link"] = lid[0]

GREEN = ("#232", "#353")
node(1, "UNETLoader", [0, 0], [380, 82], [], [out("MODEL", "MODEL", 0)],
     ["wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors", "default"], title="Wan high noise")
node(2, "UNETLoader", [0, 120], [380, 82], [], [out("MODEL", "MODEL", 0)],
     ["wan2.2_i2v_low_noise_14B_fp8_scaled.safetensors", "default"], title="Wan low noise")
node(3, "LoraLoaderModelOnly", [0, 240], [380, 82], [inp("model", "MODEL")], [out("MODEL", "MODEL", 0)],
     ["wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors", 1.0], title="Speed LoRA high")
node(4, "LoraLoaderModelOnly", [0, 360], [380, 82], [inp("model", "MODEL")], [out("MODEL", "MODEL", 0)],
     ["wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors", 1.0], title="Speed LoRA low")
node(30, "LoraLoaderModelOnly", [0, -120], [380, 82], [inp("model", "MODEL")], [out("MODEL", "MODEL", 0)],
     ["noirhx_wan_v1.safetensors", 1.0], title="Her video LoRA (noirhx) - strength 0 for other women", color=GREEN)
node(5, "ModelSamplingSD3", [0, 480], [380, 58], [inp("model", "MODEL")], [out("MODEL", "MODEL", 0)], [8])
node(6, "ModelSamplingSD3", [0, 570], [380, 58], [inp("model", "MODEL")], [out("MODEL", "MODEL", 0)], [8])
node(7, "CLIPLoader", [0, 660], [380, 106], [], [out("CLIP", "CLIP", 0)],
     ["umt5_xxl_fp8_e4m3fn_scaled.safetensors", "wan", "default"])
node(8, "VAELoader", [0, 800], [380, 58], [], [out("VAE", "VAE", 0)], ["wan_2.1_vae.safetensors"])
node(9, "CLIPTextEncode", [420, 0], [460, 200], [inp("clip", "CLIP")], [out("CONDITIONING", "CONDITIONING", 0)],
     [MOTION], title="Motion: what she does  <- EDIT THIS", color=GREEN)
node(10, "CLIPTextEncode", [420, 240], [460, 130], [inp("clip", "CLIP")], [out("CONDITIONING", "CONDITIONING", 0)],
     [NEG], title="Negative (leave)")
node(11, "LoadImage", [420, 410], [460, 460], [], [out("IMAGE", "IMAGE", 0), out("MASK", "MASK", 1)],
     ["nyrahx_start_front.png", "image"], title="Start picture  <- PICK ONE", color=GREEN)
node(12, "WanImageToVideo", [920, 0], [320, 210],
     [inp("positive", "CONDITIONING"), inp("negative", "CONDITIONING"), inp("vae", "VAE"),
      inp("clip_vision_output", "CLIP_VISION_OUTPUT", optional=True), inp("start_image", "IMAGE", optional=True)],
     [out("positive", "CONDITIONING", 0), out("negative", "CONDITIONING", 1), out("latent", "LATENT", 2)],
     [480, 704, 81, 1], title="Size and length (81 = 5 s)")
node(13, "KSamplerAdvanced", [920, 250], [320, 334],
     [inp("model", "MODEL"), inp("positive", "CONDITIONING"), inp("negative", "CONDITIONING"), inp("latent_image", "LATENT")],
     [out("LATENT", "LATENT", 0)], ["enable", 1234, "randomize", 6, 3.0, "euler", "simple", 0, 3, "enable"], title="Sampler 1 (high)")
node(14, "KSamplerAdvanced", [920, 620], [320, 334],
     [inp("model", "MODEL"), inp("positive", "CONDITIONING"), inp("negative", "CONDITIONING"), inp("latent_image", "LATENT")],
     [out("LATENT", "LATENT", 0)], ["disable", 0, "fixed", 6, 1.0, "euler", "simple", 3, 10000, "disable"], title="Sampler 2 (low)")
node(15, "VAEDecode", [1280, 0], [220, 46], [inp("samples", "LATENT"), inp("vae", "VAE")], [out("IMAGE", "IMAGE", 0)])
node(16, "CreateVideo", [1280, 90], [220, 78], [inp("images", "IMAGE"), inp("audio", "AUDIO", optional=True)],
     [out("VIDEO", "VIDEO", 0)], [16])
node(17, "SaveVideo", [1280, 210], [440, 520], [inp("video", "VIDEO")], [], ["video/nyrahx", "auto", "auto"])
node(18, "Note", [1280, 770], [440, 380], [], [], [NOTE], title="How to use")

for a, b in [(1, 3), (2, 4), (3, 5), (4, 30), (30, 6)]: connect(a, 0, b, "model")
connect(7, 0, 9, "clip"); connect(7, 0, 10, "clip")
connect(9, 0, 12, "positive"); connect(10, 0, 12, "negative"); connect(8, 0, 12, "vae"); connect(11, 0, 12, "start_image")
connect(5, 0, 13, "model"); connect(6, 0, 14, "model")
for k in (13, 14):
    connect(12, 0, k, "positive"); connect(12, 1, k, "negative")
connect(12, 2, 13, "latent_image"); connect(13, 0, 14, "latent_image")
connect(14, 0, 15, "samples"); connect(8, 0, 15, "vae"); connect(15, 0, 16, "images"); connect(16, 0, 17, "video")

wf = {"last_node_id": 30, "last_link_id": lid[0], "nodes": nodes, "links": links, "groups": [], "config": {},
      "extra": {"ds": {"scale": 0.75, "offset": [40, 40]}}, "version": 0.4}
json.dump(wf, open(sys.argv[1], "w"), indent=1)
print("nodes", len(nodes), "links", len(links))
