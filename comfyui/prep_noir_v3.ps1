# Builds C:\comfyui\input\noirhx_v3 from the reviewed set in input\noirhx_v3_dataset (user + Claude removals already done):
# resize/crop each picture to 640x936 (fits 12 GB VRAM for TrainLoraNode) and copy its caption.
$src = "C:\comfyui\input\noirhx_v3_dataset"; $dst = "C:\comfyui\input\noirhx_v3"
$W = 640; $H = 936
Add-Type -AssemblyName System.Drawing
if (Test-Path $dst) { Remove-Item $dst -Recurse -Force }
New-Item -ItemType Directory $dst | Out-Null
$n = 0
foreach ($f in Get-ChildItem $src -Filter *.png | Sort-Object Name) {
  $txt = Join-Path $src ($f.BaseName + ".txt")
  if (-not (Test-Path $txt)) { "NO CAPTION: " + $f.Name; continue }
  $img = [System.Drawing.Image]::FromFile($f.FullName)
  $s = [math]::Max($W / $img.Width, $H / $img.Height)
  $sw = $img.Width * $s; $sh = $img.Height * $s
  $bmp = New-Object System.Drawing.Bitmap $W, $H
  $g = [System.Drawing.Graphics]::FromImage($bmp); $g.InterpolationMode = "HighQualityBicubic"
  $g.DrawImage($img, [float](($W - $sw) / 2), [float](($H - $sh) / 2), [float]$sw, [float]$sh)
  $g.Dispose(); $img.Dispose()
  $bmp.Save("$dst\$($f.BaseName).png", [System.Drawing.Imaging.ImageFormat]::Png); $bmp.Dispose()
  Copy-Item $txt "$dst\$($f.BaseName).txt"
  $n++
}
"prepared $n images in $dst"
Get-Content "$dst\$((Get-ChildItem $dst -Filter *.txt | Select -First 1).Name)"
# release ComfyUI's cached models before training
Invoke-RestMethod -Uri http://127.0.0.1:8000/free -Method Post -ContentType "application/json" -Body '{"unload_models":true,"free_memory":true}' | Out-Null
"vram freed"
