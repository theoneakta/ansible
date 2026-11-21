"""Generate ComfyUI workflow 05_nyrahx (UI format) plus an API-format test graph.
Same recipe as gen_dataset.ps1: Lustify + IP-Adapter PLUS FACE (0.85, 0.3-0.9) + her_face.png, no LoRA."""
import json, sys

out_ui, out_api = sys.argv[1], sys.argv[2]

LOOK = ("photo of a beautiful (mature adult woman, 28 years old:1.2), Black woman, African American, "
        "(warm medium-deep brown skin, natural matte skin, even skin tone:1.35), "
        "voluminous shoulder-length dark brown curly hair, soft feminine features, soft round face, gentle warm expression, brown eyes, full plump lips, soft rose lipstick, natural glowing makeup")
BODY = ("slim thick figure, (slim waist, flat toned stomach:1.2), (big natural breasts with natural teardrop shape:1.2), curvy hips, "
        "(round full bubble butt, thick toned thighs:1.1), fit athletic body")
SCENE = ("black lace lingerie, full body, standing, three-quarter view, hand on hip, looking at the camera, "
         "luxury bedroom, soft window light, 85mm photo, sharp focus, detailed skin texture")
NEG = ("(face asymmetry, eyes asymmetry, deformed eyes), (sharp angular face, harsh features, hard jawline, gaunt face:1.2), (oversized hips, flat butt, saggy butt, exaggerated cartoon curves, bbw:1.3), "
       "(fake breasts, breast implants, round augmented breasts:1.3), (fat, chubby, overweight, plump belly, belly rolls, thick waist:1.3), (teen, young-looking, childlike, petite, flat chest, small breasts:1.4), old, wrinkles, "
       "(light skin, pale skin, fair skin, tan skin, olive skin:1.4), (latex, bodysuit, body paint, chocolate, shiny plastic skin, oiled skin:1.4), "
       "cartoon, anime, 3d render, plastic skin, blurry, lowres, bad anatomy, bad hands, extra fingers, extra limbs, watermark, text, logo")
NOTE = ("NYRAHX - make her anywhere\n"
        "- Edit only the green 'Scene' box: outfit, pose, place. Keep the '85mm photo...' ending.\n"
        "- Leave 'Her look' and 'Her body' alone - they keep her the same.\n"
        "- Back views: in 'Her body' change the butt part to\n"
        "  (very round full bubble butt sticking out, high and lifted, thick toned thighs:1.3)\n"
        "  Do NOT use 1.3 for front views - it turns every pose into a rear shot.\n"
        "- Close-up portraits: clear 'Her body' completely.\n"
        "- Seed is random each run. Like one? Set the seed to 'fixed' to keep it.\n"
        "- Face strength = IPAdapter weight 0.85. Lower to 0.7 if poses get stiff; start_at must stay 0.3.\n"
        "- Output: C:\\comfyui\\output\\character\\nyrahx_*.png")

nodes, links = [], []
lid = [0]
def link(src, sslot, dst, dslot, typ):
    lid[0] += 1
    links.append([lid[0], src, sslot, dst, dslot, typ])
    return lid[0]

def node(i, typ, pos, size, inputs, outputs, widgets=None, title=None):
    n = {"id": i, "type": typ, "pos": pos, "size": size, "flags": {}, "order": i, "mode": 0,
         "inputs": inputs, "outputs": outputs, "properties": {"Node name for S&R": typ}}
    if widgets is not None:
        n["widgets_values"] = widgets
    if title:
        n["title"] = title
    nodes.append(n)
    return n

def out(name, typ, slot):
    return {"name": name, "type": typ, "links": [], "slot_index": slot}

def connect(src, sslot, dst, dslot_name, typ, widget=False):
    s = next(n for n in nodes if n["id"] == src)
    d = next(n for n in nodes if n["id"] == dst)
    dslot = next(k for k, inp in enumerate(d["inputs"]) if inp["name"] == dslot_name)
    l = link(src, sslot, dst, dslot, typ)
    s["outputs"][sslot]["links"].append(l)
    d["inputs"][dslot]["link"] = l

def inp(name, typ, widget=False, optional=False):
    x = {"name": name, "type": typ, "link": None}
    if widget:
        x["widget"] = {"name": name}
    if optional:
        x["shape"] = 7
    return x

