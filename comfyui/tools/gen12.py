"""Build 12_braids_txt2img.json from 08_noirhx_lora.json (UI format): text-to-image for a NEW original woman
(dark skin, 90s box braids). Lustify + FaceDetailer, LoRA box kept but at 0 (she has no LoRA yet).
Usage: gen12.py <08_noirhx_lora.json> <out.json>"""
import json, sys

w = json.load(open(sys.argv[1]))


def find(i):
    return next(n for n in w["nodes"] if n["id"] == i)


lora = find(17)
lora["widgets_values"] = ["noirhx_v3.safetensors", 0.0, 0.0]
lora["title"] = "LoRA - OFF (0) until she has her own"
find(5)["widgets_values"] = [
    "photo of a beautiful dark-skinned Black woman, (27 years old adult woman:1.2), (very dark skin, deep dark brown skin, ebony skin:1.65), "
    "(dozens of thin long 90s box braids hanging past her shoulders:1.45), high cheekbones, (thick full luscious lips:1.4), (almond-shaped eyes:1.2), "
    "(flirty expression, playful seductive smile, teasing gaze:1.2), "
    "natural makeup, gold hoop earrings"]
find(5)["title"] = "Her look"
find(6)["widgets_values"] = [
    "curvy figure, slim waist, (bigger round natural butt, full hips:1.2), (perky full natural breasts, C-D cup:1.25), toned thighs, natural proportions"]
find(6)["title"] = "Her body"
find(7)["widgets_values"] = [
    "(fully clothed:1.4), wearing a thin fitted white cotton crop top, braless, (slight outline of her nipples through the thin fabric:0.9), "
    "high-waisted baggy light blue jeans, 90s hip hop fashion, (standing, facing the camera, three-quarter front view, one hand on her hip, "
    "full body shot from head to sneakers:1.25), white sneakers, flirty smile, retro 90s apartment, warm afternoon light, 85mm photo, sharp focus, detailed skin texture"]
find(7)["title"] = "Scene: outfit, pose, place  <- EDIT THIS"
find(11)["widgets_values"] = [
    "(teen, young-looking, childlike, petite, flat chest, small breasts:1.4), (old, middle-aged, wrinkles:1.3), "
    "(light skin, pale skin, fair skin, tan skin, light brown skin, mixed race:1.5), (two braids, pigtails, ponytail, single braid, straight hair, loose hair, afro, curly hair, blonde hair:1.4), "
    "(nude, topless, bare breasts, exposed nipples, areola, genitals, underboob, lifting shirt, naked, bare butt, bottomless, no pants, panties, thong, shorts, ripped jeans:1.5), (back view, rear view, from behind, butt focus:1.4), (giant breasts, fake breasts, breast implants:1.3), "
    "(exaggerated cartoon curves, very wide hips, bbw, fat:1.3), (skinny, bony:1.2), (thin lips:1.2), (oiled skin, shiny plastic skin:1.3), "
    "cartoon, anime, 3d render, blurry, lowres, bad anatomy, bad hands, extra fingers, extra limbs, watermark, text, logo"]
find(15)["widgets_values"] = ["character/braids"]
# seed 12003 fixed = her approved picture (B); set "randomize" to explore
find(13)["widgets_values"][0:2] = [12003, "fixed"]
find(20)["widgets_values"][3:5] = [12003, "fixed"]
find(16)["widgets_values"] = [
    "BRAIDS - new woman, text to image (no LoRA yet)\n"
    "- Seed 12003 (fixed) + these boxes = her approved picture. Change only the Scene to keep her;\n"
    "  set the seed to randomize for new variations (her face will change a little).\n"
    "- Edit the green 'Scene' box: outfit, pose, place. Keep the '85mm photo...' ending.\n"
    "- 'Her look' and 'Her body' describe her - keep them the same every time so she stays similar.\n"
    "- Without a LoRA her face changes with every seed. When you like one, note its seed\n"
    "  (Queue/Assets panel > the picture's info) or ask Claude to train her own LoRA from it.\n"
    "- Hair: 'box braids' = individual braids hanging down; for braids flat on the scalp use\n"
    "  'cornrows' instead.\n"
    "- Shirt stays on: (nude, topless...) is in the Negative. Keep it there.\n"
    "- Output: C:\\comfyui\\output\\character\\braids_*.png"]
json.dump(w, open(sys.argv[2], "w"), indent=1)
print("12 nodes", len(w["nodes"]), "links", len(w["links"]))
