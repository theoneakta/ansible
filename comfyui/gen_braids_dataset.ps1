# Queues the braidhx picture-LoRA training set on the local ComfyUI API (127.0.0.1:8000) and returns at once.
# Recipe = the look the user picked (s15200): Lustify, no LoRA, IP-Adapter PLUS FACE on input\braids2_face.png
# (0.7, start 0.15), slim-thick body, + FaceDetailer. Captions only name the trigger, outfit, pose and place, so the
# LoRA learns her face, skin, braids and body under "braidhx woman".
# Then run collect_braids_dataset.ps1: it copies each finished picture + caption into C:\comfyui\input\$Folder.
param([int]$Count = 80, [string]$Folder = "braidhx_dataset", [int]$Seed = 16100, [double]$Face = 0.65, [int[]]$Only = @())
$ErrorActionPreference = "Stop"
$base = "http://127.0.0.1:8000"

$look = "braidhx woman, photo of a beautiful African American woman, (27 years old adult woman:1.2), (very dark skin, deep dark brown skin, ebony skin:1.6), " +
  "(African American facial features, wide nose, full round cheeks:1.3), (thick full luscious lips:1.45), almond-shaped eyes, flirty smile, natural makeup, " +
  "(two long thick feed-in cornrow braids hanging down her back, black braids:1.4), gold hoop earrings"
$bodyFront = "(slim thick athletic body, very slim waist, flat toned stomach:1.3), (thick toned thighs, curvy hips:1.25), (full natural breasts, soft natural teardrop breasts:1.1), natural realistic proportions"
$bodyRear = "(slim thick athletic body, very slim waist:1.3), (thick toned thighs, wide curvy hips:1.3), (big round thick butt sticking out, firm round natural glutes:1.4), natural realistic proportions"
$negBase = "(teen, young-looking, childlike, petite, flat chest, small breasts:1.4), (old, middle-aged, wrinkles:1.3), " +
  "(latina, hispanic, mixed race, light skin, pale skin, fair skin, tan skin, light brown skin, caramel skin:1.6), (narrow nose, thin nose, thin lips:1.4), " +
  "(straight hair, loose hair, afro, curly hair, blonde hair, box braids:1.3), corn, corn cob, (collar, choker, necklace:1.3), (split image, collage, two views, multiple people:1.4), " +
  "(huge breasts, giant breasts, fake breasts, implants, perfectly round breasts, light areolas:1.5), (chubby, plump, bbw, fat, belly fat, huge butt, gigantic butt, exaggerated cartoon curves:1.5), " +
  "(skinny, bony, thin legs, flat butt, saggy butt:1.4), (oiled skin, shiny plastic skin:1.3), soap bubbles, cartoon, anime, 3d render, blurry, lowres, bad anatomy, bad hands, extra fingers, watermark, text"
$negClothed = "(nude, topless, bare breasts, exposed nipples, nipples, areola, underboob, naked, bottomless, bare butt, exposed buttocks, shorts pulled down, genitals:1.9), "
$negNude = "(genitals, vulva, pussy, labia, anus, spread legs, legs apart, pubic hair, sex, explicit, clothes:1.8), "

