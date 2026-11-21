# Tests the trained nyrahx LoRA on Lustify with the trigger word. -Face <weight> adds IP-Adapter PLUS FACE with input\her_face.png.
param([string]$Lora = "nyrahx_v1.safetensors", [double]$Strength = 0.9, [string]$Prefix = "lora_test", [string]$Extra = "", [string]$ExtraNeg = "", [double]$Face = 0, [string]$Trigger = "nyrahx")
$ErrorActionPreference = "Stop"
$base = "http://127.0.0.1:8000"
$neg = "teen, young-looking, childlike, old, wrinkles, (light skin, pale skin:1.2), cartoon, anime, 3d render, plastic skin, blurry, lowres, bad anatomy, bad hands, extra fingers, extra limbs, watermark, text, logo"
$tests = [ordered]@{
  portrait = "photo of TRIGGER woman, gold hoop earrings, close-up portrait, head and shoulders, facing the camera, soft smile, plain light grey studio backdrop, soft studio lighting"
  front    = "photo of TRIGGER woman, fitted white tank top and blue jeans, full body, standing, three-quarter view, hand on hip, looking at the camera, modern living room at night, warm lamps"
  back     = "photo of TRIGGER woman, red bikini, full body, standing, back view, seen from behind, looking back over her shoulder, sunny beach, golden hour"
  bed      = "photo of TRIGGER woman, black lace lingerie, sitting on the edge of a bed, legs crossed, looking at the camera, luxury bedroom, soft window light"
}
$g = @{
  "1" = @{ class_type = "CheckpointLoaderSimple"; inputs = @{ ckpt_name = "lustify_v9_zenith_sdxl.safetensors" } }
  "2" = @{ class_type = "LoraLoader"; inputs = @{ model = @("1", 0); clip = @("1", 1); lora_name = $Lora; strength_model = $Strength; strength_clip = $Strength } }
  "6" = @{ class_type = "CLIPTextEncode"; inputs = @{ clip = @("2", 1); text = ($neg + $ExtraNeg) } }
  "7" = @{ class_type = "EmptyLatentImage"; inputs = @{ width = 832; height = 1216; batch_size = 1 } }
}
$m = @("2", 0)
if ($Face -gt 0) {
  $g["3"] = @{ class_type = "IPAdapterUnifiedLoader"; inputs = @{ model = @("2", 0); preset = "PLUS FACE (portraits)" } }
  $g["4"] = @{ class_type = "LoadImage"; inputs = @{ image = "her_face.png" } }
  $g["5"] = @{ class_type = "IPAdapter"; inputs = @{ model = @("3", 0); ipadapter = @("3", 1); image = @("4", 0); weight = $Face; start_at = 0.3; end_at = 0.9; weight_type = "standard" } }
  $m = @("5", 0)
}
$i = 10; $s = 7001
foreach ($k in $tests.Keys) {
  $g["$i"] = @{ class_type = "CLIPTextEncode"; inputs = @{ clip = @("2", 1); text = $tests[$k].Replace("TRIGGER", $Trigger) + $Extra + ", 85mm photo, sharp focus, detailed skin texture" } }
  $g["$($i+1)"] = @{ class_type = "KSampler"; inputs = @{ model = $m; positive = @("$i", 0); negative = @("6", 0); latent_image = @("7", 0); seed = $s; steps = 30; cfg = 4.5; sampler_name = "dpmpp_2m_sde"; scheduler = "karras"; denoise = 1 } }
  $g["$($i+2)"] = @{ class_type = "VAEDecode"; inputs = @{ samples = @("$($i+1)", 0); vae = @("1", 2) } }
  $g["$($i+3)"] = @{ class_type = "SaveImage"; inputs = @{ images = @("$($i+2)", 0); filename_prefix = "character/$($Prefix)_$k" } }
  $i += 10; $s++
}
try { $r = Invoke-RestMethod -Uri "$base/prompt" -Method Post -Body (@{ prompt = $g; client_id = "claude-test" } | ConvertTo-Json -Depth 10) -ContentType "application/json" }
catch { "SUBMIT FAILED: " + $_.Exception.Message; if ($_.ErrorDetails) { $_.ErrorDetails.Message }; exit 1 }
$id = $r.prompt_id; $t0 = Get-Date
while ((Get-Date) - $t0 -lt [TimeSpan]::FromMinutes(10)) {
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
