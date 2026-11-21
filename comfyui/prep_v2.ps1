# Builds C:\comfyui\input\nyrahx_v2 from the user's picks: resize/crop to 640x936 + one caption per image.
$src = "C:\comfyui\input\nyrahx_v2_picks"; $dst = "C:\comfyui\input\nyrahx_v2"
$W = 640; $H = 936
$cap = [ordered]@{
  "face_choc_55_00001_.png" = "close-up portrait, three-quarter view, gold sequin top, winged eyeliner, soft daylight"
  "lollipop_10_00001_.png" = "white tank top, holding red candy, upper body, looking at the camera, plain light grey studio backdrop"
  "nyrahx_06_00001_.png" = "beige lace bra and thong, cowboy shot, side view, looking at the camera, beach at sunset"
  "nyrahx_07_00001_.png" = "black lace lingerie, cowboy shot from behind, looking back over her shoulder, bright room with palm plants"
  "nyrahx_08_00001_.png" = "black tank top and pink thong, cowboy shot from behind, looking back over her shoulder, rooftop balcony at sunset"
  "wf05_soft_portrait_00001_.png" = "white tank top, close-up portrait, head and shoulders, facing the camera, soft smile, plain light grey studio backdrop"
  "wf05_soft2_portrait_00001_.png" = "white tank top, close-up portrait, head and shoulders, facing the camera, winged eyeliner, plain light grey studio backdrop"
  "wf05_soft_back_00001_.png" = "white sports bra and red bikini bottom, cowboy shot from behind, looking back over her shoulder, rocky beach at sunset"
  "set2_10_back.png" = "red bikini, full body, standing, back view, hand in her hair, looking back over her shoulder, sunny beach"
  "set2_15_lean.png" = "red dress pulled down, topless, sitting, leaning forward, side view, looking at the camera, bedroom with a lamp"
  "set2_16_lean.png" = "black bra and lace panties, on all fours on a fluffy rug, looking at the camera, bright room"
  "set3_04_back.png" = "red bikini, cowboy shot from behind, looking back over her shoulder, beach with a palm tree"
  "set3_05_back.png" = "red bikini, standing, three-quarter rear view, hands behind her head, beach at sunset"
  "set3_09_back.png" = "white cropped sweater, bare butt, cowboy shot from behind, looking back over her shoulder, bedroom by a large window"
  "set3_12_lean.png" = "teal fitted mini dress, standing, three-quarter view, hand on her thigh, hotel room, warm lamp"
  "set4_05_back.png" = "red bikini, back view, hand in her hair, looking back over her shoulder, beach with dark rocks"
  "set4_06_back.png" = "white top pulled up, silver thong, back view, arm raised, looking back, beach at sunset"
  "set4_08_back.png" = "black sports bra and thong, cowboy shot from behind, looking back over her shoulder, rooftop balcony at sunset"
  "set4_12_lean.png" = "teal dress, bending forward, three-quarter rear view, looking back at the camera, bedroom at night, lamp"
  "set4_13_lean.png" = "short curly hair, black bra and panties, on all fours on a bed, looking at the camera, bright room"
  "set4_15_lean.png" = "red lace bra, leaning forward on a bed, upper body, looking at the camera, bright bedroom"
  "set4_16_allfours.png" = "black crop top pulled up, black thong, kneeling on a bed, rear three-quarter view, looking back, by a window"
  "set4_17_allfours.png" = "burgundy bikini, black stockings, kneeling on a beach towel, seen from behind, looking back over her shoulder, sandy beach"
  "set4_19_lollipop.png" = "white crop top and white thong, holding a lollipop, cowboy shot, looking at the camera, grey wall"
}
Add-Type -AssemblyName System.Drawing
if (Test-Path $dst) { Remove-Item $dst -Recurse -Force }
New-Item -ItemType Directory $dst | Out-Null
$n = 0
foreach ($f in Get-ChildItem $src -Filter *.png | Sort-Object Name) {
  if (-not $cap.Contains($f.Name)) { "NO CAPTION: " + $f.Name; continue }
  $img = [System.Drawing.Image]::FromFile($f.FullName)
  $s = [math]::Max($W / $img.Width, $H / $img.Height)
  $sw = $img.Width * $s; $sh = $img.Height * $s
  $bmp = New-Object System.Drawing.Bitmap $W, $H
  $g = [System.Drawing.Graphics]::FromImage($bmp); $g.InterpolationMode = "HighQualityBicubic"
  $g.DrawImage($img, [float](($W - $sw) / 2), [float](($H - $sh) / 2), [float]$sw, [float]$sh)
  $g.Dispose(); $img.Dispose()
  $name = "v2_{0:D2}" -f $n
  $bmp.Save("$dst\$name.png", [System.Drawing.Imaging.ImageFormat]::Png); $bmp.Dispose()
  Set-Content "$dst\$name.txt" ("nyrahx woman, " + $cap[$f.Name]) -Encoding UTF8
  $n++
}
"prepared $n images in $dst"
