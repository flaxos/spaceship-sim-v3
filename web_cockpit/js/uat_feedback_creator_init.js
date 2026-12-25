// Bind Click-to-Pin feedback overlay to /creator context & token without inline scripts (CSP script-src 'self').
window.__ssv3UatFeedback?.setContextProvider(() => ({ surface: "web_creator" }));
window.__ssv3UatFeedback?.setTokenProvider(() => {
  const inp = document.getElementById("creatorTokenInput");
  const v = inp && inp.value ? String(inp.value).trim() : "";
  if (v) return v;
  try {
    return String(localStorage.getItem("ssv3_pu_admin_token") || localStorage.getItem("ssv3_pu_token") || "").trim();
  } catch (_e) {
    return "";
  }
});
