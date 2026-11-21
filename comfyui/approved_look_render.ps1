$ErrorActionPreference = "Stop"
$base = "http://127.0.0.1:8000"
$desc = "photo of a beautiful 28 year old woman, adult, warm medium-dark brown skin, curvy figure, (big natural breasts with natural teardrop shape:1.15), slim waist, natural proportionate hips, (very round full bubble butt sticking out, high and lifted, thick athletic thighs:1.3), toned body, voluminous shoulder-length dark brown curly hair, warm soft smile, natural glowing makeup, brown eyes, full plump lips, soft rose lipstick, wearing a form-fitting white ribbed tank top and tight beige yoga leggings, plain light grey studio backdrop, soft even studio lighting, 85mm photo, sharp focus, detailed skin texture"
$neg = "(face asymmetry, eyes asymmetry, deformed eyes), (oversized hips, flat butt, saggy butt, exaggerated cartoon curves, bbw:1.3), (fake breasts, breast implants, round augmented breasts:1.3), teen, young-looking, childlike, old, wrinkles, cartoon, anime, 3d render, plastic skin, blurry, lowres, bad anatomy, bad hands, extra fingers, extra limbs, watermark, text, logo"
$poses = [ordered]@{
  front = "full body, standing straight, facing the camera, arms relaxed at her sides"
  threequarter = "full body, standing, three-quarter front view, body turned 45 degrees to the side, hand on hip, looking at the camera"
  back = "full body, standing, back view, seen from behind, looking back over her shoulder"
}
$p = @{
  "1" = @{ class_type = "CheckpointLoaderSimple"; inputs = @{ ckpt_name = "lustify_v9_zenith_sdxl.safetensors" } }
  "2" = @{ class_type = "IPAdapterUnifiedLoader"; inputs = @{ model = @("1", 0); preset = "PLUS FACE (portraits)" } }
  "3" = @{ class_type = "LoadImage"; inputs = @{ image = "her_face.png" } }
  "4" = @{ class_type = "IPAdapter"; inputs = @{ model = @("2", 0); ipadapter = @("2", 1); image = @("3", 0); weight = 0.7; start_at = 0; end_at = 0.8; weight_type = "standard" } }
  "6" = @{ class_type = "CLIPTextEncode"; inputs = @{ clip = @("1", 1); text = $neg } }
  "7" = @{ class_type = "EmptyLatentImage"; inputs = @{ width = 832; height = 1216; batch_size = 1 } }
}
$i = 10
foreach ($k in $poses.Keys) {
  $p["$i"] = @{ class_type = "CLIPTextEncode"; inputs = @{ clip = @("1", 1); text = "$desc, " + $poses[$k] } }
  $p["$($i+1)"] = @{ class_type = "KSampler"; inputs = @{ model = @("4", 0); positive = @("$i", 0); negative = @("6", 0); latent_image = @("7", 0); seed = 4444; steps = 30; cfg = 4.5; sampler_name = "dpmpp_2m_sde"; scheduler = "karras"; denoise = 1 } }
  $p["$($i+2)"] = @{ class_type = "VAEDecode"; inputs = @{ samples = @("$($i+1)", 0); vae = @("1", 2) } }
  $p["$($i+3)"] = @{ class_type = "SaveImage"; inputs = @{ images = @("$($i+2)", 0); filename_prefix = "character/body_$k" } }
  $i += 10
}
$body = @{ prompt = $p; client_id = "claude-test" } | ConvertTo-Json -Depth 10
try { $r = Invoke-RestMethod -Uri "$base/prompt" -Method Post -Body $body -ContentType "application/json" }
catch { "SUBMIT FAILED: " + $_.Exception.Message; if ($_.ErrorDetails) { $_.ErrorDetails.Message }; exit 1 }
$id = $r.prompt_id
$t0 = Get-Date
while ((Get-Date) - $t0 -lt [TimeSpan]::FromMinutes(8)) {
  Start-Sleep 5
  $h = Invoke-RestMethod "$base/history/$id"
  if ($h.$id) {
    "status: " + $h.$id.status.status_str
    foreach ($m in $h.$id.status.messages) { if ($m[0] -match "error") { $m[1] | ConvertTo-Json -Depth 5 } }
    foreach ($o in $h.$id.outputs.PSObject.Properties) { foreach ($img in $o.Value.images) { "image: " + $img.filename } }
    exit 0
  }
}
"timeout"
