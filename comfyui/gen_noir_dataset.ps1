# Generates the noirhx_v2 LoRA training set through the local ComfyUI API (127.0.0.1:8000).
# Lustify + IP-Adapter PLUS FACE on the 5 faces the user picked from cand_sheet_4 (input\noirface_163..180.png, cropped by noir_face.ps1), no LoRA.
# Each image is saved with a caption .txt into C:\comfyui\input\$Folder; review before training.
param([int]$Count = 80, [string]$Folder = "noirhx_dataset", [int[]]$Only = @(), [int]$Seed = 6000, [double]$Face = 0.85, [switch]$NoDetail, [double]$DetailDenoise = 0.45, [string[]]$FaceImages = @("noirface_163.png", "noirface_167.png", "noirface_172.png", "noirface_177.png", "noirface_180.png"))
$ErrorActionPreference = "Stop"
$base = "http://127.0.0.1:8000"
$dst = "C:\comfyui\input\$Folder"
New-Item -ItemType Directory -Force $dst | Out-Null

$look = "glamorous (mature adult woman, 28 years old:1.2), Black woman, (deep dark brown skin, even skin tone:1.25), (long sleek straight black hair, middle part:1.2), soft feminine features, smooth skin, brown eyes, full glossy nude lips, soft bronze eyeshadow, natural glam makeup"
$bodyFront = "slim thick figure, (slim waist, flat toned stomach:1.2), natural medium-large breasts, natural hips, (round firm butt:1.05), toned thighs, natural proportions"
$bodyRear = "slim thick figure, (slim waist:1.2), natural hips, (round firm perky butt sticking out, arched lower back:1.2), toned thighs, natural proportions"
$neg = "(face asymmetry, eyes asymmetry, deformed eyes), (huge breasts, giant breasts, exaggerated curves, oversized butt, very wide hips, bbw:1.4), (fat, chubby, overweight, belly rolls:1.3), (fake breasts, breast implants:1.3), (teen, young-looking, childlike, petite, flat chest:1.4), old, wrinkles, (curly hair, short hair, wavy hair:1.3), (light skin, pale skin, tan skin:1.4), (choker, necklace:1.2), (latex, body paint, gold face paint, metallic skin, metallic fabric, shiny plastic skin, oiled skin:1.3), (harsh features, gaunt face, muscular, veiny arms:1.3), cartoon, anime, 3d render, blurry, lowres, bad anatomy, bad hands, extra fingers, extra limbs, watermark, text, logo"

