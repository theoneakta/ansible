# Builds C:\comfyui\input\noirhx_v1 from the candidate_lustify run: resize/crop to 640x936 + one caption per image.
# Style LoRA (no fixed face): trigger noirhx. 017 (latex) and 078 (teal gown) are left out as off-style.
Add-Type -AssemblyName System.Drawing
$src = "C:\comfyui\output\character"; $dst = "C:\comfyui\input\noirhx_v1"
$W = 640; $H = 936
$skip = @(17, 78)
$dressed = @(1,2,3,4,7,8,9,10,13,14,15,16,18,20,21,22,25,26,27,28,29,30,33,35,36,37,40,42,44,46,47,48,50,51,52,53,55,57,61,62,67,68,69,70,72,82,90,94,101,108,109,113,120,126,127,132,133,137,140,141,149,166,171,174,175,179,185,190,191,197,200)
if (Test-Path $dst) { Remove-Item $dst -Recurse -Force }
New-Item -ItemType Directory $dst | Out-Null
$n = 0
foreach ($f in Get-ChildItem $src -Filter candidate_lustify_*.png | Sort-Object Name) {
  $k = [int]($f.Name -replace '\D', '')
  if ($skip -contains $k) { continue }
  $img = [System.Drawing.Image]::FromFile($f.FullName)
  $s = [math]::Max($W / $img.Width, $H / $img.Height)
  $sw = [int]($img.Width * $s); $sh = [int]($img.Height * $s)
  $bmp = New-Object System.Drawing.Bitmap $W, $H
  $g = [System.Drawing.Graphics]::FromImage($bmp); $g.InterpolationMode = "HighQualityBicubic"
  $g.DrawImage($img, [int](($W - $sw) / 2), [int](($H - $sh) / 2), $sw, $sh)
  $g.Dispose(); $img.Dispose()
  $name = "noir_{0:D3}" -f $k
  $bmp.Save("$dst\$name.png", [System.Drawing.Imaging.ImageFormat]::Png); $bmp.Dispose()
  $what = if ($dressed -contains $k) { "wearing revealing lingerie" } else { "nude" }
  Set-Content "$dst\$name.txt" "noirhx woman, $what, long black hair, full body, standing, luxury bedroom at night, warm soft lighting" -Encoding ascii
  $n++
}
"prepared $n images in $dst"
