// Where the Awaaz server lives.
//
// In the browser the app is served by that same server, so a relative path just
// works and apiBase stays empty.
//
// In the Android build there is no local server: Capacitor serves the bundle
// from https://localhost, so "/api/today" would resolve to the WebView itself.
// Point apiBase at the deployed server before building a release APK, e.g.
//
//     apiBase: "https://awaaz.prathamjain.com"
//
// No trailing slash. Nothing else in the app needs to know about this.
window.AWAAZ_CONFIG = {
  apiBase: "",

  // Rewarded ad unit. Public by design: it is compiled into the APK. Set here so
  // the native build does not depend on a successful /api/health call at boot.
  rewardedAdUnit: "ca-app-pub-8265865936262246/7440620596",
};

window.apiUrl = function (path) {
  var base = (window.AWAAZ_CONFIG.apiBase || "").replace(/\/+$/, "");
  if (!base && window.Capacitor) {
    // Say what is actually wrong instead of letting the fetch fail with a bare
    // "cannot reach the server", which sends you hunting in the wrong place.
    throw new Error(
      "No server address is set. Put your deployed Awaaz server URL in " +
      "web/config.js (AWAAZ_CONFIG.apiBase), then run npx cap sync android."
    );
  }
  return base + path;
};
