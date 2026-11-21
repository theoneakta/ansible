"""Make braidhx copies of the video workflows: her Wan video LoRA (braidhx_wan_v1) in place of noirhx_wan_v1.
06 -> 14_braidhx_video, 09 -> 15_braidhx_continue, 10 -> 16_braidhx_front_to_back.
Usage: gen14.py <06.json> <09.json> <10.json> <outdir>"""
import json, os, sys

jobs = [(sys.argv[1], "14_braidhx_video.json"), (sys.argv[2], "15_braidhx_continue.json"), (sys.argv[3], "16_braidhx_front_to_back.json")]
for src, name in jobs:
    w = json.load(open(src))
    hit = 0
    for n in w["nodes"]:
        wv = n.get("widgets_values")
        if n["type"] == "LoraLoaderModelOnly" and wv and wv[0] == "noirhx_wan_v1.safetensors":
            wv[0], wv[1] = "braidhx_wan_v1.safetensors", 1.0
            n["title"] = "Her video LoRA (braidhx) - 1.0, lower to 0.7 if colours wash out"
            hit += 1
        if n["type"] == "LoadImage" and n.get("title", "").startswith("Start picture"):
            n["widgets_values"][0] = "braidhx_start.png"
        if n["type"] == "Note" and wv:
            wv[0] = ("BRAIDHX - her video LoRA (braidhx_wan_v1) is already set.\n"
                     "Make her pictures with workflow 13_braidhx, then use one here.\n"
                     "Prompts: describe the motion in plain words ('the woman ...'), no (x:1.3) weights.\n\n" + wv[0])
    assert hit == 1, f"{src}: expected one noirhx_wan_v1 node, found {hit}"
    json.dump(w, open(os.path.join(sys.argv[4], name), "w"), indent=1)
    print(name, "ok")