# [pose text, rear?, close-up?]  - many lying / sitting / kneeling poses so the LoRA stops pulling to standing
$poses = @(
  @("close-up portrait, head and shoulders, facing the camera, soft smile", $false, $true),
  @("close-up portrait, three-quarter view, looking at the camera", $false, $true),
  @("close-up portrait, side profile", $false, $true),
  @("close-up portrait, lying on a pillow, looking up at the camera", $false, $true),
  @("full body, standing, facing the camera, arms relaxed", $false, $false),
  @("full body, standing, three-quarter view, hand on hip, looking at the camera", $false, $false),
  @("full body, standing, back view, seen from behind, looking back over her shoulder", $true, $false),
  @("lying flat on her stomach on a bed, propped up on her elbows, looking up at the camera, legs bent up behind her, seen from the front and above", $true, $false),
  @("lying on her back on a bed, one knee raised, looking at the camera, seen from above", $false, $false),
  @("lying on her side, propped up on one elbow, looking at the camera", $false, $false),
  @("sitting on the edge of a bed, legs crossed, looking at the camera", $false, $false),
  @("sitting on the floor, knees bent to one side, leaning on one hand", $false, $false),
  @("kneeling upright on a bed, facing the camera, hands on her thighs", $false, $false),
  @("kneeling on a bed, seen from behind, looking back over her shoulder", $true, $false),
  @("on her hands and knees on a bed, seen from the side, back arched, looking at the camera", $true, $false),
  @("leaning forward with her hands on a table, looking at the camera", $false, $false),
  @("sitting in an armchair, one leg over the armrest, looking at the camera", $false, $false),
  @("walking toward the camera, full body", $false, $false),
  @("bending over slightly, seen from the side, looking back at the camera", $true, $false),
  @("upper body, arms raised, hands in her hair, looking at the camera", $false, $false),
  @("lying on her back on a bed, arms above her head, looking at the camera", $false, $false),
  @("lying on her side on a bed, seen from behind, looking back over her shoulder", $true, $false),
  @("lying on her stomach on a bed, seen from the side, chin resting on her hands", $true, $false),
  @("lying on a sofa, stretched out on her side, head propped on one hand", $false, $false),
  @("sitting on a bed with her knees pulled up, arms around her knees, looking at the camera", $false, $false),
  @("sitting cross-legged on a bed, leaning back on her hands", $false, $false),
  @("sitting on a bar stool, one foot on the rung, looking at the camera", $false, $false),
  @("sitting on the floor, leaning back against the bed, legs stretched out", $false, $false),
  @("kneeling, sitting back on her heels, hands on her knees, looking at the camera", $false, $false),
  @("on her knees on a bed, leaning forward on her hands, looking up at the camera", $false, $false),
  @("standing, leaning back against a wall, one knee bent, looking at the camera", $false, $false),
  @("standing in a doorway, one arm raised on the door frame, looking at the camera", $false, $false),
  @("standing, side profile view, looking over her shoulder", $false, $false),
  @("standing, back view, hands in her hair, looking back over her shoulder", $true, $false),
  @("stretching, arms raised above her head, three-quarter view", $false, $false),
  @("leaning on a balcony railing, seen from behind, looking back at the camera", $true, $false),
  @("crouching down, knees apart, forearms on her knees, looking at the camera", $false, $false),
  @("close-up portrait, looking up at the camera, seen from above", $false, $true),
  @("close-up portrait, looking down, eyes half closed, soft smile", $false, $true),
  @("medium shot, waist up, looking over her shoulder, three-quarter back view", $true, $false)
)
$outfits = @("pink lace lingerie set", "nude", "black lace lingerie", "white tank top and black lace panties", "red satin lingerie", "nude", "tight white bodycon dress", "white satin robe, open", "black bikini", "nude", "fitted white tank top and blue jeans", "silk slip dress")
$settings = @("luxury bedroom, soft window light", "luxury bedroom at night, warm soft lighting", "modern living room at night, warm lamps", "plain light grey studio backdrop, soft studio lighting", "hotel suite, white bed sheets, morning light", "plain white studio backdrop, high-key lighting", "bedroom with dark wood, warm lamp light")

