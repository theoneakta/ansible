# Renders full-body standing start pictures of noirhx (LoRA noirhx_v2 at 0.6 + FaceDetailer) for a Wan video,
# then a contact sheet. Portrait 832x1216 (same shape as the 480x704 video).
param([int]$Count = 6, [int]$Seed = 9600, [string]$Tag = "v2start",
  [string]$Scene = "wearing a fitted white tank top and dark blue high-waisted jeans, barefoot, (standing in the middle of the room, full body shot, head to toe, facing the camera, arms relaxed at her sides:1.3), confident smile, modern living room, soft daylight")
$ErrorActionPreference = "Stop"
$base = "http://127.0.0.1:8000"
$look = "photo of noirhx woman, (beautiful adult woman, 28 years old:1.2), youthful glowing skin, glam makeup, nude glossy lips, Black woman, deep dark brown skin, long sleek straight black hair, middle part"
$look += ", (high cheekbones, full luscious lips, almond-shaped eyes:1.2)"
$body = "(slim thick figure:1.2), slim waist, flat toned stomach, (big natural breasts:1.2), natural hips, (round firm butt sticking out, arched lower back:1.25), toned thighs, natural proportions"
$neg = "(old, middle-aged, wrinkles, aged skin, dark lipstick:1.3), (giant breasts, fake breasts, exaggerated curves, oversized butt, very wide hips, huge thighs, plastic surgery body:1.4), (small breasts, flat butt, skinny:1.2), (thin lips:1.2), (teen, young-looking, childlike:1.4), (curly hair, short hair:1.3), (oiled skin, shiny plastic skin:1.3), (choker, necklace:1.3), (nude, topless, naked, bare breasts, bottomless, no pants, bare legs:1.5), (bony, underweight:1.1), (sitting, cropped, close-up:1.3), cartoon, anime, 3d render, blurry, lowres, bad anatomy, bad hands, extra fingers, extra limbs, watermark, text"
$pos = "$look, $body, $Scene, 85mm photo, sharp focus, detailed skin texture"
$ids = @()
for ($i = 0; $i -lt $Count; $i++) {
  $g = @{
    "1" = @{ class_type = "CheckpointLoaderSimple"; inputs = @{ ckpt_name = "lustify_v9_zenith_sdxl.safetensors" } }
    "2" = @{ class_type = "LoraLoader"; inputs = @{ model = @("1", 0); clip = @("1", 1); lora_name = "noirhx_v2.safetensors"; strength_model = 0.6; strength_clip = 0.6 } }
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
    "10" = @{ class_type = "SaveImage"; inputs = @{ images = @("d2", 0); filename_prefix = "character/noirhx_$Tag/s$i" } }
  }
  $r = Invoke-RestMethod -Uri "$base/prompt" -Method Post -Body (@{ prompt = $g; client_id = "claude-start" } | ConvertTo-Json -Depth 10) -ContentType "application/json"
  $ids += $r.prompt_id
}
foreach ($id in $ids) {
  for ($t = 0; $t -lt 120; $t++) { $hh = Invoke-RestMethod "$base/history/$id"; if ($hh.$id) { "$id $($hh.$id.status.status_str)"; break }; Start-Sleep 5 }
}
& C:\comfyui\contact_sheet.ps1 -Dir "C:\comfyui\output\character\noirhx_$Tag" -Out "C:\comfyui\output\noirhx_${Tag}_sheet.jpg" -Cols 3 -W 300
