# Trains the noirhx Wan 2.2 video LoRA with musubi-tuner (installed by setup_musubi.ps1) on her v3 pictures.
# Base: Wan 2.2 T2V low-noise 14B fp16 -> fp8 on the fly, 30 of 40 blocks swapped to RAM (12 GB card).
# Output: C:\musubi\output\noirhx_wan_v1*.safetensors (every 5 epochs), the last one is copied to
# C:\comfyui\models\loras\noirhx_wan_v1.safetensors. Log: C:\musubi\train.log.
# Close ComfyUI before starting (it holds GPU memory and RAM). Run in a PowerShell window and leave it open.
# Resume after an interruption: -Resume <checkpoint.safetensors> -Epochs <epochs left> (starts from those weights).
param([string]$Images = "C:\comfyui\input\noirhx_v3", [string]$Name = "noirhx_wan_v1", [int]$Epochs = 25,
  [int]$Swap = 30, [int]$Dim = 32, [string]$LR = "2e-4", [string]$Resume = "")
$ErrorActionPreference = "Continue"
$extra = @()
if ($Resume) {
  if (-not (Test-Path $Resume)) { "Resume file not found: $Resume"; exit 1 }
  $keep = $Resume -replace '\.safetensors$', '_resume_base.safetensors'
  Copy-Item $Resume $keep -Force           # new checkpoints reuse the same names - keep the start point
  $extra = @("--network_weights", $keep)
}
$env:PYTHONUTF8 = "1"; $env:PYTHONIOENCODING = "utf-8"   # musubi prints non-ASCII text; Windows cp1252 crashes on it
$root = "C:\musubi"
$vpy = "$root\.venv\Scripts\python.exe"
$m = "$root\models"
$log = "$root\train.log"
function Log($t) { "$(Get-Date -Format 'HH:mm:ss') $t" | Tee-Object -FilePath $log -Append }

try { Invoke-RestMethod http://127.0.0.1:8000/queue -TimeoutSec 3 | Out-Null
  Log "WARNING: ComfyUI is running. Close it first (it holds GPU memory and RAM), then start this again."; exit 1 } catch {}

$cache = "$root\cache\$Name"
New-Item -ItemType Directory -Force $cache, "$root\output" | Out-Null
$toml = "$root\$Name.toml"
@"
[general]
resolution = [480, 704]
caption_extension = ".txt"
batch_size = 1
enable_bucket = true
bucket_no_upscale = false

[[datasets]]
image_directory = "$($Images.Replace('\','/'))"
cache_directory = "$($cache.Replace('\','/'))"
num_repeats = 1
"@ | Set-Content -Encoding ascii $toml

Push-Location "$root\musubi-tuner"
Log "caching latents"
& $vpy src/musubi_tuner/wan_cache_latents.py --dataset_config $toml --vae "$m\Wan2.1_VAE.pth" 2>&1 | Select -Last 5 | % { Log $_ }
Log "caching text"
& $vpy src/musubi_tuner/wan_cache_text_encoder_outputs.py --dataset_config $toml --t5 "$m\models_t5_umt5-xxl-enc-bf16.pth" --batch_size 4 --fp8_t5 2>&1 | Select -Last 5 | % { Log $_ }
Log "training $Name, $Epochs epochs, swap $Swap$(if ($Resume) { ", resuming from $Resume" })"
& $vpy -m accelerate.commands.launch --num_cpu_threads_per_process 1 --mixed_precision fp16 src/musubi_tuner/wan_train_network.py `
  --task t2v-A14B --dit "$m\wan2.2_t2v_low_noise_14B_fp16.safetensors" --dataset_config $toml `
  --sdpa --mixed_precision fp16 --fp8_base --fp8_scaled --blocks_to_swap $Swap --force_v2_1_time_embedding `
  --optimizer_type adamw8bit --learning_rate $LR --gradient_checkpointing `
  --max_data_loader_n_workers 2 --persistent_data_loader_workers `
  --network_module networks.lora_wan --network_dim $Dim --network_alpha ($Dim / 2) `
  --timestep_sampling shift --discrete_flow_shift 3.0 --min_timestep 0 --max_timestep 875 --preserve_distribution_shape `
  --max_train_epochs $Epochs --save_every_n_epochs 5 --seed 42 `
  --output_dir "$root\output" --output_name $Name @extra 2>&1 | % { "$_" } | Tee-Object -FilePath "$root\train_full.log" | Select-String "steps:|epoch|Error|error|saving" | % { Log $_.Line.Substring(0, [math]::Min(200, $_.Line.Length)) }
Pop-Location

$final = Get-Item "$root\output\$Name.safetensors" -ErrorAction SilentlyContinue
if ($final) { Copy-Item $final.FullName "C:\comfyui\models\loras\$Name.safetensors" -Force; Log "TRAIN_DONE installed $Name.safetensors" }
else { Log "TRAIN_FAILED - see $root\train_full.log" }
