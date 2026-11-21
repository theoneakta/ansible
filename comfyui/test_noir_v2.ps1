# Installs output\loras\noirhx_v2_800_steps_00001_.safetensors as models\loras\noirhx_v2.safetensors and test-renders it:
# Lustify + noirhx_v2 LoRA only (no IP-Adapter face) + FaceDetailer, in poses/outfits/rooms not in the training set.
param([double]$Strength = 0.8, [int]$Seed = 9300, [string]$Tag = "v2test")
$ErrorActionPreference = "Stop"
$base = "http://127.0.0.1:8000"
$src = Get-ChildItem C:\comfyui\output\loras -Filter "noirhx_v2_*steps*.safetensors" | Sort LastWriteTime -Desc | Select -First 1
if (-not (Test-Path C:\comfyui\models\loras\noirhx_v2.safetensors)) { Copy-Item $src.FullName C:\comfyui\models\loras\noirhx_v2.safetensors; "installed noirhx_v2.safetensors from $($src.Name)" }

$look = "photo of noirhx woman, (beautiful adult woman, 28 years old:1.2), youthful glowing skin, glam makeup, nude glossy lips, Black woman, deep dark brown skin, long sleek straight black hair, middle part"
$body = "slim thick figure, slim waist, natural breasts, natural hips, round firm butt, toned thighs"
$neg = "(old, middle-aged, wrinkles, aged skin, dark lipstick:1.3), (huge breasts, exaggerated curves, oversized butt, fake breasts:1.3), (teen, young-looking, childlike:1.4), (curly hair, short hair:1.3), (oiled skin, shiny plastic skin:1.3), cartoon, anime, 3d render, blurry, lowres, bad anatomy, bad hands, extra fingers, extra limbs, watermark, text"
$tests = @(
  @("close-up portrait, head and shoulders, facing the camera, soft smile, wearing a red turtleneck, cafe, daylight", ""),
  @("wearing a yellow sundress, (sitting on a park bench, legs crossed, looking at the camera:1.2), park, golden hour", $body),
  @("wearing a pink lace lingerie set, (lying on her stomach on her bed, propped up on her elbows, looking up at the camera:1.3), cleavage, legs bent up behind her, white bed sheets, luxury bedroom, soft window light", $body),
  @("wearing a green bikini, (standing in a swimming pool, water up to her waist, back view, looking back over her shoulder:1.2), sunny day", $body)
)
$ids = @()
for ($i = 0; $i -lt $tests.Count; $i++) {
  $pos = (@($look, $tests[$i][1], $tests[$i][0]) | ? { $_ }) -join ", "
  $pos += ", 85mm photo, sharp focus, detailed skin texture"
  $g = @{
    "1" = @{ class_type = "CheckpointLoaderSimple"; inputs = @{ ckpt_name = "lustify_v9_zenith_sdxl.safetensors" } }
    "2" = @{ class_type = "LoraLoader"; inputs = @{ model = @("1", 0); clip = @("1", 1); lora_name = "noirhx_v2.safetensors"; strength_model = $Strength; strength_clip = $Strength } }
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
