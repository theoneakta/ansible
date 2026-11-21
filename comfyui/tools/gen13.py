"""Build 13_braidhx.json from 12_braids_txt2img.json (UI format): braidhx with her own picture LoRA
(braidhx_v1 at 0.8) + a light IP-Adapter face lock on her chosen face (braids2_face.png, 0.5) + FaceDetailer.
Usage: gen13.py <12_braids_txt2img.json> <out.json>"""
import json, sys

w = json.load(open(sys.argv[1]))
GREEN = ("#232", "#353")


def find(i):
    return next(n for n in w["nodes"] if n["id"] == i)


def new_link(s, sslot, d, dslot, typ):
    w["last_link_id"] += 1
    lid = w["last_link_id"]
    w["links"].append([lid, s, sslot, d, dslot, typ])
    return lid


lora = find(17)
lora["widgets_values"] = ["braidhx_v1.safetensors", 0.8, 0.8]
lora["title"] = "Her LoRA (braidhx_v1) - 0.8 best, 1.0 harsh, 0.6 drops outfits"
lora["color"], lora["bgcolor"] = GREEN

# IP-Adapter between the LoRA and both samplers (KSampler 13 + FaceDetailer 20)
model_out = lora["outputs"][0]
old = list(model_out["links"])                       # links 17 -> 13 and 17 -> 20
ids = [n["id"] for n in w["nodes"]]
for nid in (2, 3, 4):
    assert nid not in ids, f"node id {nid} already used"
w["nodes"].append({"id": 2, "type": "IPAdapterUnifiedLoader", "pos": [-380, -200], "size": [320, 80], "flags": {}, "order": 0, "mode": 0,
                   "inputs": [{"name": "model", "type": "MODEL", "link": None}, {"name": "ipadapter", "type": "IPADAPTER", "link": None, "shape": 7}],
                   "outputs": [{"name": "model", "type": "MODEL", "links": [], "slot_index": 0}, {"name": "ipadapter", "type": "IPADAPTER", "links": [], "slot_index": 1}],
                   "properties": {"Node name for S&R": "IPAdapterUnifiedLoader"}, "widgets_values": ["PLUS FACE (portraits)"]})
w["nodes"].append({"id": 3, "type": "LoadImage", "pos": [-380, -80], "size": [320, 360], "flags": {}, "order": 0, "mode": 0,
                   "title": "Her face (keeps the face exact)",
                   "inputs": [], "outputs": [{"name": "IMAGE", "type": "IMAGE", "links": [], "slot_index": 0}, {"name": "MASK", "type": "MASK", "links": None}],
                   "properties": {"Node name for S&R": "LoadImage"}, "widgets_values": ["braids2_face.png", "image"]})
w["nodes"].append({"id": 4, "type": "IPAdapter", "pos": [-40, -60], "size": [320, 170], "flags": {}, "order": 0, "mode": 0,
                   "title": "Face lock - weight 0.5 (0 = LoRA only)", "color": GREEN[0], "bgcolor": GREEN[1],
                   "inputs": [{"name": "model", "type": "MODEL", "link": None}, {"name": "ipadapter", "type": "IPADAPTER", "link": None},
                              {"name": "image", "type": "IMAGE", "link": None}, {"name": "attn_mask", "type": "MASK", "link": None, "shape": 7}],
                   "outputs": [{"name": "MODEL", "type": "MODEL", "links": [], "slot_index": 0}],
                   "properties": {"Node name for S&R": "IPAdapter"}, "widgets_values": [0.5, 0.2, 0.9, "standard"]})