# [pose, rear?, close-up?, nude allowed?]
$poses = @(
  @("close-up portrait, head and shoulders, facing the camera, flirty smile", $false, $true, $true),
  @("close-up portrait, three-quarter view, looking at the camera", $false, $true, $true),
  @("close-up portrait, side profile, braids over her shoulder", $false, $true, $true),
  @("close-up portrait, lying on a pillow, looking up at the camera", $false, $true, $true),
  @("full body, standing, facing the camera, one hand on her hip", $false, $false, $true),
  @("full body, standing, three-quarter view, looking at the camera", $false, $false, $true),
  @("full body, standing, back view, arching her back, butt sticking out, looking over her shoulder at the camera", $true, $false, $true),
  @("full body, standing, side view, arching her back, butt sticking out, face turned to the camera", $true, $false, $true),
  @("lying on her stomach on a bed, propped up on her elbows, looking up at the camera, legs bent up behind her", $true, $false, $true),
  @("lying on her back on a bed, one knee raised, legs together, looking at the camera", $false, $false, $false),
  @("lying on her side, propped up on one elbow, looking at the camera", $false, $false, $true),
  @("sitting on the edge of a bed, legs crossed, looking at the camera", $false, $false, $true),
  @("sitting on the floor, knees bent to one side, leaning on one hand", $false, $false, $true),
  @("kneeling upright on a bed, facing the camera, hands on her thighs, knees together", $false, $false, $false),
  @("kneeling on a bed, seen from behind, looking back over her shoulder", $true, $false, $true),
  @("on her hands and knees on a bed, seen from the side, back arched, looking at the camera", $true, $false, $false),
  @("leaning forward with her hands on a kitchen counter, looking at the camera", $false, $false, $false),
  @("sitting in an armchair, legs crossed, looking at the camera", $false, $false, $true),
  @("walking toward the camera, full body", $false, $false, $false),
  @("upper body, arms raised, hands on her braids, looking at the camera", $false, $false, $true),
  @("lying on her side on a bed, seen from behind, looking back over her shoulder", $true, $false, $true),
  @("lying on a sofa, stretched out on her side, head propped on one hand", $false, $false, $true),
  @("sitting on a bar stool, one foot on the rung, looking at the camera", $false, $false, $false),
  @("sitting on the floor, leaning back against the bed, legs stretched out and together", $false, $false, $false),
  @("standing, leaning back against a wall, one knee bent, looking at the camera", $false, $false, $true),
  @("standing in a doorway, one arm raised on the door frame, looking at the camera", $false, $false, $false),
  @("standing, back view, hands on her braids, looking back over her shoulder", $true, $false, $true),
  @("stretching, arms raised above her head, three-quarter view", $false, $false, $true),
  @("leaning on a balcony railing, seen from behind, looking back at the camera", $true, $false, $false),
  @("close-up portrait, looking up at the camera, seen from above", $false, $true, $true),
  @("close-up portrait, laughing, looking away from the camera", $false, $true, $false),
  @("medium shot, waist up, looking over her shoulder, three-quarter back view", $true, $false, $true),
  @("standing in front of a mirror, three-quarter view, looking at the camera", $false, $false, $false),
  @("sitting on a bed with her knees pulled up, arms around her knees, looking at the camera", $false, $false, $true),
  @("standing, side profile view, hands on her hips", $true, $false, $true),
  @("full body, standing, facing the camera, arms relaxed, weight on one leg", $false, $false, $true)
)
$outfits = @(
  "white ribbed cropped t-shirt and light blue frayed denim cut-off shorts", "nude", "white lace bra and matching white lace panties",
  "black lace lingerie set", "white ribbed cropped t-shirt and light blue frayed denim cut-off shorts", "red satin lingerie",
  "nude", "tight white bodycon dress", "black bikini", "grey sports bra and grey leggings", "oversized white t-shirt",
  "black ribbed tank top and white denim shorts", "pink satin pajama shorts and cami top", "yellow crop top and high-waisted blue jeans")
$settings = @("bedroom with a pink bed, warm indoor light", "bedroom at night, warm lamp light", "modern living room, soft window light",
  "plain light grey studio backdrop, soft studio lighting", "hotel suite, white bed sheets, morning light", "bright apartment kitchen, daylight",
  "plain white studio backdrop, high-key lighting", "retro 90s apartment, warm afternoon light")

