# Crops face_option_00004 to the face only and writes a darkened copy for IP-Adapter.
param([double]$Dark = 0.72)
Add-Type -AssemblyName System.Drawing
$src = [System.Drawing.Image]::FromFile("C:\comfyui\output\character\face_option_00004_.png")
$rect = New-Object System.Drawing.Rectangle 110, 110, 620, 620
$bmp = New-Object System.Drawing.Bitmap 620, 620
$g = [System.Drawing.Graphics]::FromImage($bmp)
$g.DrawImage($src, (New-Object System.Drawing.Rectangle 0, 0, 620, 620), $rect, [System.Drawing.GraphicsUnit]::Pixel)
$g.Dispose()
$bmp.Save("C:\comfyui\input\her_face_crop.png", [System.Drawing.Imaging.ImageFormat]::Png)

# darker, slightly warmer copy
$cm = New-Object System.Drawing.Imaging.ColorMatrix
$cm.Matrix00 = $Dark * 0.98; $cm.Matrix11 = $Dark * 0.93; $cm.Matrix22 = $Dark * 0.88
$ia = New-Object System.Drawing.Imaging.ImageAttributes
$ia.SetColorMatrix($cm)
$dk = New-Object System.Drawing.Bitmap 620, 620
$g2 = [System.Drawing.Graphics]::FromImage($dk)
$g2.DrawImage($bmp, (New-Object System.Drawing.Rectangle 0, 0, 620, 620), 0, 0, 620, 620, [System.Drawing.GraphicsUnit]::Pixel, $ia)
$g2.Dispose()
$dk.Save("C:\comfyui\input\her_face.png", [System.Drawing.Imaging.ImageFormat]::Png)
$bmp.Dispose(); $dk.Dispose(); $src.Dispose()
Get-ChildItem C:\comfyui\input\her_face*.png | % { $_.Name + " " + $_.Length }
