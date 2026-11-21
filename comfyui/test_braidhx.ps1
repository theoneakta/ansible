# Test-renders models\loras\braidhx_v1.safetensors: Lustify + LoRA only (no face reference) + FaceDetailer,
# 4 scenes not in the training set, at each strength in -Strengths. Sheet: output\braidhx_$Tag_sheet.jpg (rows = strengths).
param([double[]]$Strengths = @(0.6, 0.8, 1.0), [int]$Seed = 17000, [string]$Tag = "v1test", [string]$Lora = "braidhx_v1.safetensors", [double]$Face = 0, [double]$DDenoise = 0.4, [int]$Guide = 768)
$ErrorActionPreference = "Stop"
$base = "http://127.0.0.1:8000"
$out = "C:\comfyui\output\character\braidhx_$Tag"; if (Test-Path $out) { Remove-Item $out -Recurse -Force }
$look = "photo of braidhx woman, (27 years old adult woman:1.2), African American woman, (very dark skin:1.3), two long braids, gold hoop earrings"
$body = "slim thick figure, slim waist, round butt, full natural breasts, natural proportions"
$neg = "(teen, young-looking, childlike:1.4), (old, middle-aged, wrinkles:1.3), (light skin, pale skin, tan skin:1.4), (loose hair, straight hair, blonde hair:1.3), (giant breasts, fake breasts, huge butt, exaggerated curves:1.35), (genitals, spread legs:1.5), (collar, choker:1.2), (oiled skin, plastic skin:1.3), corn, cartoon, anime, 3d render, blurry, lowres, bad anatomy, bad hands, extra fingers, (extra legs, three legs, extra limbs, fused legs:1.4), watermark, text"
$negClothed = "(nude, topless, bare breasts, nipples, naked, bottomless:1.6), "
$tests = @(
  @("close-up portrait, head and shoulders, facing the camera, flirty smile, wearing a red turtleneck sweater, cafe, daylight", "", $true),
  @("(fully clothed:1.3), wearing a white ribbed cropped t-shirt and light blue frayed denim cut-off shorts, (full body, standing, three-quarter view, hand on hip, looking at the camera:1.25), retro 90s apartment, warm light", $body, $true),
  @("wearing a pink lace lingerie set, (lying on her stomach on a bed, propped up on her elbows, looking up at the camera:1.3), legs bent up behind her, white bed sheets, soft window light", $body, $true),
  @("wearing a green bikini, (standing in a swimming pool, water up to her waist, back view, looking back over her shoulder:1.25), sunny day", $body, $true)
)
$ids = @()
foreach ($st in $Strengths) { for ($i = 0; $i -lt $tests.Count; $i++) {
  $pos = (@($look, $tests[$i][1], $tests[$i][0]) | ? { $_ }) -join ", "
  $pos += ", 85mm photo, sharp focus, detailed skin texture"
  $n = $(if ($tests[$i][2]) { $negClothed } else { "" }) + $neg
  $g = @{
    "1" = @{ class_type = "CheckpointLoaderSimple"; inputs = @{ ckpt_name = "lustify_v9_zenith_sdxl.safetensors" } }
    "2" = @{ class_type = "LoraLoader"; inputs = @{ model = @("1", 0); clip = @("1", 1); lora_name = $Lora; strength_model = $st; strength_clip = $st } }
    "5" = @{ class_type = "CLIPTextEncode"; inputs = @{ clip = @("2", 1); text = $pos } }
    "6" = @{ class_type = "CLIPTextEncode"; inputs = @{ clip = @("2", 1); text = $n } }
    "7" = @{ class_type = "EmptyLatentImage"; inputs = @{ width = 832; height = 1216; batch_size = 1 } }
    "8" = @{ class_type = "KSampler"; inputs = @{ model = @("2", 0); positive = @("5", 0); negative = @("6", 0); latent_image = @("7", 0); seed = $Seed + $i; steps = 30; cfg = 4.5; sampler_name = "dpmpp_2m_sde"; scheduler = "karras"; denoise = 1 } }
    "9" = @{ class_type = "VAEDecode"; inputs = @{ samples = @("8", 0); vae = @("1", 2) } }
    "d1" = @{ class_type = "UltralyticsDetectorProvider"; inputs = @{ model_name = "bbox/face_yolov8m.pt" } }
    "d3" = @{ class_type = "CLIPTextEncode"; inputs = @{ clip = @("2", 1); text = "close-up photo of the face of $look, beautiful detailed face, detailed eyes, defined eyelashes, detailed full lips, symmetrical eyes, detailed skin texture, sharp focus" } }
    "d2" = @{ class_type = "FaceDetailer"; inputs = @{ image = @("9", 0); model = @("2", 0); clip = @("2", 1); vae = @("1", 2);
      guide_size = $Guide; guide_size_for = $true; max_size = [math]::Max(1024, $Guide); seed = $Seed + $i; steps = 25; cfg = 4.5; sampler_name = "dpmpp_2m_sde"; scheduler = "karras";
      positive = @("d3", 0); negative = @("6", 0); denoise = $DDenoise; feather = 5; noise_mask = $true; force_inpaint = $true;
      bbox_threshold = 0.5; bbox_dilation = 10; bbox_crop_factor = 3.0; sam_detection_hint = "center-1"; sam_dilation = 0; sam_threshold = 0.93;
      sam_bbox_expansion = 0; sam_mask_hint_threshold = 0.7; sam_mask_hint_use_negative = "False"; drop_size = 10; bbox_detector = @("d1", 0); wildcard = ""; cycle = 1 } }
    "10" = @{ class_type = "SaveImage"; inputs = @{ images = @("d2", 0); filename_prefix = ("character/braidhx_$Tag/s{0:D2}_t$i" -f [int]($st * 10)) } }
  }
  if ($Face -gt 0) {
    $g["ia"] = @{ class_type = "IPAdapterUnifiedLoader"; inputs = @{ model = @("2", 0); preset = "PLUS FACE (portraits)" } }
    $g["ib"] = @{ class_type = "LoadImage"; inputs = @{ image = "braids2_face.png" } }
    $g["ic"] = @{ class_type = "IPAdapter"; inputs = @{ model = @("ia", 0); ipadapter = @("ia", 1); image = @("ib", 0); weight = $Face; start_at = 0.2; end_at = 0.9; weight_type = "standard" } }
    $g["8"].inputs.model = @("ic", 0); $g["d2"].inputs.model = @("ic", 0)
  }
  $ids += (Invoke-RestMethod -Uri "$base/prompt" -Method Post -Body (@{ prompt = $g; client_id = "claude-test" } | ConvertTo-Json -Depth 10) -ContentType "application/json").prompt_id
} }
foreach ($id in $ids) { for ($t = 0; $t -lt 200; $t++) { $h = Invoke-RestMethod "$base/history/$id"; if ($h.$id) { $h.$id.status.status_str; break }; Start-Sleep 5 } }
& C:\comfyui\contact_sheet.ps1 -Dir $out -Out "C:\comfyui\output\braidhx_$($Tag)_sheet.jpg" -Cols 4 -W 300
