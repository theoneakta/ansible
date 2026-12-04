"use strict";
// Copy buttons on the phone join page.
for (const b of document.querySelectorAll("[data-copy]")) {
  b.addEventListener("click", async () => {
    const t = b.textContent;
    try { await navigator.clipboard.writeText(b.dataset.copy); b.textContent = "Copied"; b.classList.add("done"); }
    catch { b.textContent = "Select and copy"; }
    setTimeout(() => { b.textContent = t; b.classList.remove("done"); }, 2500);
  });
}

// iPads ask for desktop sites and claim to be Macs: show them the phone and tablet steps.
if (!new URLSearchParams(location.search).has("os") && /Macintosh/.test(navigator.userAgent) && navigator.maxTouchPoints > 1
    && document.querySelector(".os")) location.replace("?os=phone");
