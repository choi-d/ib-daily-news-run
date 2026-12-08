/* IB Daily News Run – 화면 동작 (외부 라이브러리 없음, 이벤트 리스너는 1회만 등록) */
(function () {
  "use strict";
  var csrfMeta = document.querySelector('meta[name="csrf-token"]');
  var CSRF = csrfMeta ? csrfMeta.getAttribute("content") : "";
  var toastEl = document.getElementById("toast");
  var toastTimer = null;
  var pollTimer = null;

  function toast(msg, isErr) {
    if (!toastEl) return;
    toastEl.textContent = msg;                 // textContent → XSS 안전
    toastEl.classList.toggle("err", !!isErr);
    toastEl.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { toastEl.classList.remove("show"); }, 3800);
  }

  function setBusy(btn, busy) {
    if (!btn) return;
    btn.disabled = busy;
    btn.classList.toggle("loading", busy);
  }

  // ---- 날짜 이동 ----
  var sel = document.getElementById("date-select");
  if (sel) {
    sel.addEventListener("change", function () {
      var v = sel.value;
      if (/^\d{4}-\d{2}-\d{2}\.html$/.test(v)) window.location.href = v;          // 정적 사이트
      else if (/^\d{4}-\d{2}-\d{2}$/.test(v)) window.location.href = "/report/" + v;
    });
  }

  // ---- 지금 갱신 ----
  var btnRefresh = document.getElementById("btn-refresh");
  var statusLine = document.getElementById("status-line");

  function poll() {
    fetch("/api/status", { credentials: "same-origin", cache: "no-store" })
      .then(function (r) { return r.json(); })
      .then(function (st) {
        if (st.running) {
          if (statusLine) statusLine.textContent = "데이터 수집 중… (지표·뉴스 병렬 수집, 보통 30초~2분)";
          pollTimer = setTimeout(poll, 3000);
          return;
        }
        clearTimeout(pollTimer);
        setBusy(btnRefresh, false);
        if (st.last_error) { toast("갱신 실패: " + st.last_error, true); return; }
        toast("갱신 완료 – 새로고침합니다.");
        setTimeout(function () {
          window.location.href = st.latest_report ? "/report/" + st.latest_report : "/";
        }, 700);
      })
      .catch(function () { pollTimer = setTimeout(poll, 5000); });
  }

  if (btnRefresh) {
    btnRefresh.addEventListener("click", function () {
      setBusy(btnRefresh, true);
      fetch("/api/refresh", {
        method: "POST", credentials: "same-origin",
        headers: { "X-CSRF-Token": CSRF, "Content-Type": "application/json" }, body: "{}"
      })
        .then(function (r) { return r.json().then(function (b) { return { s: r.status, b: b }; }); })
        .then(function (res) {
          if (res.s === 202 || res.s === 409) { toast("데이터 수집을 시작했습니다."); poll(); }
          else { setBusy(btnRefresh, false); toast(res.b.error || "요청 실패", true); }
        })
        .catch(function () { setBusy(btnRefresh, false); toast("네트워크 오류", true); });
    });
  }

  // ---- PDF 다운로드 (서버 렌더링 → 실패 시 브라우저 인쇄로 폴백) ----
  var btnPdf = document.getElementById("btn-pdf");
  if (btnPdf) {
    btnPdf.addEventListener("click", function () {
      var d = btnPdf.getAttribute("data-date") || "";
      if (!/^\d{4}-\d{2}-\d{2}$/.test(d)) return;
      setBusy(btnPdf, true);
      toast("PDF 생성 중…");
      fetch("/export/pdf/" + d, { credentials: "same-origin" })
        .then(function (r) {
          var ct = r.headers.get("Content-Type") || "";
          if (r.ok && ct.indexOf("application/pdf") === 0) return r.blob();
          throw new Error("fallback");
        })
        .then(function (blob) {
          var url = URL.createObjectURL(blob);
          var a = document.createElement("a");
          a.href = url;
          a.download = d.slice(2).replace(/-/g, "") + "_IB Daily News Run.pdf";
          document.body.appendChild(a);
          a.click();
          a.remove();
          setTimeout(function () { URL.revokeObjectURL(url); }, 4000);   // 메모리 해제
          toast("PDF 다운로드 완료");
        })
        .catch(function () {
          toast("서버 PDF 엔진을 사용할 수 없어 인쇄 창을 엽니다 → 'PDF로 저장'을 선택하세요.");
          setTimeout(function () { window.print(); }, 400);
        })
        .then(function () { setBusy(btnPdf, false); });
    });
  }

  if (statusLine && /수집 중/.test(statusLine.textContent || "")) poll();

  // ---- 정적 사이트: 브라우저/CDN 캐시로 옛 보고서가 보이면 최신본으로 자동 교체 ----
  var body = document.body;
  if (body && body.getAttribute("data-static") === "1" && window.fetch) {
    var pageUpdated = body.getAttribute("data-updated") || "";
    var pageDate = body.getAttribute("data-report-date") || "";
    var isIndex = /(?:\/|index\.html)$/.test(window.location.pathname);
    fetch("latest.json?t=" + Date.now(), { cache: "no-store" })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (latest) {
        if (!latest || !latest.updated_at || latest.updated_at === pageUpdated) return;
        var already = new URLSearchParams(window.location.search).get("v");
        if (isIndex && already !== latest.updated_at) {
          window.location.replace("index.html?v=" + encodeURIComponent(latest.updated_at));
        } else if (!isIndex && latest.report_date && latest.report_date > pageDate) {
          toast("더 최신 보고서(" + latest.report_date + ")가 있습니다. 상단 날짜에서 선택하세요.");
        }
      })
      .catch(function () { /* 오프라인 등 – 무시 */ });
  }
  window.addEventListener("pagehide", function () { clearTimeout(pollTimer); clearTimeout(toastTimer); });
})();
