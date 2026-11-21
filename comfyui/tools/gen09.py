"""Build 09_continue_video (UI format) from 06_nyrahx_video.json:
Load Video -> its LAST frame is the start picture -> Wan 2.2 makes the next 5 s ->
saves old video + new part joined as one longer video (run again on that file to keep extending).
Usage: gen09.py <06_nyrahx_video.json> <out.json>"""
import json, sys

w = json.load(open(sys.argv[1]))
GREEN = ("#232", "#353")


def find(i):
    return next(n for n in w["nodes"] if n["id"] == i)


def out(name, typ, slot):
    return {"name": name, "type": typ, "links": [], "slot_index": slot}


def inp(name, typ):
    return {"name": name, "type": typ, "link": None}


def drop_link(lid):
    l = next(l for l in w["links"] if l[0] == lid)
    find(l[1])["outputs"][l[2]]["links"].remove(lid)
    find(l[3])["inputs"][l[4]]["link"] = None
    w["links"].remove(l)


def connect(src, sslot, dst, dname):
    s, d = find(src), find(dst)
    k = next(k for k, x in enumerate(d["inputs"]) if x["name"] == dname)
    if d["inputs"][k]["link"] is not None:
        drop_link(d["inputs"][k]["link"])
    w["last_link_id"] += 1
    lid = w["last_link_id"]
    w["links"].append([lid, src, sslot, dst, k, s["outputs"][sslot]["type"]])
    s["outputs"][sslot]["links"].append(lid)
    d["inputs"][k]["link"] = lid


def node(i, typ, pos, size, inputs, outputs, widgets=None, title=None, color=None):
    n = {"id": i, "type": typ, "pos": pos, "size": size, "flags": {}, "order": 0, "mode": 0,
         "inputs": inputs, "outputs": outputs, "properties": {"Node name for S&R": typ}}
    if widgets is not None:
        n["widgets_values"] = widgets
    if title:
        n["title"] = title
    if color:
        n["color"], n["bgcolor"] = color
    w["nodes"].append(n)


# Start picture box -> Load Video
drop_link(find(11)["outputs"][0]["links"][0])
w["nodes"].remove(find(11))
node(11, "LoadVideo", [420, 410], [460, 460], [], [out("VIDEO", "VIDEO", 0)],
     ["noirstrip_v2_full.mp4"], title="Video to continue  <- PICK ONE", color=GREEN)
node(19, "GetVideoComponents", [420, 900], [220, 120], [inp("video", "VIDEO")],
     [out("images", "IMAGE", 0), out("audio", "AUDIO", 1), out("fps", "FLOAT", 2)])
node(20, "ImageFromBatch", [660, 900], [220, 82], [inp("image", "IMAGE")], [out("IMAGE", "IMAGE", 0)],
     [-1, 1], title="Its last frame (-1)")
# new frames minus the first one (it repeats the old last frame), joined after the old video
node(21, "ImageFromBatch", [1280, 900], [220, 82], [inp("image", "IMAGE")], [out("IMAGE", "IMAGE", 0)],
     [1, 4096], title="New part (skip repeated frame)")
node(22, "ImageBatch", [1520, 900], [220, 46], [inp("image1", "IMAGE"), inp("image2", "IMAGE")],
     [out("IMAGE", "IMAGE", 0)], title="Old + new")
connect(11, 0, 19, "video")
connect(19, 0, 20, "image")
connect(20, 0, 12, "start_image")
connect(15, 0, 21, "image")
connect(19, 0, 22, "image1")
connect(21, 0, 22, "image2")
connect(22, 0, 16, "images")

find(9)["widgets_values"] = [
    "a beautiful adult Black woman with long sleek straight black hair and deep dark brown skin, "
    "wearing a black lace bra and black lace panties, she very slowly turns around, "
    "slow natural movement, she keeps smiling at the camera, same room, static camera, realistic"]
find(9)["title"] = "Next 5 s: what she does next  <- EDIT THIS"
find(17)["widgets_values"][0] = "video/continued"
find(18)["widgets_values"] = [
    "CONTINUE A VIDEO - adds the next 5 seconds\n"
    "1. 'Video to continue' box: click 'choose file to upload' and pick the video\n"
    "   (C:\\comfyui\\output\\video\\...). Its LAST frame becomes the start picture.\n"
    "2. Green 'Next 5 s' box: what she does NEXT - one action. Describe her and what she\n"
    "   is wearing at that moment (hair, skin, outfit) so she and her skin colour don't drift.\n"
    "3. Run (about 2 minutes). Output: C:\\comfyui\\output\\video\\continued_*.mp4 =\n"
    "   the old video + the new 5 s, joined.\n"
    "4. Want more? Upload THAT new continued_ file into the box and Run again.\n"
    "- Width/height must match the video: 480x704 for videos from 06/09.\n"
    "- Plain sentences only - (word:1.3) weights don't work for video.\n"
    "- Leave the samplers as they are."]
find(18)["title"] = "How to use"
w["last_node_id"] = max(w["last_node_id"], 22)
for i, n in enumerate(w["nodes"]):
    n["order"] = i
json.dump(w, open(sys.argv[2], "w"), indent=1)
print("nodes", len(w["nodes"]), "links", len(w["links"]))
