"""Build the LoRA picture workflows from 05_nyrahx.json (UI format).
07_nyrahx_lora: workflow 05 + a 'Load LoRA' node (nyrahx_v2 at 0.6) between the checkpoint and the rest.
08_noirhx_lora: Lustify + noirhx_v1 at 0.8, no face reference (noirhx is a trained look, not her_face.png).
Usage: gen07.py <05_nyrahx.json> <out_dir>"""
import json, sys, copy

src, out_dir = sys.argv[1], sys.argv[2]
base = json.load(open(src))
GREEN = ("#232", "#353")


def find(w, i):
    return next(n for n in w["nodes"] if n["id"] == i)


def relink(w, link_id, new_src, new_slot):
    """Point an existing link at a new source node/slot."""
    l = next(l for l in w["links"] if l[0] == link_id)
    old = find(w, l[1])
    old["outputs"][l[2]]["links"].remove(link_id)
    l[1], l[2] = new_src, new_slot
    find(w, new_src)["outputs"][new_slot]["links"].append(link_id)


def add_link(w, s, sslot, d, dname, typ):
    w["last_link_id"] += 1
    lid = w["last_link_id"]
    dn = find(w, d)
    dslot = next(k for k, x in enumerate(dn["inputs"]) if x["name"] == dname)
    w["links"].append([lid, s, sslot, d, dslot, typ])
    find(w, s)["outputs"][sslot]["links"].append(lid)
    dn["inputs"][dslot]["link"] = lid


def with_lora(w, lora, strength):
    """Insert LoraLoader 17: checkpoint MODEL/CLIP -> LoRA -> everything that used them."""
    lora_node = {"id": 17, "type": "LoraLoader", "pos": [0, -200], "size": [320, 130], "flags": {}, "order": 0,
                 "mode": 0, "title": "LoRA (which woman, strength)  <- PICK",
                 "color": GREEN[0], "bgcolor": GREEN[1],
                 "inputs": [{"name": "model", "type": "MODEL", "link": None},
                            {"name": "clip", "type": "CLIP", "link": None}],
                 "outputs": [{"name": "MODEL", "type": "MODEL", "links": [], "slot_index": 0},
                             {"name": "CLIP", "type": "CLIP", "links": [], "slot_index": 1}],
                 "properties": {"Node name for S&R": "LoraLoader"},
                 "widgets_values": [lora, strength, strength]}
    w["nodes"].insert(0, lora_node)
    w["last_node_id"] = max(w["last_node_id"], 17)
    ck = find(w, 1)
    for slot in (0, 1):  # MODEL, CLIP
        for lid in list(ck["outputs"][slot]["links"]):
            relink(w, lid, 17, slot)
    add_link(w, 1, 0, 17, "model", "MODEL")
    add_link(w, 1, 1, 17, "clip", "CLIP")
    for i, n in enumerate(w["nodes"]):
        n["order"] = i
    return w


# ---- 07: nyrahx = workflow 05 + nyrahx_v2 0.6
w7 = with_lora(copy.deepcopy(base), "nyrahx_v2.safetensors", 0.6)
note = find(w7, 16)
note["widgets_values"][0] = note["widgets_values"][0].replace(
    "NYRAHX - make her anywhere\n",
    "NYRAHX + LoRA - start pictures for videos\n"
    "- Same as 05, plus the green LoRA box at the top (nyrahx_v2, 0.6). 0.5-0.7 is the good range.\n"
    "- For video (workflow 06): use a portrait picture, outfit fully visible.\n")
find(w7, 15)["widgets_values"] = ["character/nyrahx_lora"]
json.dump(w7, open(f"{out_dir}/07_nyrahx_lora.json", "w"), indent=1)

# ---- 08: noirhx = Lustify + noirhx_v1 0.8, no IPAdapter face
w8 = with_lora(copy.deepcopy(base), "noirhx_v1.safetensors", 0.8)
# KSampler takes the LoRA model directly; drop the IPAdapter nodes (2, 3, 4)
ks = find(w8, 13)
mlink = ks["inputs"][0]["link"]
relink(w8, mlink, 17, 0)
drop = {2, 3, 4}
dead = {l[0] for l in w8["links"] if l[1] in drop or l[3] in drop}
w8["links"] = [l for l in w8["links"] if l[0] not in dead]
w8["nodes"] = [n for n in w8["nodes"] if n["id"] not in drop]
for n in w8["nodes"]:
    for o in n.get("outputs", []):
        o["links"] = [x for x in o["links"] if x not in dead]
find(w8, 17)["widgets_values"] = ["noirhx_v3.safetensors", 0.6, 0.6]
find(w8, 5)["widgets_values"] = [
    "photo of noirhx woman, (beautiful young adult woman, 28 years old:1.15), Black woman, (deep dark brown skin:1.25), long sleek straight jet black hair"]
find(w8, 5)["title"] = "Her look (keep 'noirhx woman')"
find(w8, 6)["widgets_values"] = [
    "curvy slim thick figure, full natural breasts, slim waist, round firm butt sticking out, natural proportions"]
find(w8, 7)["widgets_values"] = [
    "wearing a pink lace lingerie set, (lying on her stomach on her bed, propped up on her elbows, looking up at the camera:1.3), cleavage, legs bent up behind her, "
    "white bed sheets, luxury bedroom, soft window light, 85mm photo, sharp focus, detailed skin texture"]