$jobs = @()
for ($i = 0; $i -lt $Count; $i++) {
  if ($Only.Count -and ($Only -notcontains $i)) { continue }
  $p = $poses[$i % $poses.Count]
  $o = $outfits[($i * 5) % $outfits.Count]
  $s = $settings[($i * 3) % $settings.Count]
  if ($p[2]) { $o = @("nude", "black lace bra", "white tank top", "gold hoop earrings")[$i % 4] }
  $body = if ($p[2]) { "" } elseif ($p[1]) { $bodyRear } else { $bodyFront }
  $pos = ("photo of a $look, $body, wearing $o," -replace ", ,", ",") + " ($($p[0]):1.3), $s, 85mm photo, sharp focus, detailed skin texture"
  $cap = "noirhx woman, $o, $($p[0]), $s"
  $graph = @{
    "1" = @{ class_type = "CheckpointLoaderSimple"; inputs = @{ ckpt_name = "lustify_v9_zenith_sdxl.safetensors" } }
    "2" = @{ class_type = "IPAdapterUnifiedLoader"; inputs = @{ model = @("1", 0); preset = "PLUS FACE (portraits)" } }
    "3" = @{ class_type = "LoadImage"; inputs = @{ image = $FaceImages[0] } }
    "4" = @{ class_type = "IPAdapter"; inputs = @{ model = @("2", 0); ipadapter = @("2", 1); image = @("3", 0); weight = $Face; start_at = 0.3; end_at = 0.9; weight_type = "standard" } }
    "5" = @{ class_type = "CLIPTextEncode"; inputs = @{ clip = @("1", 1); text = $pos } }
    "6" = @{ class_type = "CLIPTextEncode"; inputs = @{ clip = @("1", 1); text = $neg } }
    "7" = @{ class_type = "EmptyLatentImage"; inputs = @{ width = 832; height = 1216; batch_size = 1 } }
    "8" = @{ class_type = "KSampler"; inputs = @{ model = @("4", 0); positive = @("5", 0); negative = @("6", 0); latent_image = @("7", 0); seed = $Seed + $i; steps = 30; cfg = 4.5; sampler_name = "dpmpp_2m_sde"; scheduler = "karras"; denoise = 1 } }
    "9" = @{ class_type = "VAEDecode"; inputs = @{ samples = @("8", 0); vae = @("1", 2) } }
    "10" = @{ class_type = "SaveImage"; inputs = @{ images = @("9", 0); filename_prefix = ("character/" + $Folder + "/noirhx_{0:D2}" -f $i) } }
  }
  # all face pictures go in as one batch: IP-Adapter blends them into one face
  for ($k = 1; $k -lt $FaceImages.Count; $k++) {
    $graph["f$k"] = @{ class_type = "LoadImage"; inputs = @{ image = $FaceImages[$k] } }
    $prev = if ($k -eq 1) { "3" } else { "b$($k - 1)" }
    $graph["b$k"] = @{ class_type = "ImageBatch"; inputs = @{ image1 = @($prev, 0); image2 = @("f$k", 0) } }
  }
  if ($FaceImages.Count -gt 1) { $graph["4"].inputs.image = @("b$($FaceImages.Count - 1)", 0) }
  # face detailer (Impact Pack): finds the face, redraws it at full size with the same face reference, pastes it back
  if (-not $NoDetail) {
    $graph["d1"] = @{ class_type = "UltralyticsDetectorProvider"; inputs = @{ model_name = "bbox/face_yolov8m.pt" } }
    $graph["d3"] = @{ class_type = "CLIPTextEncode"; inputs = @{ clip = @("1", 1); text = "close-up photo of the face of a $look, beautiful detailed face, symmetrical eyes, detailed skin texture, sharp focus" } }
    $graph["d2"] = @{ class_type = "FaceDetailer"; inputs = @{ image = @("9", 0); model = @("4", 0); clip = @("1", 1); vae = @("1", 2);
      guide_size = 768; guide_size_for = $true; max_size = 1024; seed = $Seed + $i; steps = 20; cfg = 4.5; sampler_name = "dpmpp_2m_sde"; scheduler = "karras";
      positive = @("d3", 0); negative = @("6", 0); denoise = $DetailDenoise; feather = 5; noise_mask = $true; force_inpaint = $true;
      bbox_threshold = 0.5; bbox_dilation = 10; bbox_crop_factor = 3.0; sam_detection_hint = "center-1"; sam_dilation = 0; sam_threshold = 0.93;
      sam_bbox_expansion = 0; sam_mask_hint_threshold = 0.7; sam_mask_hint_use_negative = "False"; drop_size = 10; bbox_detector = @("d1", 0); wildcard = ""; cycle = 1 } }
    $graph["10"].inputs.images = @("d2", 0)
  }
  $req = @{ prompt = $graph; client_id = "claude-dataset" } | ConvertTo-Json -Depth 10
  $r = Invoke-RestMethod -Uri "$base/prompt" -Method Post -Body $req -ContentType "application/json"
  $jobs += @{ id = $r.prompt_id; n = $i; cap = $cap }
}
"queued $($jobs.Count)"

$t0 = Get-Date
$done = @{}
while ($done.Count -lt $jobs.Count -and ((Get-Date) - $t0).TotalMinutes -lt 75) {
  Start-Sleep 10
  foreach ($j in $jobs) {
    if ($done.ContainsKey($j.id)) { continue }
    $hist = Invoke-RestMethod "$base/history/$($j.id)"
    if (-not $hist.$($j.id)) { continue }
    $e = $hist.$($j.id)
    $done[$j.id] = $e.status.status_str
    if ($e.status.status_str -ne "success") { "FAILED $($j.n)"; continue }
    $img = $e.outputs."10".images[0]
    $src = Join-Path (Join-Path "C:\comfyui\output" $img.subfolder) $img.filename
    $name = "noirhx_{0:D2}" -f $j.n
    Copy-Item $src (Join-Path $dst "$name.png") -Force
    Set-Content -Path (Join-Path $dst "$name.txt") -Value $j.cap -Encoding UTF8
  }
}
"done $($done.Count) of $($jobs.Count) in $([math]::Round(((Get-Date) - $t0).TotalMinutes,1)) min; failed: $(($done.Values | ? { $_ -ne 'success' }).Count)"
"files in dataset: " + (Get-ChildItem $dst -Filter *.png).Count
