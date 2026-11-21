# Installs musubi-tuner (Wan video LoRA trainer) in C:\musubi with its own venv, and downloads what it needs:
# Wan 2.2 T2V low-noise 14B fp16 (training base; the LoRA is then used on the I2V low-noise model in ComfyUI),
# the original UMT5 text encoder and the Wan 2.1 VAE. ~40 GB. Log: C:\musubi\setup.log. ComfyUI is not touched.
$ErrorActionPreference = "Continue"
$root = "C:\musubi"
New-Item -ItemType Directory -Force "$root\models" | Out-Null
$log = "$root\setup.log"
function Log($m) { "$(Get-Date -Format 'HH:mm:ss') $m" | Tee-Object -FilePath $log -Append }
$env:HF_HOME = "$root\hf"
$env:HF_HUB_ENABLE_HF_TRANSFER = "0"

Log "start"
if (-not (Test-Path "$root\musubi-tuner\.git")) {
  & git clone --depth 1 https://github.com/kohya-ss/musubi-tuner "$root\musubi-tuner" 2>&1 | % { Log $_ }
}
$home_py = ((Get-Content C:\comfyui\.venv\pyvenv.cfg | ? { $_ -match '^home' }) -split '=', 2)[1].Trim()
$py = Join-Path $home_py "python.exe"
Log "base python: $py"
if (-not (Test-Path "$root\.venv\Scripts\python.exe")) { & $py -m venv "$root\.venv" 2>&1 | % { Log $_ } }
$vpy = "$root\.venv\Scripts\python.exe"
& $vpy -m pip install -q --upgrade pip 2>&1 | % { Log $_ }
& $vpy -m pip install -q torch==2.10.0 torchvision --index-url https://download.pytorch.org/whl/cu130 2>&1 | % { Log $_ }
Push-Location "$root\musubi-tuner"
& $vpy -m pip install -q -e . 2>&1 | % { Log $_ }
Pop-Location
& $vpy -m pip install -q "huggingface_hub[cli]" 2>&1 | % { Log $_ }
& $vpy -c "import torch;print('torch', torch.__version__, 'cuda', torch.cuda.is_available())" 2>&1 | % { Log $_ }

$hf = "$root\.venv\Scripts\hf.exe"
$dl = @(
  @("Comfy-Org/Wan_2.2_ComfyUI_Repackaged", "split_files/diffusion_models/wan2.2_t2v_low_noise_14B_fp16.safetensors"),
  @("Wan-AI/Wan2.1-I2V-14B-720P", "models_t5_umt5-xxl-enc-bf16.pth"),
  @("Wan-AI/Wan2.1-I2V-14B-720P", "Wan2.1_VAE.pth")
)
foreach ($d in $dl) {
  $name = Split-Path $d[1] -Leaf
  if (Test-Path "$root\models\$name") { Log "have $name"; continue }
  Log "downloading $name"
  & $hf download $d[0] $d[1] --local-dir "$root\models\dl" 2>&1 | Select -Last 3 | % { Log $_ }
  $f = Get-ChildItem "$root\models\dl" -Recurse -Filter $name | Select -First 1
  if ($f) { Move-Item $f.FullName "$root\models\$name" -Force; Log "got $name $([math]::Round((Get-Item "$root\models\$name").Length/1GB,1)) GB" } else { Log "FAILED $name" }
}
Log "SETUP_DONE"
