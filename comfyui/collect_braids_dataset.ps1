# Copies the finished pictures queued by gen_braids_dataset.ps1 into C:\comfyui\input\$Folder with their captions,
# then makes a contact sheet C:\comfyui\output\$Folder_sheet.jpg (numbered) for review. Safe to run again.
param([string]$Folder = "braidhx_dataset")
$base = "http://127.0.0.1:8000"
$dst = "C:\comfyui\input\$Folder"
New-Item -ItemType Directory -Force $dst | Out-Null
$jobs = Get-Content "C:\comfyui\$Folder.jobs.json" -Raw | ConvertFrom-Json
$ok = 0; $wait = 0; $bad = 0
foreach ($j in $jobs) {
  if (Test-Path "$dst\$($j.name).png") { $ok++; continue }
  $h = Invoke-RestMethod "$base/history/$($j.id)"
  if (-not $h.$($j.id)) { $wait++; continue }
  $e = $h.$($j.id)
  if ($e.status.status_str -ne "success") { $bad++; "FAILED $($j.name)"; continue }
  $img = $e.outputs."10".images[0]
  Copy-Item (Join-Path (Join-Path "C:\comfyui\output" $img.subfolder) $img.filename) "$dst\$($j.name).png" -Force
  Set-Content -Path "$dst\$($j.name).txt" -Value $j.cap -Encoding UTF8
  $ok++
}
"ready $ok, waiting $wait, failed $bad"
if ($wait -eq 0 -and (Test-Path C:\comfyui\contact_sheet.ps1)) {
  & C:\comfyui\contact_sheet.ps1 -Dir $dst -Out "C:\comfyui\output\$($Folder)_sheet.jpg" -Cols 10 -W 160
}
