"""Build 10_front_to_back (UI format) from 06_nyrahx_video.json: Wan 2.2 first-and-last-frame video.
Front picture = first frame, back picture = last frame; Wan animates the turn in between.
Usage: gen10.py <06_nyrahx_video.json> <out.json>"""
import json, sys

w = json.load(open(sys.argv[1]))
GREEN = ("#232", "#353")


def find(i):
    return next(n for n in w["nodes"] if n["id"] == i)


def inp(name, typ, optional=False):
    x = {"name": name, "type": typ, "link": None}
    if optional:
        x["shape"] = 7
    return x


def connect(src, sslot, dst, dname):
    s, d = find(src), find(dst)
    k = next(k for k, x in enumerate(d["inputs"]) if x["name"] == dname)
    w["last_link_id"] += 1
    lid = w["last_link_id"]
    w["links"].append([lid, src, sslot, dst, k, s["outputs"][sslot]["type"]])
    s["outputs"][sslot]["links"].append(lid)
    d["inputs"][k]["link"] = lid


# node 12: WanImageToVideo -> WanFirstLastFrameToVideo (same links for positive/negative/vae/start_image)
n12 = find(12)
old_inputs = {x["name"]: x["link"] for x in n12["inputs"]}
n12["type"] = "WanFirstLastFrameToVideo"
n12["properties"]["Node name for S&R"] = "WanFirstLastFrameToVideo"
n12["inputs"] = [inp("positive", "CONDITIONING"), inp("negative", "CONDITIONING"), inp("vae", "VAE"),
                 inp("clip_vision_start_image", "CLIP_VISION_OUTPUT", True), inp("clip_vision_end_image", "CLIP_VISION_OUTPUT", True),
                 inp("start_image", "IMAGE", True), inp("end_image", "IMAGE", True)]
for k, x in enumerate(n12["inputs"]):
    lid = old_inputs.get(x["name"])
    if lid:
        x["link"] = lid
        next(l for l in w["links"] if l[0] == lid)[4] = k
n12["title"] = "Size and length (81 = 5 s)"

find(11)["title"] = "FRONT picture (first frame)  <- PICK"
find(11)["widgets_values"] = ["noirhx_front.png", "image"]
w["nodes"].append({"id": 19, "type": "LoadImage", "pos": [420, 900], "size": [460, 460], "flags": {}, "order": 0, "mode": 0,
                   "title": "BACK picture (last frame)  <- PICK", "color": GREEN[0], "bgcolor": GREEN[1],
                   "inputs": [], "outputs": [{"name": "IMAGE", "type": "IMAGE", "links": [], "slot_index": 0},
                                             {"name": "MASK", "type": "MASK", "links": [], "slot_index": 1}],
                   "properties": {"Node name for S&R": "LoadImage"}, "widgets_values": ["noirhx_back.png", "image"]})
connect(19, 0, 12, "end_image")

find(9)["widgets_values"] = [
    "a beautiful adult Black woman with long sleek straight black hair and deep dark brown skin, wearing a white crop "
    "tank top and blue jeans, she very slowly turns around in place until her back faces the camera, showing her back, "
    "smooth continuous turn, same room, static camera, realistic"]
find(9)["title"] = "Motion: the turn  <- EDIT THIS"
find(17)["widgets_values"][0] = "video/turn"
find(18)["widgets_values"] = [
    "FRONT TO BACK - she turns around\n"
    "1. FRONT picture box: the first frame. BACK picture box: how she must look at the end.\n"
    "2. The two pictures must match: same woman, same outfit, same room, same light,\n"
    "   same distance. Easiest: make both in workflow 08 with the SAME seed and the same\n"
    "   Scene text, only 'facing the camera' -> 'back view, seen from behind'.\n"
    "   Different rooms or outfits = she morphs instead of turning.\n"
    "3. Green Motion box: describe her and the turn ('very slowly turns around...').\n"
    "4. Run (about 2 minutes). Output: C:\\comfyui\\output\\video\\turn_*.mp4\n"
    "- Both pictures portrait (480x704 shape). Plain sentences, no (word:1.3) weights.\n"
    "- To go on after the turn: load the turn video into workflow 09."]
w["last_node_id"] = max(w["last_node_id"], 19)
for i, n in enumerate(w["nodes"]):
    n["order"] = i
json.dump(w, open(sys.argv[2], "w"), indent=1)
print("nodes", len(w["nodes"]), "links", len(w["links"]))