$jobs = @()
for ($i = 0; $i -lt $Count; $i++) {
  if ($Only.Count -and ($Only -notcontains $i)) { continue }
  $p = $poses[$i % $poses.Count]
  $o = $outfits[($i * 5) % $outfits.Count]
  if ($o -eq "nude" -and -not ($p[3] -and ($p[1] -or $p[2]))) { $o = "white lace bra and matching white lace panties" }
  $s = $settings[($i * 3) % $settings.Count]
  $body = if ($p[2]) { "" } elseif ($p[1]) { $bodyRear } else { $bodyFront }
  $wear = if ($o -eq "nude") { "(fully nude, naked:1.2)" } else { "(fully clothed, wearing $o:1.4)" }
  $pos = ("$wear, photo of $look, $body," -replace ", ,", ",") + " ($($p[0]):1.35), $s, 85mm photo, sharp focus, detailed skin texture"
  $neg = $(if ($o -eq "nude") { $negNude } else { $negClothed }) + $negBase
  if (-not $p[1] -and -not $p[2]) { $neg = "(back view, rear view, from behind, butt focus:1.4), " + $neg }
  $cap = "braidhx woman, $o, $($p[0]), $s"
  $name = "braidhx_{0:D2}" -f $i
  $g = @{
    "1" = @{ class_type = "CheckpointLoaderSimple"; inputs = @{ ckpt_name = "lustify_v9_zenith_sdxl.safetensors" } }
    "2" = @{ class_type = "IPAdapterUnifiedLoader"; inputs = @{ model = @("1", 0); preset = "PLUS FACE (portraits)" } }
    "3" = @{ class_type = "LoadImage"; inputs = @{ image = "braidhx_face.png" } }
    "4" = @{ class_type = "IPAdapter"; inputs = @{ model = @("2", 0); ipadapter = @("2", 1); image = @("3", 0); weight = $Face; start_at = 0.3; end_at = 0.9; weight_type = "standard" } }
    "5" = @{ class_type = "CLIPTextEncode"; inputs = @{ clip = @("1", 1); text = $pos } }
    "6" = @{ class_type = "CLIPTextEncode"; inputs = @{ clip = @("1", 1); text = $neg } }
    "7" = @{ class_type = "EmptyLatentImage"; inputs = @{ width = 832; height = 1216; batch_size = 1 } }
    "8" = @{ class_type = "KSampler"; inputs = @{ model = @("4", 0); positive = @("5", 0); negative = @("6", 0); latent_image = @("7", 0); seed = $Seed + $i; steps = 30; cfg = 4.5; sampler_name = "dpmpp_2m_sde"; scheduler = "karras"; denoise = 1 } }
    "9" = @{ class_type = "VAEDecode"; inputs = @{ samples = @("8", 0); vae = @("1", 2) } }
    "d1" = @{ class_type = "UltralyticsDetectorProvider"; inputs = @{ model_name = "bbox/face_yolov8m.pt" } }
    "d3" = @{ class_type = "CLIPTextEncode"; inputs = @{ clip = @("1", 1); text = "close-up photo of the face of $look, beautiful detailed face, symmetrical eyes, detailed skin texture, sharp focus" } }
    "d2" = @{ class_type = "FaceDetailer"; inputs = @{ image = @("9", 0); model = @("4", 0); clip = @("1", 1); vae = @("1", 2);
      guide_size = 768; guide_size_for = $true; max_size = 1024; seed = $Seed + $i; steps = 20; cfg = 4.5; sampler_name = "dpmpp_2m_sde"; scheduler = "karras";
      positive = @("d3", 0); negative = @("6", 0); denoise = 0.4; feather = 5; noise_mask = $true; force_inpaint = $true;
      bbox_threshold = 0.5; bbox_dilation = 10; bbox_crop_factor = 3.0; sam_detection_hint = "center-1"; sam_dilation = 0; sam_threshold = 0.93;
      sam_bbox_expansion = 0; sam_mask_hint_threshold = 0.7; sam_mask_hint_use_negative = "False"; drop_size = 10; bbox_detector = @("d1", 0); wildcard = ""; cycle = 1 } }
    "10" = @{ class_type = "SaveImage"; inputs = @{ images = @("d2", 0); filename_prefix = "character/$Folder/$name" } }
  }
  $r = Invoke-RestMethod -Uri "$base/prompt" -Method Post -Body (@{ prompt = $g; client_id = "claude-dataset" } | ConvertTo-Json -Depth 10) -ContentType "application/json"
  $jobs += [pscustomobject]@{ id = $r.prompt_id; name = $name; cap = $cap }
}
$jobs | ConvertTo-Json | Set-Content -Encoding UTF8 "C:\comfyui\$Folder.jobs.json"
"queued $($jobs.Count) -> C:\comfyui\$Folder.jobs.json"
