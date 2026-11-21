# Installs output\loras\noirhx_v3_800_steps_00001_.safetensors as models\loras\noirhx_v3.safetensors and test-renders it:
# Lustify + noirhx_v3 LoRA only (no IP-Adapter face) + FaceDetailer, in poses/outfits/rooms not in the training set.
param([double]$Strength = 0.8, [int]$Seed = 9300, [string]$Tag = "v3test")
$ErrorActionPreference = "Stop"
$base = "http://127.0.0.1:8000"
$src = Get-ChildItem C:\comfyui\output\loras -Filter "noirhx_v3_*steps*.safetensors" | Sort LastWriteTime -Desc | Select -First 1
if (-not (Test-Path C:\comfyui\models\loras\noirhx_v3.safetensors)) { Copy-Item $src.FullName C:\comfyui\models\loras\noirhx_v3.safetensors; "installed noirhx_v3.safetensors from $($src.Name)" }

$look = "photo of noirhx woman, (beautiful young adult woman, 28 years old:1.15), Black woman, (deep dark brown skin:1.25), long sleek straight jet black hair"
$body = "curvy slim thick figure, full natural breasts, round firm butt sticking out, slim waist, natural proportions"
$neg = "teen, young-looking, childlike, (old, middle-aged, wrinkles, aged skin:1.3), (blonde hair, highlights, brown hair:1.3), (skinny, muscular, bony:1.2), (light skin, pale skin:1.2), (oiled skin, shiny oily skin:1.35), (very wide hips, huge thighs, giant breasts, exaggerated curves:1.35), (necklace, choker:1.2), cartoon, anime, 3d render, plastic skin, blurry, lowres, bad anatomy, bad hands, extra fingers, extra limbs, watermark, text, logo"
$tests = @(
  @("close-up portrait, head and shoulders, facing the camera, soft smile, wearing a red turtleneck, cafe, daylight", ""),
  @("wearing a fitted white tank top and blue jeans, (full body, standing, three-quarter view, hand on hip, looking at the camera:1.2), modern living room at night, warm lamps", $body),
  @("wearing a pink lace lingerie set, (lying on her stomach on her bed, propped up on her elbows, looking up at the camera:1.3), cleavage, legs bent up behind her, white bed sheets, luxury bedroom, soft window light", $body),
  @("wearing a green bikini, (standing in a swimming pool, water up to her waist, back view, looking back over her shoulder:1.2), sunny day", $body)
)
$ids = @()
for ($i = 0; $i -lt $tests.Count; $i++) {
  $pos = (@($look, $tests[$i][1], $tests[$i][0]) | ? { $_ }) -join ", "
  $pos += ", 85mm photo, sharp focus, detailed skin texture"
  $g = @{
    "1" = @{ class_type = "CheckpointLoaderSimple"; inputs = @{ ckpt_name = "lustify_v9_zenith_sdxl.safetensors" } }
    "2" = @{ class_type = "LoraLoader"; inputs = @{ model = @("1", 0); clip = @("1", 1); lora_name = "noirhx_v3.safetensors"; strength_model = $Strength; strength_clip = $Strength } }
    "5" = @{ class_type = "CLIPTextEncode"; inputs = @{ clip = @("2", 1); text = $pos } }
    "6" = @{ class_type = "CLIPTextEncode"; inputs = @{ clip = @("2", 1); text = $neg } }
    "7" = @{ class_type = "EmptyLatentImage"; inputs = @{ width = 832; height = 1216; batch_size = 1 } }
    "8" = @{ class_type = "KSampler"; inputs = @{ model = @("2", 0); positive = @("5", 0); negative = @("6", 0); latent_image = @("7", 0); seed = $Seed + $i; steps = 30; cfg = 4.5; sampler_name = "dpmpp_2m_sde"; scheduler = "karras"; denoise = 1 } }
    "9" = @{ class_type = "VAEDecode"; inputs = @{ samples = @("8", 0); vae = @("1", 2) } }
    "d1" = @{ class_type = "UltralyticsDetectorProvider"; inputs = @{ model_name = "bbox/face_yolov8m.pt" } }
    "d3" = @{ class_type = "CLIPTextEncode"; inputs = @{ clip = @("2", 1); text = "close-up photo of the face of $look, beautiful detailed face, symmetrical eyes, detailed skin texture, sharp focus" } }
    "d2" = @{ class_type = "FaceDetailer"; inputs = @{ image = @("9", 0); model = @("2", 0); clip = @("2", 1); vae = @("1", 2);
      guide_size = 768; guide_size_for = $true; max_size = 1024; seed = $Seed + $i; steps = 20; cfg = 4.5; sampler_name = "dpmpp_2m_sde"; scheduler = "karras";
      positive = @("d3", 0); negative = @("6", 0); denoise = 0.45; feather = 5; noise_mask = $true; force_inpaint = $true;
      bbox_threshold = 0.5; bbox_dilation = 10; bbox_crop_factor = 3.0; sam_detection_hint = "center-1"; sam_dilation = 0; sam_threshold = 0.93;
      sam_bbox_expansion = 0; sam_mask_hint_threshold = 0.7; sam_mask_hint_use_negative = "False"; drop_size = 10; bbox_detector = @("d1", 0); wildcard = ""; cycle = 1 } }
    "10" = @{ class_type = "SaveImage"; inputs = @{ images = @("d2", 0); filename_prefix = "character/noirhx_$Tag/t$i" } }
  }
  $r = Invoke-RestMethod -Uri "$base/prompt" -Method Post -Body (@{ prompt = $g; client_id = "claude-test" } | ConvertTo-Json -Depth 10) -ContentType "application/json"
  $ids += $r.prompt_id
}
foreach ($id in $ids) {
  for ($t = 0; $t -lt 120; $t++) { $h = Invoke-RestMethod "$base/history/$id"; if ($h.$id) { "$id $($h.$id.status.status_str)"; break }; Start-Sleep 5 }
}
Get-ChildItem "C:\comfyui\output\character\noirhx_$Tag" | Select Name