n2, n3, n4 = find(2), find(3), find(4)
l = new_link(17, 0, 2, 0, "MODEL"); model_out["links"] = [l]; n2["inputs"][0]["link"] = l
l = new_link(2, 0, 4, 0, "MODEL"); n2["outputs"][0]["links"].append(l); n4["inputs"][0]["link"] = l
l = new_link(2, 1, 4, 1, "IPADAPTER"); n2["outputs"][1]["links"].append(l); n4["inputs"][1]["link"] = l
l = new_link(3, 0, 4, 2, "IMAGE"); n3["outputs"][0]["links"].append(l); n4["inputs"][2]["link"] = l
for link in w["links"]:
    if link[0] in old:                               # re-point the samplers' model input to the IP-Adapter
        link[1], link[2] = 4, 0
        n4["outputs"][0]["links"].append(link[0])

find(5)["widgets_values"] = [
    "photo of braidhx woman, (27 years old adult woman:1.2), African American woman, (very dark skin:1.3), "
    "(two long braids:1.2), gold hoop earrings, flirty smile"]
find(5)["title"] = "Her look (keep 'braidhx woman')"
find(6)["widgets_values"] = ["slim thick figure, slim waist, round butt, full natural breasts, natural proportions"]
find(6)["title"] = "Her body"
find(7)["widgets_values"] = [
    "(fully clothed:1.3), wearing a white ribbed cropped t-shirt and light blue frayed denim cut-off shorts, "
    "(full body, standing, three-quarter view, hand on hip, looking at the camera:1.25), retro 90s apartment, warm light, "
    "85mm photo, sharp focus, detailed skin texture"]
find(7)["title"] = "Scene: outfit, pose, place  <- EDIT THIS"
find(11)["widgets_values"] = [
    "(nude, topless, bare breasts, nipples, naked, bottomless:1.6), "
    "(teen, young-looking, childlike:1.4), (old, middle-aged, wrinkles:1.3), (light skin, pale skin, tan skin:1.4), "
    "(loose hair, straight hair, blonde hair:1.3), (giant breasts, fake breasts, huge butt, exaggerated curves:1.35), "
    "(genitals, spread legs:1.5), (split image, collage, two views, multiple people, holding a camera:1.4), (collar, choker:1.2), (oiled skin, plastic skin:1.3), corn, cartoon, anime, 3d render, "
    "blurry, lowres, bad anatomy, bad hands, extra fingers, (extra legs, three legs, extra limbs, fused legs:1.4), watermark, text"]
find(11)["title"] = "Negative (first group keeps her clothed)"
find(15)["widgets_values"] = ["character/braidhx"]
find(13)["widgets_values"][0:2] = [17500, "randomize"]
find(20)["widgets_values"][3:5] = [17500, "randomize"]
fd = find(20)["widgets_values"]
fd[0], fd[2], fd[5], fd[9] = 1024, 1024, 25, 0.5   # face fixer: bigger redraw + stronger = sharper eyes, lashes, lips
find(20)["title"] = "Face fixer (1024 px, denoise 0.5)"
find(16)["widgets_values"] = [
    "BRAIDHX - her own LoRA (braidhx_v1)\n"
    "- Edit only the green 'Scene' box: outfit, pose, place. Keep the '85mm photo...' ending.\n"
    "- 'Her look' must keep 'braidhx woman' - that word calls her LoRA.\n"
    "- LoRA 0.8 is best. 1.0 = harsh colours; 0.6 = ignores outfits.\n"
    "- Face lock 0.5 pins her face to the chosen picture. 0 = LoRA only (face drifts more),\n"
    "  0.7 = closer face but outfits/poses follow less.\n"
    "- Nude or topless scene: delete the first ( ... ) group in the Negative (nude, topless...).\n"
    "- Lying poses are her weak spot (few in training) - try a few seeds.\n"
    "- Output: C:\\comfyui\\output\\character\\braidhx_*.png"]
w["last_node_id"] = max(w["last_node_id"], 4)
for i, n in enumerate(w["nodes"]):
    n["order"] = i
json.dump(w, open(sys.argv[2], "w"), indent=1)
print("13 nodes", len(w["nodes"]), "links", len(w["links"]))
