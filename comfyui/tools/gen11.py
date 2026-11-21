"""Build 11_reframe_last_frame.json from 08_noirhx_lora.json (UI format).
Video -> last frame -> crop box (zoom) -> 832x1216 -> light img2img with Lustify + noirhx_v3 -> FaceDetailer -> picture.
The picture is a sharp, closer start picture for workflow 06 (same pose, room and light).
Usage: gen11.py <08_noirhx_lora.json> <out.json>"""
import json, sys

w = json.load(open(sys.argv[1]))
GREEN = ("#232", "#353")


def find(i):
    return next(n for n in w["nodes"] if n["id"] == i)


def out(name, typ, slot):
    return {"name": name, "type": typ, "links": [], "slot_index": slot}


def inp(name, typ):
    return {"name": name, "type": typ, "link": None}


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


def connect(s, sslot, d, dname):
    w["last_link_id"] += 1
    lid = w["last_link_id"]
    dn = find(d)
    k = next(k for k, x in enumerate(dn["inputs"]) if x["name"] == dname)
    w["links"].append([lid, s, sslot, d, k, find(s)["outputs"][sslot]["type"]])
    find(s)["outputs"][sslot]["links"].append(lid)
    dn["inputs"][k]["link"] = lid


# drop the empty latent (12): the sampler starts from the cropped frame instead
dead = {l[0] for l in w["links"] if 12 in (l[1], l[3])}
w["links"] = [l for l in w["links"] if l[0] not in dead]
w["nodes"] = [n for n in w["nodes"] if n["id"] != 12]
for n in w["nodes"]:
    for i in n.get("inputs", []):
        if i.get("link") in dead:
            i["link"] = None

node(21, "LoadVideo", [-460, 0], [420, 460], [], [out("VIDEO", "VIDEO", 0)],
     ["continued_00011_.mp4"], title="Video to reframe  <- PICK ONE", color=GREEN)
node(22, "GetVideoComponents", [-460, 500], [220, 120], [inp("video", "VIDEO")],
     [out("images", "IMAGE", 0), out("audio", "AUDIO", 1), out("fps", "FLOAT", 2)])
node(23, "ImageFromBatch", [-220, 500], [220, 82], [inp("image", "IMAGE")], [out("IMAGE", "IMAGE", 0)],
     [-1, 1], title="Its last frame (-1)")
node(24, "ImageCropV2", [-460, 660], [420, 600], [inp("image", "IMAGE")], [out("IMAGE", "IMAGE", 0)],
     [{"x": 0, "y": 176, "width": 480, "height": 352}],
     title="Zoom: drag the box around her  <- EDIT", color=GREEN)
node(25, "ImageScale", [-460, 1300], [320, 130], [inp("image", "IMAGE")], [out("IMAGE", "IMAGE", 0)],
     ["lanczos", 832, 1216, "center"], title="To 832x1216 (portrait)")
node(26, "VAEEncode", [-120, 1300], [220, 46], [inp("pixels", "IMAGE"), inp("vae", "VAE")],
     [out("LATENT", "LATENT", 0)])
connect(21, 0, 22, "video")
connect(22, 0, 23, "image")
connect(23, 0, 24, "image")
connect(24, 0, 25, "image")
connect(25, 0, 26, "pixels")
connect(1, 2, 26, "vae")
connect(26, 0, 13, "latent_image")

ks = find(13)
ks["widgets_values"][6] = 0.45          # denoise: keep pose/room/light, redraw detail
ks["title"] = "Redraw (denoise 0.45)"
find(7)["widgets_values"] = [
    "wearing a black bra and black panties, sitting on a white sofa, leaning back, "
    "modern living room at night, white curtains, striped rug, 85mm photo, sharp focus, detailed skin texture"]
find(7)["title"] = "Scene: describe what is in the frame  <- EDIT THIS"
find(15)["widgets_values"] = ["character/reframe"]
find(16)["widgets_values"] = [
    "REFRAME - zoom into the end of a video, then continue from a sharp, closer picture\n"
    "1. 'Video to reframe': pick the video (upload, or drag it from the Assets panel).\n"
    "2. Click Run once. The zoom box then shows the video's last frame.\n"
    "3. Drag the box around the part you want (her body, her face...). Any shape works:\n"
    "   it is trimmed to portrait from the centre.\n"
    "4. Green 'Scene' box: describe what is in the box (outfit, pose, sofa, room).\n"
    "   Keep 'Her look' as it is (noirhx). For nyrahx, change the LoRA box to nyrahx_v2.\n"
    "5. Run again. Result: C:\\comfyui\\output\\character\\reframe_*.png\n"
    "6. Use that picture as the 'Start picture' in workflow 06 and write the next action.\n"
    "- 'Redraw' denoise 0.45: lower (0.3) = closer to the frame but softer;\n"
    "  higher (0.55) = sharper but pose and outfit may change.\n"
    "- Small boxes zoom a lot but have less detail to start from - keep the box\n"
    "  at least a third of the frame."]
w["last_node_id"] = max(w["last_node_id"], 26)
for i, n in enumerate(w["nodes"]):
    n["order"] = i
json.dump(w, open(sys.argv[2], "w"), indent=1)
print("11 nodes", len(w["nodes"]), "links", len(w["links"]))