node(1, "CheckpointLoaderSimple", [0, 0], [320, 100], [],
     [out("MODEL", "MODEL", 0), out("CLIP", "CLIP", 1), out("VAE", "VAE", 2)], ["lustify_v9_zenith_sdxl.safetensors"])
node(2, "IPAdapterUnifiedLoader", [0, 160], [320, 80],
     [inp("model", "MODEL"), inp("ipadapter", "IPADAPTER", optional=True)],
     [out("model", "MODEL", 0), out("ipadapter", "IPADAPTER", 1)], ["PLUS FACE (portraits)"])
node(3, "LoadImage", [0, 300], [320, 360], [], [out("IMAGE", "IMAGE", 0), out("MASK", "MASK", 1)],
     ["her_face.png", "image"], title="Her face (do not change)")
node(4, "IPAdapter", [0, 700], [320, 170],
     [inp("model", "MODEL"), inp("ipadapter", "IPADAPTER"), inp("image", "IMAGE"), inp("attn_mask", "MASK", optional=True)],
     [out("MODEL", "MODEL", 0)], [0.85, 0.3, 0.9, "standard"])
node(5, "PrimitiveStringMultiline", [360, 0], [460, 170], [], [out("STRING", "STRING", 0)], [LOOK], title="Her look (fixed)")
node(6, "PrimitiveStringMultiline", [360, 210], [460, 150], [], [out("STRING", "STRING", 0)], [BODY], title="Her body (see note for back views)")
node(7, "PrimitiveStringMultiline", [360, 400], [460, 170], [], [out("STRING", "STRING", 0)], [SCENE], title="Scene: outfit, pose, place  <- EDIT THIS")
nodes[-1]["color"] = "#232"; nodes[-1]["bgcolor"] = "#353"
node(8, "StringConcatenate", [860, 0], [300, 130], [inp("string_a", "STRING", widget=True), inp("string_b", "STRING", widget=True)],
     [out("STRING", "STRING", 0)], ["", "", ", "])
node(9, "StringConcatenate", [860, 170], [300, 130], [inp("string_a", "STRING", widget=True), inp("string_b", "STRING", widget=True)],
     [out("STRING", "STRING", 0)], ["", "", ", "])
node(10, "CLIPTextEncode", [860, 340], [300, 60], [inp("clip", "CLIP"), inp("text", "STRING", widget=True)],
     [out("CONDITIONING", "CONDITIONING", 0)], [""], title="Positive")
node(11, "CLIPTextEncode", [360, 610], [460, 200], [inp("clip", "CLIP")], [out("CONDITIONING", "CONDITIONING", 0)], [NEG], title="Negative")
node(12, "EmptyLatentImage", [860, 440], [300, 110], [], [out("LATENT", "LATENT", 0)], [832, 1216, 1])
node(13, "KSampler", [1200, 0], [320, 270],
     [inp("model", "MODEL"), inp("positive", "CONDITIONING"), inp("negative", "CONDITIONING"), inp("latent_image", "LATENT")],
     [out("LATENT", "LATENT", 0)], [9100, "randomize", 30, 4.5, "dpmpp_2m_sde", "karras", 1])
node(14, "VAEDecode", [1200, 310], [160, 50], [inp("samples", "LATENT"), inp("vae", "VAE")], [out("IMAGE", "IMAGE", 0)])
node(15, "SaveImage", [1560, 0], [420, 620], [inp("images", "IMAGE")], [], ["character/nyrahx"])
node(16, "Note", [0, 910], [820, 260], [], [], [NOTE])
nodes[-1]["properties"] = {}

for a, b, c, d, t in [(1, 0, 2, "model", "MODEL"), (2, 0, 4, "model", "MODEL"), (2, 1, 4, "ipadapter", "IPADAPTER"),
                      (3, 0, 4, "image", "IMAGE"), (5, 0, 8, "string_a", "STRING"), (6, 0, 8, "string_b", "STRING"),
                      (8, 0, 9, "string_a", "STRING"), (7, 0, 9, "string_b", "STRING"), (9, 0, 10, "text", "STRING"),
                      (1, 1, 10, "clip", "CLIP"), (1, 1, 11, "clip", "CLIP"), (4, 0, 13, "model", "MODEL"),
                      (10, 0, 13, "positive", "CONDITIONING"), (11, 0, 13, "negative", "CONDITIONING"),
                      (12, 0, 13, "latent_image", "LATENT"), (13, 0, 14, "samples", "LATENT"), (1, 2, 14, "vae", "VAE"),
                      (14, 0, 15, "images", "IMAGE")]:
    connect(a, b, c, d, t)

