# Corrects the braidhx_dataset_v0 captions to what each picture really shows, moves the explicit/off-model
# ones to input\braidhx_removed, then builds input\braidhx (640x936 + captions) for train_lora.ps1.
$src = "C:\comfyui\input\braidhx_dataset_v0"; $rm = "C:\comfyui\input\braidhx_removed"; $dst = "C:\comfyui\input\braidhx"
New-Item -ItemType Directory -Force $rm | Out-Null
foreach ($n in "00","04","13","15","18","19","21","40","54","55","61","63","66","77") { Get-ChildItem "$src\braidhx_$n.*" -ErrorAction SilentlyContinue | Move-Item -Destination $rm -Force }
$cap = @{
"01"="nude, standing side view, looking over her shoulder"; "02"="striped knit top, close-up portrait, looking over her shoulder"
"03"="nude, lying on a bed, close-up portrait"; "05"="topless, open white top, standing three-quarter view, holding her braids"
"06"="navy crop top and black thong, standing back view, arm raised, looking over her shoulder"; "07"="white crop top, bottomless, standing back view, looking over her shoulder, kitchen"
"08"="white top, lying on her stomach on a pink bed, close-up portrait"; "09"="topless, blue panties, sitting on a bed"
"10"="white bra, close-up portrait"; "11"="white bikini, sitting on a bed, arm raised"
"12"="topless, white panties, sitting on a bed, side view"; "14"="white tank top, bottomless, kneeling on a bed, side view"
"16"="topless, white top pulled down, leaning on a kitchen counter"; "17"="nude, sitting on a white chair, legs crossed"
"20"="yellow panties, lying on a bed, rear view, looking back at the camera"; "22"="white crop top, sitting on a bar stool, kitchen"
"24"="white crop top and white thong, standing side view, leaning on a wall"; "25"="topless, white thong, standing in a doorway, arm raised"
"26"="white crop top, bottomless, standing back view, looking over her shoulder"; "27"="white bikini, standing front view, arms raised"
"28"="white top, bottomless, standing back view, balcony"; "29"="white button top, close-up portrait"
"30"="white turtleneck, close-up portrait"; "31"="nude, standing back view, kitchen, looking over her shoulder"
"32"="white top and white leggings, leaning forward toward the camera"; "33"="nude, sitting on a bed, back view, looking over her shoulder"
"34"="white crop top, bottomless, standing back view, hands on her hips"; "35"="nude, standing, one knee raised, arm raised"
"36"="nude, upper body, side view"; "37"="white top, close-up portrait, looking over her shoulder"
"38"="yellow off-shoulder top, upper body, looking over her shoulder"; "39"="white t-shirt, lying on a pillow, close-up portrait"
"41"="topless, white top, standing side view"; "42"="orange sports bra and white thong, standing back view, arm raised"
"43"="grey sweatshirt and grey leggings pulled down, back view, kneeling on a bed"; "44"="topless, white panties, lying on her side on a bed, looking back"
"45"="topless, panties, sitting on a bed"; "46"="nude, sitting on a bed, side view"
"47"="nude, sitting, front view"; "48"="white fishnet top and white fishnet leggings, kneeling on the floor"
"49"="topless, kneeling on a bed, hands on her thighs"; "50"="white top and white thong, standing back view"
"51"="white top and white thong, kneeling on a bed, rear view, looking back"; "52"="white bikini, leaning forward on a counter"
"53"="topless, navy panties, sitting in an armchair"; "57"="white tank top, lying on a sofa"
"59"="white crop top and white thong, sitting on a bed, side view"; "60"="topless, black thong, leaning against a wall, side view"
"62"="navy one-piece swimsuit, standing back view, looking over her shoulder"; "64"="white halter top and bead thong, standing back view, balcony"
"65"="white top, close-up portrait, three-quarter view"; "67"="white top and thong, standing back view"
"69"="topless, orange and white bikini bottom, sitting on a bed"; "70"="nude, standing back view, hands on her hips"
"71"="topless, navy panties, standing in a kitchen, holding her braid"; "72"="white tank top, close-up portrait"
"73"="white halter top, upper body, three-quarter view"; "74"="nude, close-up portrait, looking over her shoulder"
"75"="nude, close-up portrait, lying in bed"; "78"="white crop top and navy thong, standing back view, kitchen"
"79"="topless, black thong, standing back view, kitchen" }
$missing = @()
foreach ($f in Get-ChildItem $src -Filter *.png) {
  $n = $f.BaseName -replace "braidhx_", ""
  if ($cap.ContainsKey($n)) { Set-Content "$src\$($f.BaseName).txt" ("braidhx woman, " + $cap[$n]) -Encoding UTF8 } else { $missing += $n }
}
if ($missing.Count) { "NO NEW CAPTION (kept old): " + ($missing -join ",") }
# prep 640x936
$W = 640; $H = 936
Add-Type -AssemblyName System.Drawing
if (Test-Path $dst) { Remove-Item $dst -Recurse -Force }
New-Item -ItemType Directory $dst | Out-Null
$k = 0
foreach ($f in Get-ChildItem $src -Filter *.png | Sort-Object Name) {
  $img = [System.Drawing.Image]::FromFile($f.FullName)
  $s = [math]::Max($W / $img.Width, $H / $img.Height); $sw = $img.Width * $s; $sh = $img.Height * $s
  $bmp = New-Object System.Drawing.Bitmap $W, $H
  $g = [System.Drawing.Graphics]::FromImage($bmp); $g.InterpolationMode = "HighQualityBicubic"
  $g.DrawImage($img, [float](($W - $sw) / 2), [float](($H - $sh) / 2), [float]$sw, [float]$sh)
  $g.Dispose(); $img.Dispose()
  $bmp.Save("$dst\$($f.BaseName).png", [System.Drawing.Imaging.ImageFormat]::Png); $bmp.Dispose()
  Copy-Item "$src\$($f.BaseName).txt" "$dst\$($f.BaseName).txt"; $k++
}
"prepared $k in $dst"
Get-Content "$dst\braidhx_06.txt"
