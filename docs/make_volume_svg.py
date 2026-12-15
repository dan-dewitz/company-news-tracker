"""Generate docs/article_volume.svg: estimated unique articles collected over 2 days.

Model, using the same 11-slot rotation as fetch.py (2 calls every 15 minutes):
- A company's first call returns its backlog: up to 10 articles from the 48-hour window.
- Each later call returns the articles published since its previous call,
  capped at 10 (one page, 1 credit).
- Rates are articles per hour whose title matches the company's query.

Static SVG (no animation, no scripts), so it renders in a GitHub README.

Usage:
    python3 docs/make_volume_svg.py
"""

from pathlib import Path

HOURS, TICK_MIN, PER_TICK, PAGE = 48, 15, 2, 10

# Articles per hour. "measured" = from saved responses (10 newest articles
# divided by the time they span); "assumed" = a guess until real data comes in.
RATES = {
    "NVDA": (9.3, "measured"),
    "BRK.B": (0.4, "measured"),
    "GOOGL/GOOG": (20.8, "measured"),
    "LLY": (1.0, "assumed"),
    "AMZN": (8.0, "assumed"),
    "GE": (0.3, "assumed"),
    "WMT": (2.0, "assumed"),
    "XOM": (1.0, "assumed"),
    "NEE": (0.3, "assumed"),
    "LIN": (0.2, "assumed"),
    "WELL": (0.1, "assumed"),
}
BUSY = {"NVDA", "GOOGL/GOOG", "AMZN"}


def simulate():
    slots = list(RATES)
    last_call = {}
    busy = other = 0.0
    series = [(0, 0.0, 0.0, 0.0)]  # (minute, busy, other, ceiling)
    idx = 0
    for k in range(HOURS * 60 // TICK_MIN):
        now = k * TICK_MIN
        for _ in range(PER_TICK):
            s = slots[idx]
            rate = RATES[s][0]
            hours = 48 if s not in last_call else (now - last_call[s]) / 60
            got = min(PAGE, rate * hours)
            last_call[s] = now
            if s in BUSY:
                busy += got
            else:
                other += got
            idx = (idx + 1) % len(slots)
        series.append((now + TICK_MIN, busy, other, (k + 1) * PER_TICK * PAGE))
    return series


def main():
    series = simulate()
    W, H = 780, 392
    L, R, T, B = 64, 600, 40, 320
    ymax = 4000
    px = lambda m: L + (R - L) * m / (HOURS * 60)
    py = lambda v: B - (B - T) * v / ymax

    def path(values):
        return "M" + " L".join(f"{px(m):.1f},{py(v):.1f}" for m, v in values)

    total = [(m, b + o) for m, b, o, _ in series]
    busy = [(m, b) for m, b, _, _ in series]
    other = [(m, o) for m, _, o, _ in series]
    ceiling = [(m, c) for m, _, _, c in series]

    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
           f'font-family="-apple-system,BlinkMacSystemFont,Segoe UI,Helvetica,Arial,sans-serif">',
           "<style>",
           ":root{--bg:#ffffff;--ink:#1f2328;--sub:#59636e;--grid:#e7e7e7;--axis:#c2c2c2;--s1:#257de0;--s2:#f47230;--s3:#00b894}",
           "@media (prefers-color-scheme:dark){:root{--bg:#0d1117;--ink:#e6edf3;--sub:#9198a1;--grid:#262c33;--axis:#474747;--s1:#338ced;--s2:#e76624;--s3:#00a888}}",
           "text{fill:var(--ink)} .sub{fill:var(--sub)}",
           "</style>",
           f'<rect width="{W}" height="{H}" rx="10" fill="var(--bg)"/>',
           f'<text x="16" y="26" font-size="15" font-weight="600">Estimated unique articles collected over 2 days</text>']

    for v in range(0, ymax + 1, 1000):
        out.append(f'<line x1="{L}" x2="{R}" y1="{py(v):.1f}" y2="{py(v):.1f}" stroke="var(--grid)"/>')
        out.append(f'<text class="sub" x="{L - 8}" y="{py(v) + 4:.1f}" font-size="11" text-anchor="end">{v:,}</text>')
    out.append(f'<line x1="{L}" x2="{R}" y1="{B}" y2="{B}" stroke="var(--axis)"/>')
    for h in range(0, HOURS + 1, 6):
        anchor = "start" if h == 0 else "end" if h == HOURS else "middle"
        out.append(f'<text class="sub" x="{px(h * 60):.1f}" y="{B + 18}" font-size="11" text-anchor="{anchor}">{h}h</text>')
    out.append(f'<line x1="{px(1440):.1f}" x2="{px(1440):.1f}" y1="{T}" y2="{B}" stroke="var(--grid)"/>')
    out.append(f'<text class="sub" x="{px(720):.1f}" y="{B + 36}" font-size="11" text-anchor="middle">Day 1</text>')
    out.append(f'<text class="sub" x="{px(2160):.1f}" y="{B + 36}" font-size="11" text-anchor="middle">Day 2</text>')

    # Ceiling: a limit, drawn as a dashed reference line.
    out.append(f'<path d="{path(ceiling)}" fill="none" stroke="var(--sub)" stroke-width="1.5" stroke-dasharray="6 4"/>')
    for vals, color, width in ((other, "var(--s3)", 2), (busy, "var(--s2)", 2), (total, "var(--s1)", 2.5)):
        out.append(f'<path d="{path(vals)}" fill="none" stroke="{color}" stroke-width="{width}" '
                   f'stroke-linejoin="round" stroke-linecap="round"/>')

    # Direct end labels.
    labels = [
        (ceiling[-1][1], "var(--sub)", f"{ceiling[-1][1]:,.0f}", "Ceiling: every call 10 new"),
        (total[-1][1], "var(--s1)", f"{total[-1][1]:,.0f}", "Total estimate"),
        (busy[-1][1], "var(--s2)", f"{busy[-1][1]:,.0f}", "Nvidia, Alphabet, Amazon"),
        (other[-1][1], "var(--s3)", f"{other[-1][1]:,.0f}", "Other 8 companies"),
    ]
    prev = None
    for v, color, num, name in labels:  # ordered top to bottom
        y = py(v)
        ty = y if prev is None else max(y, prev + 32)  # keep label blocks from overlapping
        prev = ty
        out.append(f'<circle cx="{R:.1f}" cy="{y:.1f}" r="4" fill="{color}" stroke="var(--bg)" stroke-width="2"/>')
        out.append(f'<text x="{R + 10}" y="{ty - 2:.1f}" font-size="12" font-weight="600">{num}</text>')
        out.append(f'<text class="sub" x="{R + 10}" y="{ty + 12:.1f}" font-size="11">{name}</text>')

    out.append(f'<text class="sub" x="16" y="{H - 10}" font-size="11">Estimate: 2 API calls every 15 min; each call returns up to 10 articles. '
               'Rates for Nvidia, Alphabet, Berkshire measured; the rest assumed.</text>')
    out.append("</svg>")

    path_out = Path(__file__).resolve().parent / "article_volume.svg"
    path_out.write_text("\n".join(out))
    day1 = next(t for m, t in total if m == 1440)
    print(f"wrote {path_out}: day 1 ~{day1:,.0f}, 48h ~{total[-1][1]:,.0f} "
          f"(busy {busy[-1][1]:,.0f}, other {other[-1][1]:,.0f}, ceiling {ceiling[-1][1]:,})")


if __name__ == "__main__":
    main()
