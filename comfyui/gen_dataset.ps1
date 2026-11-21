# Generates the nyrahx LoRA training set through the local ComfyUI API (127.0.0.1:8000).
# Each image is saved with a caption .txt into C:\comfyui\input\nyrahx_dataset for LoadImageTextDataSetFromFolder.
param([int]$Count = 40, [string]$Folder = "nyrahx_dataset", [int[]]$Only = @(), [int]$Seed = 5000)
$ErrorActionPreference = "Stop"
$base = "http://127.0.0.1:8000"
$dst = "C:\comfyui\input\$Folder"
New-Item -ItemType Directory -Force $dst | Out-Null

$face = "beautiful 28 year old Black woman, African American, adult, (warm medium-deep brown skin, natural matte skin, even skin tone:1.35), voluminous shoulder-length dark brown curly hair, brown eyes, full plump lips, soft rose lipstick, natural glowing makeup"
$bodyRear = "curvy figure, (big natural breasts with natural teardrop shape:1.15), slim waist, natural proportionate hips, (very round full bubble butt sticking out, high and lifted, thick athletic thighs:1.3), toned body"
$bodyFront = "curvy figure, (big natural breasts with natural teardrop shape:1.15), slim waist, natural proportionate hips, (round full bubble butt, thick athletic thighs:1.1), toned body"
$neg = "(face asymmetry, eyes asymmetry, deformed eyes), (oversized hips, flat butt, saggy butt, exaggerated cartoon curves, bbw:1.3), (fake breasts, breast implants, round augmented breasts:1.3), teen, young-looking, childlike, old, wrinkles, (light skin, pale skin, fair skin, tan skin, olive skin:1.4), (latex, bodysuit, body paint, chocolate, shiny plastic skin, oiled skin:1.4), cartoon, anime, 3d render, plastic skin, blurry, lowres, bad anatomy, bad hands, extra fingers, extra limbs, watermark, text, logo"

# [pose text, rear?, close-up?]
$poses = @(
  @("close-up portrait, head and shoulders, facing the camera, soft smile", $false, $true),
  @("close-up portrait, head and shoulders, three-quarter view, looking at the camera", $false, $true),
  @("close-up portrait, side profile", $false, $true),
  @("close-up portrait, laughing, looking away", $false, $true),
  @("full body, standing, facing the camera, arms relaxed", $false, $false),
  @("full body, standing, three-quarter view, hand on hip, looking at the camera", $false, $false),
  @("full body, standing, side profile view", $false, $false),
  @("full body, standing, back view, seen from behind, looking back over her shoulder", $true, $false),
  @("cowboy shot from behind, looking back over her shoulder", $true, $false),
  @("sitting on the edge of a bed, legs crossed, looking at the camera", $false, $false),
  @("lying on her side, propped up on one elbow, looking at the camera", $false, $false),
  @("kneeling, seen from behind, looking back over her shoulder", $true, $false),
  @("upper body, leaning forward slightly, looking at the camera", $false, $false),
  @("walking toward the camera, full body", $false, $false)
)
$outfits = @("nude", "black lace lingerie", "red bikini", "fitted white tank top and blue jeans", "tight black mini dress", "nude", "white satin robe, open", "beige yoga leggings and sports bra", "nude", "silk slip dress")
$settings = @("luxury bedroom, soft window light", "plain light grey studio backdrop, soft studio lighting", "sunny beach, golden hour", "modern living room at night, warm lamps", "hotel bathroom, soft light", "rooftop terrace at sunset", "plain white studio backdrop, high-key lighting")

$jobs = @()
for ($i = 0; $i -lt $Count; $i++) {
  if ($Only.Count -and ($Only -notcontains $i)) { continue }
  $p = $poses[$i % $poses.Count]
  $o = $outfits[($i * 3) % $outfits.Count]
  $s = $settings[($i * 5) % $settings.Count]
  if ($p[2]) { $o = @("nude", "black lace bra", "white tank top", "gold hoop earrings")[$i % 4] }
  $body = if ($p[2]) { "" } elseif ($p[1]) { $bodyRear } else { $bodyFront }
  $pos = ("photo of a $face, $body, $o," -replace ", ,", ",") + " $($p[0]), $s, 85mm photo, sharp focus, detailed skin texture"
  $cap = "nyrahx woman, $o, $($p[0]), $s"
  $graph = @{
    "1" = @{ class_type = "CheckpointLoaderSimple"; inputs = @{ ckpt_name = "lustify_v9_zenith_sdxl.safetensors" } }
    "2" = @{ class_type = "IPAdapterUnifiedLoader"; inputs = @{ model = @("1", 0); preset = "PLUS FACE (portraits)" } }
    "3" = @{ class_type = "LoadImage"; inputs = @{ image = "her_face.png" } }
    "4" = @{ class_type = "IPAdapter"; inputs = @{ model = @("2", 0); ipadapter = @("2", 1); image = @("3", 0); weight = 0.85; start_at = 0.3; end_at = 0.9; weight_type = "standard" } }
    "5" = @{ class_type = "CLIPTextEncode"; inputs = @{ clip = @("1", 1); text = $pos } }
    "6" = @{ class_type = "CLIPTextEncode"; inputs = @{ clip = @("1", 1); text = $neg } }
    "7" = @{ class_type = "EmptyLatentImage"; inputs = @{ width = 832; height = 1216; batch_size = 1 } }
    "8" = @{ class_type = "KSampler"; inputs = @{ model = @("4", 0); positive = @("5", 0); negative = @("6", 0); latent_image = @("7", 0); seed = $Seed + $i; steps = 30; cfg = 4.5; sampler_name = "dpmpp_2m_sde"; scheduler = "karras"; denoise = 1 } }
    "9" = @{ class_type = "VAEDecode"; inputs = @{ samples = @("8", 0); vae = @("1", 2) } }
    "10" = @{ class_type = "SaveImage"; inputs = @{ images = @("9", 0); filename_prefix = ("character/" + $Folder + "/nyrahx_{0:D2}" -f $i) } }
  }
  $body2 = @{ prompt = $graph; client_id = "claude-dataset" } | ConvertTo-Json -Depth 10
  $r = Invoke-RestMethod -Uri "$base/prompt" -Method Post -Body $body2 -ContentType "application/json"
  $jobs += @{ id = $r.prompt_id; n = $i; cap = $cap }
}
"queued $($jobs.Count)"

$t0 = Get-Date
$done = @{}
while ($done.Count -lt $jobs.Count -and ((Get-Date) - $t0).TotalMinutes -lt 55) {
  Start-Sleep 10
  foreach ($j in $jobs) {
    if ($done.ContainsKey($j.id)) { continue }
    $h = Invoke-RestMethod "$base/history/$($j.id)"
    if (-not $h.$($j.id)) { continue }
    $e = $h.$($j.id)
    $done[$j.id] = $e.status.status_str
    if ($e.status.status_str -ne "success") { "FAILED $($j.n)"; continue }
    $img = $e.outputs."10".images[0]
    $src = Join-Path (Join-Path "C:\comfyui\output" $img.subfolder) $img.filename
    $name = "nyrahx_{0:D2}" -f $j.n
    Copy-Item $src (Join-Path $dst "$name.png") -Force
    Set-Content -Path (Join-Path $dst "$name.txt") -Value $j.cap -Encoding UTF8
  }
}
"done $($done.Count) of $($jobs.Count) in $([math]::Round(((Get-Date) - $t0).TotalMinutes,1)) min; failed: $(($done.Values | ? { $_ -ne 'success' }).Count)"
"files in dataset: " + (Get-ChildItem $dst -Filter *.png).Count
