# Recipe of noir_s08_front (the look the user wants): Lustify + noirhx_v1 at 0.8, seed 7002, short prompt, no body words.
# Same seed + same room words keep her and the room; only the outfit/pose text changes.
param([int]$Seed = 7002, [string]$Tag = "s08recipe", [string[]]$Scenes = @(
  "fitted white tank top and blue jeans, full body, standing, three-quarter view, hand on hip, looking at the camera",
  "black lace bra and black lace panties, full body, standing, three-quarter view, hand on hip, looking at the camera",
  "black lace bra and black lace panties, full body, standing, facing the camera, arms relaxed, looking at the camera",
  "black lace bra and black lace panties, full body, standing, back view, seen from behind, looking back over her shoulder"))
$base = "http://127.0.0.1:8000"
$neg = "teen, young-looking, childlike, old, wrinkles, (light skin, pale skin:1.2), cartoon, anime, 3d render, plastic skin, blurry, lowres, bad anatomy, bad hands, extra fingers, extra limbs, watermark, text, logo"
$ids = @()
for ($i = 0; $i -lt $Scenes.Count; $i++) {
  $pos = "photo of noirhx woman, $($Scenes[$i]), modern living room at night, warm lamps, 85mm photo, sharp focus, detailed skin texture"
  $g = @{
    "1" = @{ class_type = "CheckpointLoaderSimple"; inputs = @{ ckpt_name = "lustify_v9_zenith_sdxl.safetensors" } }
    "2" = @{ class_type = "LoraLoader"; inputs = @{ model = @("1", 0); clip = @("1", 1); lora_name = "noirhx_v1.safetensors"; strength_model = 0.8; strength_clip = 0.8 } }
    "5" = @{ class_type = "CLIPTextEncode"; inputs = @{ clip = @("2", 1); text = $pos } }
    "6" = @{ class_type = "CLIPTextEncode"; inputs = @{ clip = @("2", 1); text = $neg } }
    "7" = @{ class_type = "EmptyLatentImage"; inputs = @{ width = 832; height = 1216; batch_size = 1 } }
    "8" = @{ class_type = "KSampler"; inputs = @{ model = @("2", 0); positive = @("5", 0); negative = @("6", 0); latent_image = @("7", 0); seed = $Seed; steps = 30; cfg = 4.5; sampler_name = "dpmpp_2m_sde"; scheduler = "karras"; denoise = 1 } }
    "9" = @{ class_type = "VAEDecode"; inputs = @{ samples = @("8", 0); vae = @("1", 2) } }
    "10" = @{ class_type = "SaveImage"; inputs = @{ images = @("9", 0); filename_prefix = "character/noirhx_$Tag/r$i" } }
  }
  $ids += (Invoke-RestMethod -Uri "$base/prompt" -Method Post -Body (@{ prompt = $g; client_id = "claude-recipe" } | ConvertTo-Json -Depth 10) -ContentType "application/json").prompt_id
}
foreach ($id in $ids) { for ($t = 0; $t -lt 120; $t++) { $hh = Invoke-RestMethod "$base/history/$id"; if ($hh.$id) { "$id $($hh.$id.status.status_str)"; break }; Start-Sleep 5 } }
& C:\comfyui\contact_sheet.ps1 -Dir "C:\comfyui\output\character\noirhx_$Tag" -Out "C:\comfyui\output\noirhx_${Tag}_sheet.jpg" -Cols 4 -W 300
