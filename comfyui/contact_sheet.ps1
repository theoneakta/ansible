# Builds a labelled contact sheet of every PNG in an output folder.
param([string]$Dir = "C:\comfyui\output\character\set4", [string]$Out = "C:\comfyui\output\character\set4_sheet.jpg", [int]$Cols = 5, [int]$W = 260)
Add-Type -AssemblyName System.Drawing
$files = Get-ChildItem $Dir -Filter *.png | Sort-Object Name
$H = [int]($W * 1216 / 832)
$rows = [math]::Ceiling($files.Count / $Cols)
$sheet = New-Object System.Drawing.Bitmap ($Cols * $W), ($rows * $H)
$g = [System.Drawing.Graphics]::FromImage($sheet)
$g.InterpolationMode = "HighQualityBicubic"
$font = New-Object System.Drawing.Font "Arial", 14, ([System.Drawing.FontStyle]::Bold)
for ($i = 0; $i -lt $files.Count; $i++) {
  $img = [System.Drawing.Image]::FromFile($files[$i].FullName)
  $x = ($i % $Cols) * $W; $y = [math]::Floor($i / $Cols) * $H
  $g.DrawImage($img, $x, $y, $W, $H)
  $g.FillRectangle([System.Drawing.Brushes]::Black, $x, $y, 120, 24)
  $g.DrawString($files[$i].Name.Substring(0, [math]::Min(12, $files[$i].Name.Length)), $font, [System.Drawing.Brushes]::Yellow, $x + 2, $y + 2)
  $img.Dispose()
}
$g.Dispose()
$sheet.Save($Out, [System.Drawing.Imaging.ImageFormat]::Jpeg)
$sheet.Dispose()
"saved $Out"
