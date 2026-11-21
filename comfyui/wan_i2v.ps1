# Wan 2.2 image-to-video (14B fp8, high+low noise, lightx2v 4-step LoRAs). -Cfg is the motion-stage cfg (3.0 follows the prompt; 1.0 = old fast setting). Submits and prints the prompt_id; add -Wait to poll.
param(
  [string]$Image = "nyrahx_start_front.png",
  [string]$Prompt = "the woman smiles at the camera, brushes her hair back with one hand, shifts her weight, gentle natural movement, static camera, realistic",
  [int]$Frames = 81, [int]$W = 480, [int]$H = 704, [int]$Fps = 16, [int]$Seed = 1234,
  [string]$Prefix = "video/nyrahx_test", [double]$Shift = 8, [double]$Cfg = 3.0, [int]$Steps = 6, [string]$CharLora = "", [double]$CharStrength = 1.0, [string]$EndImage = "", [switch]$Wait
)
$ErrorActionPreference = "Stop"
$base = "http://127.0.0.1:8000"
$neg = "static image, frozen, blurry, low quality, distorted face, deformed hands, extra fingers, extra limbs, flicker, watermark, text, subtitles, teen, young-looking, childlike"
$g = @{
  "1"  = @{ class_type = "UNETLoader"; inputs = @{ unet_name = "wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors"; weight_dtype = "default" } }
  "2"  = @{ class_type = "UNETLoader"; inputs = @{ unet_name = "wan2.2_i2v_low_noise_14B_fp8_scaled.safetensors"; weight_dtype = "default" } }
  "3"  = @{ class_type = "LoraLoaderModelOnly"; inputs = @{ model = @("1", 0); lora_name = "wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors"; strength_model = 1.0 } }
  "4"  = @{ class_type = "LoraLoaderModelOnly"; inputs = @{ model = @("2", 0); lora_name = "wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors"; strength_model = 1.0 } }
  "5"  = @{ class_type = "ModelSamplingSD3"; inputs = @{ model = @("3", 0); shift = $Shift } }
  "6"  = @{ class_type = "ModelSamplingSD3"; inputs = @{ model = @($(if ($CharLora) { "4c" } else { "4" }), 0); shift = $Shift } }
  "4c" = @{ class_type = "LoraLoaderModelOnly"; inputs = @{ model = @("4", 0); lora_name = $(if ($CharLora) { $CharLora } else { "none" }); strength_model = $CharStrength } }
  "7"  = @{ class_type = "CLIPLoader"; inputs = @{ clip_name = "umt5_xxl_fp8_e4m3fn_scaled.safetensors"; type = "wan"; device = "default" } }
  "8"  = @{ class_type = "VAELoader"; inputs = @{ vae_name = "wan_2.1_vae.safetensors" } }
  "9"  = @{ class_type = "CLIPTextEncode"; inputs = @{ clip = @("7", 0); text = $Prompt } }
  "10" = @{ class_type = "CLIPTextEncode"; inputs = @{ clip = @("7", 0); text = $neg } }
  "11" = @{ class_type = "LoadImage"; inputs = @{ image = $Image } }
  "12" = @{ class_type = "WanImageToVideo"; inputs = @{ positive = @("9", 0); negative = @("10", 0); vae = @("8", 0); width = $W; height = $H; length = $Frames; batch_size = 1; start_image = @("11", 0) } }
  "13" = @{ class_type = "KSamplerAdvanced"; inputs = @{ model = @("5", 0); add_noise = "enable"; noise_seed = $Seed; steps = $Steps; cfg = $Cfg; sampler_name = "euler"; scheduler = "simple"; positive = @("12", 0); negative = @("12", 1); latent_image = @("12", 2); start_at_step = 0; end_at_step = [int]($Steps / 2); return_with_leftover_noise = "enable" } }
  "14" = @{ class_type = "KSamplerAdvanced"; inputs = @{ model = @("6", 0); add_noise = "disable"; noise_seed = $Seed; steps = $Steps; cfg = 1.0; sampler_name = "euler"; scheduler = "simple"; positive = @("12", 0); negative = @("12", 1); latent_image = @("13", 0); start_at_step = [int]($Steps / 2); end_at_step = 10000; return_with_leftover_noise = "disable" } }
  "15" = @{ class_type = "VAEDecode"; inputs = @{ samples = @("14", 0); vae = @("8", 0) } }
  "16" = @{ class_type = "CreateVideo"; inputs = @{ images = @("15", 0); fps = $Fps } }
  "17" = @{ class_type = "SaveVideo"; inputs = @{ video = @("16", 0); filename_prefix = $Prefix; format = "auto"; codec = "auto" } }
}
if (-not $CharLora) { $g.Remove("4c") }
# -EndImage: first + last frame fixed (WanFirstLastFrameToVideo), e.g. a turn from a back picture to a front picture
if ($EndImage) {
  $g["11e"] = @{ class_type = "LoadImage"; inputs = @{ image = $EndImage } }
  $g["12"] = @{ class_type = "WanFirstLastFrameToVideo"; inputs = @{ positive = @("9", 0); negative = @("10", 0); vae = @("8", 0); width = $W; height = $H; length = $Frames; batch_size = 1; start_image = @("11", 0); end_image = @("11e", 0) } }
}
try { $r = Invoke-RestMethod -Uri "$base/prompt" -Method Post -Body (@{ prompt = $g; client_id = "claude-wan" } | ConvertTo-Json -Depth 10) -ContentType "application/json" }
catch { "SUBMIT FAILED: " + $_.Exception.Message; if ($_.ErrorDetails) { $_.ErrorDetails.Message }; exit 1 }
$id = $r.prompt_id; "queued $id"
if (-not $Wait) { exit 0 }
$t0 = Get-Date
while ((Get-Date) - $t0 -lt [TimeSpan]::FromMinutes(60)) {
  Start-Sleep 10
  $hist = Invoke-RestMethod "$base/history/$id"
  if ($hist.$id) {
    "status: " + $hist.$id.status.status_str + " after " + [int]((Get-Date) - $t0).TotalSeconds + "s"
    foreach ($m in $hist.$id.status.messages) { if ($m[0] -match "error") { $m[1] | ConvertTo-Json -Depth 5 } }
    foreach ($o in $hist.$id.outputs.PSObject.Properties) { $o.Value | ConvertTo-Json -Depth 5 -Compress }
    exit 0
  }
}
"timeout"
