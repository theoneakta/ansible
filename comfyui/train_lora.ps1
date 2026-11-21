# Trains the nyrahx character LoRA with ComfyUI's built-in TrainLoraNode on Lustify V9 (SDXL).
param([int]$Steps = 1500, [double]$LR = 0.0001, [int]$Rank = 16, [string]$Folder = "nyrahx_dataset", [string]$Name = "nyrahx", [switch]$Offload)
$ErrorActionPreference = "Stop"
$base = "http://127.0.0.1:8000"
$g = @{
  "1" = @{ class_type = "CheckpointLoaderSimple"; inputs = @{ ckpt_name = "lustify_v9_zenith_sdxl.safetensors" } }
  "2" = @{ class_type = "LoadImageTextDataSetFromFolder"; inputs = @{ folder = $Folder } }
  "3" = @{ class_type = "MakeTrainingDataset"; inputs = @{ images = @("2", 0); texts = @("2", 1); vae = @("1", 2); clip = @("1", 1) } }
  "4" = @{ class_type = "TrainLoraNode"; inputs = @{
      model = @("1", 0); latents = @("3", 0); positive = @("3", 1)
      batch_size = 1; grad_accumulation_steps = 1; steps = $Steps; learning_rate = $LR; rank = $Rank
      optimizer = "AdamW"; loss_function = "MSE"; seed = 42; training_dtype = "bf16"; lora_dtype = "bf16"
      quantized_backward = $false; algorithm = "LoRA"; gradient_checkpointing = $true; checkpoint_depth = 1
      offloading = [bool]$Offload; existing_lora = "[None]"; bucket_mode = $false; bypass_mode = $false } }
  "5" = @{ class_type = "SaveLoRA"; inputs = @{ lora = @("4", 0); prefix = "loras/$Name"; steps = @("4", 2) } }
  "6" = @{ class_type = "LossGraphNode"; inputs = @{ loss = @("4", 1); filename_prefix = "character/$($Name)_loss" } }
}
try { $r = Invoke-RestMethod -Uri "$base/prompt" -Method Post -Body (@{ prompt = $g; client_id = "claude-train" } | ConvertTo-Json -Depth 10) -ContentType "application/json" }
catch { "SUBMIT FAILED: " + $_.Exception.Message; if ($_.ErrorDetails) { $_.ErrorDetails.Message }; exit 1 }
$id = $r.prompt_id
"queued $id"
$t0 = Get-Date
while (((Get-Date) - $t0).TotalHours -lt 3) {
  Start-Sleep 30
  $h = Invoke-RestMethod "$base/history/$id"
  if ($h.$id) {
    "status: " + $h.$id.status.status_str + " after " + [math]::Round(((Get-Date) - $t0).TotalMinutes, 1) + " min"
    foreach ($m in $h.$id.status.messages) { if ($m[0] -match "error") { ($m[1] | ConvertTo-Json -Depth 4).Substring(0, 1500) } }
    break
  }
}
Get-ChildItem C:\comfyui\models\loras -Filter "$Name*" | % { $_.Name + " " + [math]::Round($_.Length / 1MB) + "MB" }
