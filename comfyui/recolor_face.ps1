# Re-renders the cropped face 4 with a milk-chocolate skin tone at several img2img strengths.
param([string]$Src = "her_face_crop.png", [string]$Prefix = "face_choc", [double[]]$Strengths = @(0.45, 0.55, 0.65))
$ErrorActionPreference = "Stop"
$base = "http://127.0.0.1:8000"
$pos = "close-up portrait photo of a beautiful 28 year old Black woman, adult, (warm milk-chocolate brown skin, medium-deep brown complexion, even skin tone:1.4), voluminous dark brown curly hair, brown eyes, full plump lips, glossy rose lipstick, winged eyeliner, soft glam makeup, soft natural light, 85mm photo, sharp focus, detailed skin texture"
$neg = "(light skin, pale skin, fair skin, tan skin, olive skin:1.4), (very dark skin, black skin:1.1), teen, childlike, old, wrinkles, cartoon, 3d render, plastic skin, blurry, lowres, watermark, text"
$jobs = @()
foreach ($d in $Strengths) {
  $tag = ([string]$d).Replace("0.", "")
  $g = @{
    "1" = @{ class_type = "CheckpointLoaderSimple"; inputs = @{ ckpt_name = "lustify_v9_zenith_sdxl.safetensors" } }
    "2" = @{ class_type = "IPAdapterUnifiedLoader"; inputs = @{ model = @("1", 0); preset = "PLUS FACE (portraits)" } }
    "3" = @{ class_type = "LoadImage"; inputs = @{ image = $Src } }
    "4" = @{ class_type = "IPAdapter"; inputs = @{ model = @("2", 0); ipadapter = @("2", 1); image = @("3", 0); weight = 0.6; start_at = 0.2; end_at = 1; weight_type = "standard" } }
    "5" = @{ class_type = "CLIPTextEncode"; inputs = @{ clip = @("1", 1); text = $pos } }
    "6" = @{ class_type = "CLIPTextEncode"; inputs = @{ clip = @("1", 1); text = $neg } }
    "11" = @{ class_type = "ImageScale"; inputs = @{ image = @("3", 0); upscale_method = "lanczos"; width = 1024; height = 1024; crop = "disabled" } }
    "7" = @{ class_type = "VAEEncode"; inputs = @{ pixels = @("11", 0); vae = @("1", 2) } }
    "8" = @{ class_type = "KSampler"; inputs = @{ model = @("4", 0); positive = @("5", 0); negative = @("6", 0); latent_image = @("7", 0); seed = 808; steps = 30; cfg = 5; sampler_name = "dpmpp_2m_sde"; scheduler = "karras"; denoise = $d } }
    "9" = @{ class_type = "VAEDecode"; inputs = @{ samples = @("8", 0); vae = @("1", 2) } }
    "10" = @{ class_type = "SaveImage"; inputs = @{ images = @("9", 0); filename_prefix = "character/$($Prefix)_$tag" } }
  }
  $r = Invoke-RestMethod -Uri "$base/prompt" -Method Post -Body (@{ prompt = $g; client_id = "claude-test" } | ConvertTo-Json -Depth 10) -ContentType "application/json"
  $jobs += $r.prompt_id
}
$t0 = Get-Date
foreach ($id in $jobs) {
  while ((Get-Date) - $t0 -lt [TimeSpan]::FromMinutes(5)) {
    $h = Invoke-RestMethod "$base/history/$id"
    if ($h.$id) { "status " + $h.$id.status.status_str + " " + $h.$id.outputs."10".images[0].filename; break }
    Start-Sleep 3
  }
}