find(w8, 11)["widgets_values"] = [
    "(old, middle-aged, wrinkles, aged skin:1.3), (blonde hair, highlights, brown hair:1.3), (skinny, muscular, bony:1.2), "
    "(oiled skin, shiny oily skin:1.35), (choker, necklace:1.3), (curly hair, short hair:1.3), "
    "(giant breasts, exaggerated curves, oversized butt, very wide hips, huge thighs:1.35), "
    + find(w8, 11)["widgets_values"][0].replace("(light skin,", "(curly hair, light skin,")]
find(w8, 15)["widgets_values"] = ["character/noirhx"]
find(w8, 16)["widgets_values"] = [
    "NOIRHX - the long-black-hair woman (LoRA noirhx_v3: her original look, 62 pictures, 40 poses)\n"
    "- Edit only the green 'Scene' box: outfit, pose, place. Keep the '85mm photo...' ending.\n"
    "- Keep 'noirhx woman' in 'Her look' - that word switches the LoRA on.\n"
    "- LoRA strength 0.6 (green box at the top). 0.8 makes her look older and harsher.\n"
    "- The FaceDetailer box (right) redraws her face at full size - keeps faces clean in\n"
    "  full-body shots. Leave it on. Its denoise 0.45: lower = closer to the first face.\n"
    "- Outfit colours drift a little with the LoRA: say the colour twice, e.g. 'pink lace bra, pink panties'.\n"
    "- Back views: say 'long sleek straight black hair' in the Scene too.\n"
    "- Poses: put the pose in brackets with a weight so it wins, e.g.\n"
    "  (lying on her stomach on her bed, propped up on her elbows, looking up at the camera:1.3)\n"
    "  and add what she must NOT do to the Negative, e.g. (standing:1.3), (topless, nude:1.4).\n"
    "- For video (workflow 06): portrait picture, outfit fully visible.\n"
    "- Output: C:\\comfyui\\output\\character\\noirhx_*.png"]
# FaceDetailer (Impact Pack): VAEDecode 14 -> FaceDetailer 20 -> SaveImage 15; face finder 18
w8["nodes"].append({"id": 18, "type": "UltralyticsDetectorProvider", "pos": [1200, 420], "size": [320, 80], "flags": {},
                    "order": 0, "mode": 0, "inputs": [],
                    "outputs": [{"name": "BBOX_DETECTOR", "type": "BBOX_DETECTOR", "links": [], "slot_index": 0},
                                {"name": "SEGM_DETECTOR", "type": "SEGM_DETECTOR", "links": [], "slot_index": 1}],
                    "properties": {"Node name for S&R": "UltralyticsDetectorProvider"},
                    "widgets_values": ["bbox/face_yolov8m.pt"], "title": "Face finder"})
fd_inputs = [("image", "IMAGE"), ("model", "MODEL"), ("clip", "CLIP"), ("vae", "VAE"), ("positive", "CONDITIONING"),
             ("negative", "CONDITIONING"), ("bbox_detector", "BBOX_DETECTOR"), ("sam_model_opt", "SAM_MODEL"),
             ("segm_detector_opt", "SEGM_DETECTOR"), ("detailer_hook", "DETAILER_HOOK"), ("scheduler_func_opt", "SCHEDULER_FUNC")]
w8["nodes"].append({"id": 20, "type": "FaceDetailer", "pos": [1560, 660], "size": [420, 900], "flags": {}, "order": 0, "mode": 0,
                    "title": "FaceDetailer (fixes faces)", "color": GREEN[0], "bgcolor": GREEN[1],
                    "inputs": [{"name": n, "type": t, "link": None} | ({"shape": 7} if n.endswith(("_opt", "_hook")) else {})
                               for n, t in fd_inputs],
                    "outputs": [{"name": "image", "type": "IMAGE", "links": [], "slot_index": 0},
                                {"name": "cropped_refined", "type": "IMAGE", "links": [], "slot_index": 1},
                                {"name": "cropped_enhanced_alpha", "type": "IMAGE", "links": [], "slot_index": 2},
                                {"name": "mask", "type": "MASK", "links": [], "slot_index": 3},
                                {"name": "detailer_pipe", "type": "DETAILER_PIPE", "links": [], "slot_index": 4},
                                {"name": "cnet_images", "type": "IMAGE", "links": [], "slot_index": 5}],
                    "properties": {"Node name for S&R": "FaceDetailer"},
                    # same order as the node's inputs; 'randomize' is the seed's control widget
                    "widgets_values": [768, True, 1024, 9300, "randomize", 20, 4.5, "dpmpp_2m_sde", "karras", 0.45, 5, True, True,
                                       0.5, 10, 3.0, "center-1", 0, 0.93, 0, 0.7, "False", 10, "", 1, False, 20, False, False]})
save = find(w8, 15)
relink(w8, save["inputs"][0]["link"], 20, 0)
for s, sslot, d, dname, typ in [(14, 0, 20, "image", "IMAGE"), (17, 0, 20, "model", "MODEL"), (17, 1, 20, "clip", "CLIP"),
                                (1, 2, 20, "vae", "VAE"), (10, 0, 20, "positive", "CONDITIONING"),
                                (11, 0, 20, "negative", "CONDITIONING"), (18, 0, 20, "bbox_detector", "BBOX_DETECTOR")]:
    add_link(w8, s, sslot, d, dname, typ)
save["pos"] = [2020, 0]
w8["last_node_id"] = 20
for i, n in enumerate(w8["nodes"]):
    n["order"] = i
json.dump(w8, open(f"{out_dir}/08_noirhx_lora.json", "w"), indent=1)
print("07 nodes", len(w7["nodes"]), "links", len(w7["links"]), "| 08 nodes", len(w8["nodes"]), "links", len(w8["links"]))
