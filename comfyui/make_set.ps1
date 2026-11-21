# Renders a themed set with the 05_nyrahx recipe (C:\comfyui\wf05_api.json as template).
param([string]$Theme = "mix", [int]$Seed = 9400, [string]$Prefix = "set2")
$ErrorActionPreference = "Stop"
$base = "http://127.0.0.1:8000"
$front = "slim thick figure, (slim waist, flat toned stomach:1.2), (big natural breasts with natural teardrop shape:1.2), curvy hips, (round full bubble butt, thick toned thighs:1.1), fit athletic body"
$rear = "slim thick figure, (slim waist, flat toned stomach:1.2), (big natural breasts with natural teardrop shape:1.2), curvy hips, (very round full bubble butt sticking out, high and lifted, thick toned thighs:1.3), fit athletic body"
$end = ", 85mm photo, sharp focus, detailed skin texture"
$themes = @{
  set1 = @(
    @("allfours", $rear, "nude, on all fours on a bed, doggystyle pose, arched back, seen from behind, looking back over her shoulder, luxury bedroom, soft window light"),
    @("allfours", $rear, "red bikini bottom, topless, on all fours on a beach towel, doggystyle pose, arched back, seen from behind, looking back over her shoulder, sunny beach, golden hour"),
    @("lean", $front, "black lace bra, leaning forward over a bed, deep cleavage, looking at the camera, luxury bedroom, soft window light"),
    @("lollipop", $front, "black lace lingerie, holding a pink lollipop, seductive look, upper body, sitting on a bed, luxury bedroom, soft window light")
  )
  liked = @(
    @("closeup", "", "white tank top, close-up portrait, head and shoulders, facing the camera, soft smile, plain light grey studio backdrop, soft studio lighting"),
    @("closeup", "", "white tank top, close-up portrait, head and shoulders, slight head tilt, soft smile, plain light grey studio backdrop, soft studio lighting"),
    @("closeup", "", "black lace bra, close-up portrait, head and shoulders, facing the camera, soft smile, luxury bedroom, soft window light"),
    @("closeup", "", "gold hoop earrings, bare shoulders, close-up portrait, three-quarter view, soft smile, plain light grey studio backdrop, soft studio lighting"),
    @("back", $rear, "red bikini, full body, standing, back view, seen from behind, looking back over her shoulder, sunny beach, golden hour"),
    @("back", $rear, "red bikini, full body, standing, back view, one hand in her hair, looking back over her shoulder, sunny beach, golden hour"),
    @("back", $rear, "white bikini, full body, standing, back view, looking back over her shoulder, tropical beach, golden hour"),
    @("back", $rear, "black lace lingerie, cowboy shot from behind, looking back over her shoulder, luxury bedroom by a large window, soft daylight"),
    @("back", $rear, "black bodysuit, cowboy shot from behind, looking back over her shoulder, rooftop terrace at sunset"),
    @("back", $rear, "nude, cowboy shot from behind, looking back over her shoulder, luxury bedroom by a large window, soft daylight"),
    @("lean", $front, "low-cut red dress, leaning forward toward the camera, deep cleavage, hands on her knees, seductive smile, modern living room at night, warm lamps"),
    @("lean", $front, "low-cut red dress, leaning forward, deep cleavage, one hand on her thigh, seductive smile, luxury bedroom, warm lamps"),
    @("lean", $front, "low-cut emerald green dress, leaning forward toward the camera, deep cleavage, hands on her knees, seductive smile, hotel suite at night, warm lamps"),
    @("lean", $front, "black lace bra, leaning forward on her hands on a bed, deep cleavage, looking at the camera, bright bedroom, soft window light"),
    @("lean", $front, "black lace bra and panties, leaning forward on her hands on a bed, deep cleavage, looking at the camera, plush white bedding, soft window light"),
    @("lean", $front, "red lace bra, leaning forward on her hands on a bed, deep cleavage, looking at the camera, bright bedroom, soft window light"),
    @("allfours", $rear, "black lace lingerie, on all fours on a bed, arched back, three-quarter rear view, looking back at the camera, bright bedroom, soft window light"),
    @("allfours", $rear, "red bikini, on all fours on a beach towel, arched back, seen from behind, looking back over her shoulder, sunny beach, golden hour"),
    @("lollipop", $front, "white tank top, holding a red lollipop near her face, soft smile, upper body, plain light grey studio backdrop, soft studio lighting"),
    @("lollipop", $front, "white crop top, holding a pink lollipop near her lips, playful smile, upper body, plain light grey studio backdrop, soft studio lighting")
  )
  mix = @(
    @("closeup", "", "white tank top, close-up portrait, head and shoulders, facing the camera, soft smile, plain light grey studio backdrop, soft studio lighting"),
    @("closeup", "", "gold hoop earrings, bare shoulders, close-up portrait, three-quarter view, looking at the camera, warm smile, hotel bathroom, soft light"),
    @("closeup", "", "black lace bra, close-up portrait, side profile, golden hour light, rooftop terrace at sunset"),
    @("closeup", "", "red bikini top, close-up portrait, laughing, looking away, sunny beach, golden hour"),
    @("front", $front, "tight black mini dress, full body, standing, facing the camera, hand on hip, modern living room at night, warm lamps"),
    @("front", $front, "nude, full body, standing, facing the camera, arms relaxed, plain light grey studio backdrop, soft studio lighting"),
    @("front", $front, "white satin robe, open, full body, standing in a doorway, looking at the camera, luxury bedroom, soft window light"),
    @("front", $front, "fitted white tank top and blue jeans, cowboy shot, three-quarter view, looking at the camera, city street, golden hour"),
    @("side", $front, "beige yoga leggings and sports bra, full body, standing, side profile view, looking at the camera, modern gym, bright light"),
    @("side", $front, "nude, full body, standing, side profile view, looking over her shoulder, hotel bathroom, soft light"),
    @("back", $rear, "red bikini, full body, standing, back view, seen from behind, looking back over her shoulder, sunny beach, golden hour"),
    @("back", $rear, "black lace thong, cowboy shot from behind, looking back over her shoulder, luxury bedroom, soft window light"),
    @("back", $rear, "nude, full body, standing, back view, looking back over her shoulder, plain white studio backdrop, high-key lighting"),
    @("allfours", $rear, "black lace lingerie, on all fours on a bed, doggystyle pose, arched back, seen from behind, looking back over her shoulder, luxury bedroom, soft window light"),
    @("allfours", $rear, "nude, on all fours on a white rug, doggystyle pose, arched back, rear view, looking back at the camera, plain light grey studio backdrop, soft studio lighting"),
    @("lean", $front, "low-cut red dress, leaning forward toward the camera, deep cleavage, hands on her knees, seductive smile, modern living room at night, warm lamps"),
    @("lean", $front, "black lace bra, leaning forward on her elbows on a bed, deep cleavage, looking at the camera, luxury bedroom, soft window light"),
    @("sitting", $front, "silk slip dress, sitting on the edge of a bed, legs crossed, looking at the camera, luxury bedroom, soft window light"),
    @("lying", $front, "nude, lying on her side, propped up on one elbow, looking at the camera, white sheets, soft window light"),
    @("lollipop", $front, "white tank top, holding a red lollipop near her lips, teasing smile, upper body, plain light grey studio backdrop, soft studio lighting")
  )
}
$items = $themes[$Theme]
$ids = @()
for ($i = 0; $i -lt $items.Count; $i++) {
  $b = Get-Content C:\comfyui\wf05_api.json -Raw | ConvertFrom-Json
  $g = $b.prompt
  if ($items[$i][1]) { $g."6".inputs.value = $items[$i][1] }
  else { $g."9".inputs.string_a = @("5", 0); $g.PSObject.Properties.Remove("6"); $g.PSObject.Properties.Remove("8") }
  $g."7".inputs.value = $items[$i][2] + $end
  $g."13".inputs.seed = $Seed + $i
  $g."15".inputs.filename_prefix = "character/$Prefix/" + ("{0:D2}_" -f $i) + $items[$i][0]
  $ids += (Invoke-RestMethod -Uri "$base/prompt" -Method Post -Body ($b | ConvertTo-Json -Depth 20) -ContentType "application/json").prompt_id
}
$t0 = Get-Date
foreach ($id in $ids) {
  while ((Get-Date) - $t0 -lt [TimeSpan]::FromMinutes(20)) {
    $h = Invoke-RestMethod "$base/history/$id"
    if ($h.$id) { $h.$id.status.status_str + " " + $id + " " + $h.$id.outputs."15".images[0].filename; break }
    Start-Sleep 5
  }
}
