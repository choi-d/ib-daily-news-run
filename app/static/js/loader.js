/* index.html 로더: 항상 최신 보고서로 이동 (캐시 우회) */
(function () {
  "use strict";
  var fb = document.body.getAttribute("data-fallback") || "";
  function go(url) { window.location.replace(url); }
  var timer = setTimeout(function () { if (fb) go(fb); }, 4000);   // 응답 지연 시 대비
  fetch("latest.json?t=" + Date.now(), { cache: "no-store" })
    .then(function (r) { return r.ok ? r.json() : null; })
    .then(function (j) {
      clearTimeout(timer);
      if (j && /^\d{4}-\d{2}-\d{2}$/.test(j.report_date || "")) {
        go(j.report_date + ".html?v=" + encodeURIComponent(j.updated_at || Date.now()));
      } else if (fb) { go(fb); }
    })
    .catch(function () { clearTimeout(timer); if (fb) go(fb); });
})();