for i, n in enumerate(nodes):
    n["order"] = i
ui = {"last_node_id": 16, "last_link_id": lid[0], "nodes": nodes, "links": links, "groups": [], "config": {}, "extra": {}, "version": 0.4}
json.dump(ui, open(out_ui, "w"), indent=1)

def api_graph(scene, seed, prefix):
    return {
        "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "lustify_v9_zenith_sdxl.safetensors"}},
        "2": {"class_type": "IPAdapterUnifiedLoader", "inputs": {"model": ["1", 0], "preset": "PLUS FACE (portraits)"}},
        "3": {"class_type": "LoadImage", "inputs": {"image": "her_face.png"}},
        "4": {"class_type": "IPAdapter", "inputs": {"model": ["2", 0], "ipadapter": ["2", 1], "image": ["3", 0],
                                                   "weight": 0.85, "start_at": 0.3, "end_at": 0.9, "weight_type": "standard"}},
        "5": {"class_type": "PrimitiveStringMultiline", "inputs": {"value": LOOK}},
        "6": {"class_type": "PrimitiveStringMultiline", "inputs": {"value": BODY}},
        "7": {"class_type": "PrimitiveStringMultiline", "inputs": {"value": scene}},
        "8": {"class_type": "StringConcatenate", "inputs": {"string_a": ["5", 0], "string_b": ["6", 0], "delimiter": ", "}},
        "9": {"class_type": "StringConcatenate", "inputs": {"string_a": ["8", 0], "string_b": ["7", 0], "delimiter": ", "}},
        "10": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["1", 1], "text": ["9", 0]}},
        "11": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["1", 1], "text": NEG}},
        "12": {"class_type": "EmptyLatentImage", "inputs": {"width": 832, "height": 1216, "batch_size": 1}},
        "13": {"class_type": "KSampler", "inputs": {"model": ["4", 0], "positive": ["10", 0], "negative": ["11", 0],
               "latent_image": ["12", 0], "seed": seed, "steps": 30, "cfg": 4.5, "sampler_name": "dpmpp_2m_sde",
               "scheduler": "karras", "denoise": 1}},
        "14": {"class_type": "VAEDecode", "inputs": {"samples": ["13", 0], "vae": ["1", 2]}},
        "15": {"class_type": "SaveImage", "inputs": {"images": ["14", 0], "filename_prefix": prefix}},
    }

json.dump({"prompt": api_graph(SCENE, 9100, "character/wf05_test"), "client_id": "claude-test"}, open(out_api, "w"))
print("nodes", len(nodes), "links", lid[0])

# extra tests: same seed as before, a close-up (no body), a back view (body at 1.3)
BACK = BODY.replace("(round full bubble butt, thick toned thighs:1.1)", "(very round full bubble butt sticking out, high and lifted, thick toned thighs:1.3)")
tests = [
    (BODY, SCENE, 9100, "character/wf05_soft2_front"),
    ("", "white tank top, close-up portrait, head and shoulders, facing the camera, soft smile, plain light grey studio backdrop, soft studio lighting, 85mm photo, sharp focus, detailed skin texture", 9101, "character/wf05_soft2_portrait"),
    # (BACK, "red bikini, full body, standing, back view, seen from behind, looking back over her shoulder, sunny beach, golden hour, 85mm photo, sharp focus, detailed skin texture", 9102, "character/wf05_soft2_back"),
]
batch = []
for body, scene, seed, prefix in tests:
    g = api_graph(scene, seed, prefix)
    if body:
        g["6"]["inputs"]["value"] = body
    else:  # no body text: look + scene only
        g["9"]["inputs"]["string_a"] = ["5", 0]
        del g["6"], g["8"]
    batch.append({"prompt": g, "client_id": "claude-test"})
json.dump(batch, open(out_api.replace(".json", "_batch.json"), "w"))
