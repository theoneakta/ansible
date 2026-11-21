# Crops a face square from a picture and saves it at 512x512 as an IP-Adapter face reference in C:\comfyui\input.
# Default: the noirhx face picked from the strip video. Usage: noir_face.ps1 -Src <png> -X -Y -S -Out <name.png>
param([string]$Src = "C:\comfyui\output\noirstrip_chk\f_080.png", [int]$X = 160, [int]$Y = 15, [int]$S = 160, [string]$Out = "noir_face.png", [int]$Size = 512)
Add-Type -AssemblyName System.Drawing
$img = [System.Drawing.Image]::FromFile($Src)
$bmp = New-Object System.Drawing.Bitmap $Size, $Size
$g = [System.Drawing.Graphics]::FromImage($bmp)
$g.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
$g.DrawImage($img, (New-Object System.Drawing.Rectangle 0, 0, $Size, $Size), (New-Object System.Drawing.Rectangle $X, $Y, $S, $S), [System.Drawing.GraphicsUnit]::Pixel)
$g.Dispose(); $img.Dispose()
$bmp.Save("C:\comfyui\input\$Out", [System.Drawing.Imaging.ImageFormat]::Png); $bmp.Dispose()
"saved C:\comfyui\input\$Out"
