# From the user's favourite frame (f_160.png: front, black lace set, living room): turn around, walk to the sofa, all fours on it.
param([int]$Seed = 7300, [string]$Tag = "noir_turn_couch")
$look = "a beautiful adult Black woman in her twenties with long sleek straight black hair and deep dark brown skin, wearing a black lace bra and black lace panties, "
$tail = ", slow smooth natural movement, same luxury living room at night with a white sofa, static camera, realistic, her skin stays deep dark brown"
& C:\comfyui\wan_chain.ps1 -Start f_160.png -Tag $Tag -Seed $Seed -Prompts @(
  ($look + "she smiles at the camera, then very slowly turns around in place until her back faces the camera, showing her back, her long straight black hair down her back" + $tail),
  ($look + "seen from behind, she slowly walks away from the camera toward the white sofa behind her and stops in front of it" + $tail),
  ($look + "she slowly climbs onto the white sofa and settles on her hands and knees on the seat cushions, on all fours, then looks back over her shoulder at the camera with a smile" + $tail)
)
