# Black battle tank with a red cobra emblem (fan-art of the Cobra insignia). RealVisXL, landscape, one image per seed.
# SDXL cannot draw an exact logo: it gives a cobra-style emblem. For the exact sign, put a logo PNG in C:\comfyui\input and composite/inpaint it.
param([int[]]$Seeds = @(101, 505, 606, 707), [string]$Tag = "v2",
  [string]$Scene = "on a scorched battlefield at dusk, smoke and burning wreckage behind it, dramatic low angle")
$base = "http://127.0.0.1:8000"
$pos = "photo of a menacing futuristic heavy battle tank, matte black armor, all black paint, angular aggressive armor plates, massive long cannon, " +
  "small red circular emblem decal on the turret side, military insignia, evil army, $Scene, " +
  "cinematic lighting, highly detailed, sharp focus, 35mm photo, weathered metal, mud on the tracks"
$neg = "(snake, serpent, reptile, animal, creature:1.4), (red armor, red paint, red tank:1.3), cartoon, anime, toy, plastic, green camouflage, desert camo, bright colors, people, soldiers, blurry, lowres, deformed, watermark, signature, text, letters"
$ids = @()
foreach ($s in $Seeds) {
  $g = @{
    "1" = @{ class_type = "CheckpointLoaderSimple"; inputs = @{ ckpt_name = "RealVisXL_V5.0_fp16.safetensors" } }
    "5" = @{ class_type = "CLIPTextEncode"; inputs = @{ clip = @("1", 1); text = $pos } }
    "6" = @{ class_type = "CLIPTextEncode"; inputs = @{ clip = @("1", 1); text = $neg } }
    "7" = @{ class_type = "EmptyLatentImage"; inputs = @{ width = 1216; height = 832; batch_size = 1 } }
    "8" = @{ class_type = "KSampler"; inputs = @{ model = @("1", 0); positive = @("5", 0); negative = @("6", 0); latent_image = @("7", 0); seed = $s; steps = 30; cfg = 5; sampler_name = "dpmpp_2m_sde"; scheduler = "karras"; denoise = 1 } }
    "9" = @{ class_type = "VAEDecode"; inputs = @{ samples = @("8", 0); vae = @("1", 2) } }
    "10" = @{ class_type = "SaveImage"; inputs = @{ images = @("9", 0); filename_prefix = "tank/$Tag/s$s" } }
  }
  $ids += (Invoke-RestMethod -Uri "$base/prompt" -Method Post -Body (@{ prompt = $g; client_id = "claude-tank" } | ConvertTo-Json -Depth 10) -ContentType "application/json").prompt_id
}
foreach ($id in $ids) { for ($t = 0; $t -lt 120; $t++) { $hh = Invoke-RestMethod "$base/history/$id"; if ($hh.$id) { "$id $($hh.$id.status.status_str)"; break }; Start-Sleep 5 } }
& C:\comfyui\contact_sheet.ps1 -Dir "C:\comfyui\output\tank\$Tag" -Out "C:\comfyui\output\tank_${Tag}_sheet.jpg" -Cols 2 -W 600
