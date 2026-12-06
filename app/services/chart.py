"""KOSPI/KOSDAQ 이중축 라인 차트를 서버에서 SVG 로 생성.

JS 라이브러리 없이 화면·PDF 모두 동일하게 렌더링된다(외부 의존성/메모리 부담 없음).
"""
from __future__ import annotations

import math
from datetime import date
from xml.sax.saxutils import escape

W, H = 560, 230
PAD_L, PAD_R, PAD_T, PAD_B = 46, 46, 26, 26
COLORS = ("#14307a", "#8fb0e3")
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def nice_scale(lo: float, hi: float, ticks: int = 5) -> tuple[float, float, float]:
    if hi <= lo:
        hi = lo + 1
    raw = (hi - lo) / max(ticks - 1, 1)
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw)
    nlo = math.floor(lo / step) * step
    nhi = math.ceil(hi / step) * step
    return nlo, nhi, step


def _downsample(points: list, max_points: int = 180) -> list:
    if len(points) <= max_points:
        return points
    stride = len(points) / max_points
    out = [points[int(i * stride)] for i in range(max_points)]
    out[-1] = points[-1]
    return out


def render_dual_axis(series: dict[str, list], labels: dict[str, str] | None = None) -> str:
    keys = [k for k in series if series[k]]
    labels = labels or {}
    if not keys:
        return (f'<svg viewBox="0 0 {W} {H}" xmlns="http://www.w3.org/2000/svg" role="img" '
                f'aria-label="차트 데이터 없음"><text x="{W/2}" y="{H/2}" text-anchor="middle" '
                f'fill="#8a94a6" font-size="12">차트 데이터가 아직 없습니다</text></svg>')
    all_dates = sorted({d for k in keys for d, _ in series[k]})
    d0 = date.fromisoformat(all_dates[0]).toordinal()
    d1 = max(date.fromisoformat(all_dates[-1]).toordinal(), d0 + 1)
    pw, ph = W - PAD_L - PAD_R, H - PAD_T - PAD_B

    def x_of(d: str) -> float:
        return PAD_L + (date.fromisoformat(d).toordinal() - d0) / (d1 - d0) * pw

    parts = [f'<svg viewBox="0 0 {W} {H}" xmlns="http://www.w3.org/2000/svg" role="img" '
             f'aria-label="국내 증시 추이" font-family="inherit">']
    scales = []
    for idx, k in enumerate(keys[:2]):
        vals = [v for _, v in series[k]]
        lo, hi, step = nice_scale(min(vals), max(vals))
        # 원본 리포트처럼 0 기준축을 쓰면 변동이 안 보이므로 데이터 범위 기반 축 사용
        scales.append((k, lo, hi, step))

    # 가로 그리드 + 좌축 눈금
    k0, lo0, hi0, st0 = scales[0]
    n_ticks = int(round((hi0 - lo0) / st0))
    for i in range(n_ticks + 1):
        v = lo0 + i * st0
        y = PAD_T + ph - (v - lo0) / (hi0 - lo0) * ph
        parts.append(f'<line x1="{PAD_L}" y1="{y:.1f}" x2="{W-PAD_R}" y2="{y:.1f}" stroke="#e6eaf2" stroke-width="1"/>')
        parts.append(f'<text x="{PAD_L-6}" y="{y+3.5:.1f}" text-anchor="end" font-size="10" fill="#5b6475">{v:,.0f}</text>')
    if len(scales) > 1:
        k1, lo1, hi1, st1 = scales[1]
        n1 = int(round((hi1 - lo1) / st1))
        for i in range(n1 + 1):
            v = lo1 + i * st1
            y = PAD_T + ph - (v - lo1) / (hi1 - lo1) * ph
            parts.append(f'<text x="{W-PAD_R+6}" y="{y+3.5:.1f}" font-size="10" fill="#5b6475">{v:,.0f}</text>')

    # 월 눈금
    seen = set()
    for d in all_dates:
        ym = d[:7]
        if ym in seen:
            continue
        seen.add(ym)
        x = x_of(d)
        if x > W - PAD_R - 10:
            continue
        lab = f"{MONTHS[int(d[5:7]) - 1]}-{d[2:4]}"
        parts.append(f'<line x1="{x:.1f}" y1="{PAD_T+ph}" x2="{x:.1f}" y2="{PAD_T+ph+4}" stroke="#9aa3b5"/>')
        parts.append(f'<text x="{x:.1f}" y="{H-8}" text-anchor="middle" font-size="9.5" fill="#5b6475">{lab}</text>')
    parts.append(f'<line x1="{PAD_L}" y1="{PAD_T+ph}" x2="{W-PAD_R}" y2="{PAD_T+ph}" stroke="#9aa3b5"/>')

    # 라인
    for idx, (k, lo, hi, _st) in enumerate(scales):
        pts = _downsample(series[k])
        path = " ".join(
            f"{'M' if i == 0 else 'L'}{x_of(d):.1f},{PAD_T + ph - (v - lo) / (hi - lo) * ph:.1f}"
            for i, (d, v) in enumerate(pts))
        parts.append(f'<path d="{path}" fill="none" stroke="{COLORS[idx]}" stroke-width="{2.2 if idx == 0 else 1.8}" '
                     f'stroke-linejoin="round" stroke-linecap="round"/>')

    # 범례
    lx = W / 2 - 70
    for idx, (k, *_r) in enumerate(scales):
        x = lx + idx * 90
        parts.append(f'<line x1="{x}" y1="11" x2="{x+22}" y2="11" stroke="{COLORS[idx]}" stroke-width="3"/>')
        parts.append(f'<text x="{x+27}" y="14.5" font-size="10.5" fill="#1d2433">{escape(labels.get(k, k))}</text>')
    parts.append("</svg>")
    return "".join(parts)
