// Awaaz ads: rewarded only, opt-in only, never in the way of the work.
//
// Three placements exist and no others:
//   retry        before an extra attempt, after the score is already on screen
//   extra_story  to open a fourth dossier from the archive
//   rapid_fire   to open a 30-second single-question round
//
// Hard rules encoded here:
//   * showRewarded() is only ever called from an explicit button tap. There is no
//     banner, interstitial or app-open ad anywhere in this file.
//   * An active ad-free window resolves instantly with no UI at all.
//   * If an ad cannot be shown, the user gets the feature anyway. A broken ad
//     network must never cost someone their practice.
//   * The durable ad-free counter is advanced by the server, from AdMob's signed
//     server-to-server callback. Nothing in this file can fake it.
(function () {
  "use strict";

  const LABEL = {
    retry: "another attempt",
    extra_story: "a story from the archive",
    rapid_fire: "a 30-second rapid-fire round",
  };

  let state = null;        // last /api/ads/state payload
  let inflight = null;     // de-dupes concurrent fetches
  const granted = new Set(); // placements unlocked in this tab (native path only)

  // ------------------------------------------------------------ transport
  // Same key and same algorithm as app.js: whoever runs first creates the id and
  // the other reads it back, so a device never ends up with two identities.
  function device() {
    let id = localStorage.getItem("awaaz_device");
    if (!id) {
      id = (crypto.randomUUID ? crypto.randomUUID() : "d-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 10)).replace(/[^A-Za-z0-9_-]/g, "");
      localStorage.setItem("awaaz_device", id);
    }
    return id;
  }

  async function get(path) {
    const res = await fetch(apiUrl("/api" + path), { headers: { "X-Device": device() } });
    if (!res.ok) throw new Error("ads: " + res.status);
    return res.json();
  }

  async function post(path, body) {
    const res = await fetch(apiUrl("/api" + path), {
      method: "POST",
      headers: { "X-Device": device(), "Content-Type": "application/json" },
      body: JSON.stringify(body || {}),
    });
    if (!res.ok) throw new Error("ads: " + res.status);
    return res.json();
  }

  // ------------------------------------------------------------ state
  async function refresh() {
    if (inflight) return inflight;
    inflight = get("/ads/state")
      .then((s) => { state = s; return s; })
      .catch(() => state)
      .finally(() => { inflight = null; });
    return inflight;
  }

  function adFree() {
    return !!(state && state.ad_free_until && new Date(state.ad_free_until) > new Date());
  }

  function canShow(placement) {
    if (!LABEL[placement]) return false;
    if (adFree() || granted.has(placement)) return false;
    return !state || state.placements_enabled !== false ? true : false;
  }

  // ------------------------------------------------------------ native ad
  function admob() {
    const c = window.Capacitor;
    return (c && c.Plugins && c.Plugins.AdMob) || null;
  }

  let initialized = false;

  async function showNative(placement) {
    const P = admob();
    if (!P) return null;
    // The unit id is public (it ships in the APK anyway). Prefer the build-time
    // value so an offline boot cannot stop an ad from loading.
    const adId = (window.AWAAZ_CONFIG && window.AWAAZ_CONFIG.rewardedAdUnit)
      || (window.AWAAZ_ADMOB && window.AWAAZ_ADMOB.rewarded) || "";
    if (!adId) return null;
    try {
      if (!initialized) {
        await P.initialize({});
        initialized = true;
      }
      await P.prepareRewardAds({
        adId,
        // Echoed back on the signed server callback, which is what actually counts.
        ssv: { userId: device(), customData: placement },
      });
      await P.showRewardAds();
      return "native";
    } catch (e) {
      console.warn("rewarded ad unavailable", e);
      return null;
    }
  }

  // ------------------------------------------------------------ dev simulation
  // A plain bordered page that behaves like a rewarded ad so the whole flow is
  // testable in a browser. Only reachable when the server has DEV_ADS=1.
  function showSimulated(placement) {
    return new Promise((resolve, reject) => {
      const mask = document.createElement("div");
      mask.className = "admask";
      mask.innerHTML = `<div class="adbox">
        <p class="label">Advertisement</p>
        <p>Simulated rewarded ad. Watch to unlock ${LABEL[placement]}.</p>
        <p class="adprog" id="adprog">░░░░░░░░░░</p>
        <div class="row"><button id="adskip">Cancel</button></div>
      </div>`;
      document.body.appendChild(mask);

      const prog = mask.querySelector("#adprog");
      let left = 10;
      const done = () => {
        clearInterval(tick);
        mask.remove();
        document.removeEventListener("keydown", onKey);
      };
      const tick = setInterval(() => {
        left -= 1;
        prog.textContent = "█".repeat(10 - left) + "░".repeat(left);
        if (left <= 0) {
          done();
          post("/ads/complete", { placement, format: "rewarded" })
            .then((s) => { state = s; resolve({ granted: true, via: "dev" }); })
            // The ad was watched even if the bookkeeping failed; let them through.
            .catch(() => resolve({ granted: true, via: "dev" }));
        }
      }, 300);
      const onKey = (e) => { if (e.key === "Escape") { done(); reject(new Error("cancelled")); } };
      document.addEventListener("keydown", onKey);
      mask.querySelector("#adskip").onclick = () => { done(); reject(new Error("cancelled")); };
    });
  }

  // ------------------------------------------------------------ the one entry point
  /**
   * @returns {Promise<{granted:boolean, via:"free"|"native"|"dev"|"unavailable"}>}
   * Rejects only when the user themselves cancels.
   */
  async function showRewarded(placement) {
    if (!LABEL[placement]) throw new Error("unknown placement");
    await refresh();

    // Already ad-free, or already unlocked in this tab: no ad, no delay.
    if (adFree()) return { granted: true, via: "free" };
    if (granted.has(placement)) return { granted: true, via: "free" };

    const native = await showNative(placement);
    if (native) {
      granted.add(placement);
      refresh(); // the signed callback may land a moment later
      return { granted: true, via: "native" };
    }

    if (window.AWAAZ_DEV_ADS) {
      const r = await showSimulated(placement);
      return r;
    }

    // No native SDK and no dev mode: the ad simply is not available.
    // Give the feature away rather than break the app over a missing ad.
    return { granted: true, via: "unavailable" };
  }

  window.AwaazAds = {
    placements: Object.keys(LABEL),
    label: (p) => LABEL[p] || p,
    refresh,
    state: () => state,
    adFree,
    canShow,
    showRewarded,
  };
})();
