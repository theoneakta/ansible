# Renders 4 test scenes with the 05_nyrahx recipe (wf05_api.json) plus a LoRA between the checkpoint and the rest.
param([string]$Lora = "nyrahx_v2.safetensors", [double]$Strength = 0.6, [string]$Prefix = "v2_wf05", [int]$Seed = 7101)
$ErrorActionPreference = "Stop"
$base = "http://127.0.0.1:8000"
$front = "slim thick figure, (slim waist, flat toned stomach:1.2), (big natural breasts with natural teardrop shape:1.1), curvy hips, (round full bubble butt, thick toned thighs:1.1), fit athletic body"
$rear = "slim thick figure, (slim waist, flat toned stomach:1.2), (big natural breasts with natural teardrop shape:1.1), curvy hips, (very round full bubble butt sticking out, high and lifted, thick toned thighs:1.3), fit athletic body"
$items = @(
  @("portrait", "", "gold hoop earrings, bare shoulders, close-up portrait, head and shoulders, facing the camera, soft smile, plain light grey studio backdrop, soft studio lighting"),
  @("front", $front, "fitted white tank top and blue jeans, full body, standing, three-quarter view, hand on hip, looking at the camera, modern living room at night, warm lamps"),
  @("back", $rear, "red bikini, full body, standing, back view, seen from behind, looking back over her shoulder, sunny beach, golden hour"),
  @("bed", $front, "black lace lingerie, sitting on the edge of a bed, legs crossed, looking at the camera, luxury bedroom, soft window light")
)
$ids = @()
for ($i = 0; $i -lt $items.Count; $i++) {
  $b = Get-Content C:\comfyui\wf05_api.json -Raw | ConvertFrom-Json
  $g = $b.prompt
  $g | Add-Member -NotePropertyName "20" -NotePropertyValue ([pscustomobject]@{ class_type = "LoraLoader"; inputs = @{ model = @("1", 0); clip = @("1", 1); lora_name = $Lora; strength_model = $Strength; strength_clip = $Strength } })
  foreach ($p in $g.PSObject.Properties) {
    if ($p.Name -eq "20") { continue }
    $in = $p.Value.inputs
    foreach ($k in @("model", "clip")) {
      if ($in.PSObject.Properties[$k] -and $in.$k -is [array] -and "$($in.$k[0])" -eq "1") { $in.$k = @("20", $(if ($k -eq "model") { 0 } else { 1 })) }
    }
  }
  if ($items[$i][1]) { $g."6".inputs.value = $items[$i][1] }
  else { $g."9".inputs.string_a = @("5", 0); $g.PSObject.Properties.Remove("6"); $g.PSObject.Properties.Remove("8") }
  $g."7".inputs.value = "nyrahx woman, " + $items[$i][2] + ", 85mm photo, sharp focus, detailed skin texture"
  $g."13".inputs.seed = $Seed + $i
  $g."15".inputs.filename_prefix = "character/$Prefix/" + ("{0:D2}_" -f $i) + $items[$i][0]
  $ids += (Invoke-RestMethod -Uri "$base/prompt" -Method Post -Body ($b | ConvertTo-Json -Depth 20) -ContentType "application/json").prompt_id
}
$t0 = Get-Date
foreach ($id in $ids) {
  while ((Get-Date) - $t0 -lt [TimeSpan]::FromMinutes(15)) {
    $h = Invoke-RestMethod "$base/history/$id"
    if ($h.$id) { $h.$id.status.status_str + " " + $id + " " + $h.$id.outputs."15".images[0].filename; break }
    Start-Sleep 5
  }
}
