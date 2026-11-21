# Slow strip video of noirhx (start picture from noir_v2_start.ps1), 5 chained Wan 2.2 clips of 5 s each.
param([string]$StartPic = "C:\comfyui\output\character\noirhx_v2start2\s5_00001_.png", [int]$Seed = 7100, [string]$Tag = "noirstrip_v2")
Copy-Item $StartPic C:\comfyui\input\noirhx_v2_strip_start.png -Force
$look = "a beautiful adult Black woman in her late twenties with long sleek straight black hair, deep dark brown skin and a slim thick figure, "
$tail = ", very slow deliberate sensual movement, gradual, slow motion, she keeps looking at the camera with a confident smile, same living room, static camera, realistic"
& C:\comfyui\wan_chain.ps1 -Start noirhx_v2_strip_start.png -Tag $Tag -Seed $Seed -Prompts @(
  ($look + "wearing a white crop tank top and blue jeans, she very slowly turns to face the camera, sways her hips and runs her hands down her sides to her waist" + $tail),
  ($look + "wearing a white crop tank top and blue jeans, she very slowly unbuttons her jeans and gradually slides them down her hips and legs, revealing black lace panties, and steps out of the jeans" + $tail),
  ($look + "wearing a white crop tank top and black lace panties, she very slowly lifts the hem of her tank top and gradually pulls it up and off over her head, revealing a black lace bra, then drops the top to the floor" + $tail),
  ($look + "wearing a black lace bra and black lace panties, she very slowly reaches behind her back with both hands, unhooks her bra, gradually slides the straps off her shoulders and lets the bra fall to the floor, topless, bare breasts" + $tail),
  ($look + "topless, wearing only black lace panties, she very slowly hooks her thumbs into the sides of her panties and gradually slides them down her hips and thighs, fully nude" + $tail)
)
