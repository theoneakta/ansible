# Chains Wan 2.2 image-to-video segments: each segment starts from the previous one's last frame, then joins them.
param([string]$Start = "nyrahx_start_front.png", [string]$Tag = "chain", [int]$Seed = 3300, [string[]]$Prompts, [string]$CharLora = "", [double]$CharStrength = 1.0)
$ErrorActionPreference = "Stop"
$py = "C:\comfyui\.venv\Scripts\python.exe"
$vid = "C:\comfyui\output\video"
$img = $Start; $clips = @()
for ($i = 0; $i -lt $Prompts.Count; $i++) {
  $pre = "video/$Tag/seg$($i+1)"
  $out = & C:\comfyui\wan_i2v.ps1 -Image $img -Prompt $Prompts[$i] -Seed ($Seed + $i) -Prefix $pre -CharLora $CharLora -CharStrength $CharStrength -Wait
  "seg $($i+1): " + (($out | Where-Object { $_ -match "^status" }) -join " ")
  $f = Get-ChildItem "$vid\$Tag" -Filter "seg$($i+1)_*.mp4" | Sort-Object LastWriteTime | Select-Object -Last 1
  if (-not $f) { "segment $($i+1) produced no file"; exit 1 }
  $clips += $f.FullName
  $img = "${Tag}_seg$($i+1)_last.png"
  & $py C:\comfyui\vid.py lastframe $f.FullName "C:\comfyui\input\$img"
}
& $py C:\comfyui\vid.py concat "$vid\${Tag}_full.mp4" 16 @clips
