"""Generate docs/poll_schedule.svg: an animated day of NewsData polling.

GitHub READMEs can't run JavaScript, but they do play CSS animations inside an
SVG image, so each 15-minute tick is one frame shown in turn.

Each frame: the 2 tickers called at that tick (dark green), each one's next
call at least 12 hours later (light green), and a dashed line 12 hours ahead.

Usage:
    python3 docs/make_schedule_svg.py            # 12 slots (GOOG gets its own call)
    python3 docs/make_schedule_svg.py --slots 11 # one Alphabet slot, as in fetch.py
"""

import sys
from pathlib import Path

TICKERS = ["NVDA", "BRK.B", "GOOGL", "GOOG", "LLY", "AMZN", "GE", "WMT", "XOM", "NEE", "LIN", "WELL"]
TICKS, PER_TICK, TICK_MIN = 96, 2, 15
FRAME_S = 0.6

W, LABEL_W, X0, X1 = 780, 64, 106, 756
TOP, ROW_H = 78, 32


def schedule(slots):
    """One row per slot: each slot is one API call, so a tick lights exactly 2 rows."""
    calls = {s: [] for s in slots}
    by_tick, idx = [], 0
    for k in range(TICKS):
        called = []
        for _ in range(PER_TICK):
            calls[slots[idx]].append(k * TICK_MIN)
            called.append(slots[idx])
            idx = (idx + 1) % len(slots)
        by_tick.append(called)
    return calls, by_tick


def x(minute):
    return X0 + (X1 - X0) * minute / 1440


def hhmm(minute):
    return f"{minute // 60:02d}:{minute % 60:02d}"




def main():
    n_slots = 11 if "--slots" in sys.argv and sys.argv[sys.argv.index("--slots") + 1] == "11" else 12
    # 11 slots: one Alphabet call covers both GOOGL and GOOG, so it gets one row.
    slots = TICKERS if n_slots == 12 else ["GOOGL/GOOG" if t == "GOOGL" else t for t in TICKERS if t != "GOOG"]
    calls, by_tick = schedule(slots)
    H = TOP + ROW_H * len(slots) + 64
    row_y = lambda t: TOP + slots.index(t) * ROW_H + 20
    total = TICKS * FRAME_S
    vis = 100 / TICKS

    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
           f'font-family="-apple-system,BlinkMacSystemFont,Segoe UI,Helvetica,Arial,sans-serif">',
           "<style>",
           ":root{--bg:#ffffff;--ink:#1f2328;--sub:#59636e;--faint:#c8ccd1;--line:#e6e8eb;--now:#0F6E56;--next:#5DCAA5}",
           "@media (prefers-color-scheme:dark){:root{--bg:#0d1117;--ink:#e6edf3;--sub:#9198a1;--faint:#3d444d;--line:#262c33;--now:#1D9E75;--next:#9FE1CB}}",
           "text{fill:var(--ink)} .sub{fill:var(--sub)} .lab{font-size:12px;font-weight:600;fill:var(--sub)}",
           ".f{opacity:0;animation:show %.1fs infinite step-end}" % total,
           "@keyframes show{0%%{opacity:1}%.4f%%{opacity:0}100%%{opacity:0}}" % vis,
           "</style>",
           f'<rect width="{W}" height="{H}" rx="10" fill="var(--bg)"/>',
           f'<text x="16" y="26" font-size="15" font-weight="600">A day of polling: 2 calls every 15 minutes, '
           f'{n_slots} slots in rotation</text>']

    # Static background: row labels, row lines, and a uniform grid with one
    # faint dot per 15-minute tick in every row. The animation shows the calls.
    for t in slots:
        y = row_y(t)
        out.append(f'<text class="lab" x="16" y="{y + 4}">{t}</text>')
        out.append(f'<line x1="{X0}" x2="{X1}" y1="{y + 10}" y2="{y + 10}" stroke="var(--line)"/>')
        for k in range(TICKS):
            out.append(f'<circle cx="{x(k * TICK_MIN):.1f}" cy="{y}" r="1.6" fill="var(--faint)"/>')

    # Hour axis.
    ay = TOP + ROW_H * len(slots) + 16
    for h in range(0, 25, 3):
        anchor = "start" if h == 0 else "end" if h == 24 else "middle"
        out.append(f'<text class="sub" x="{x(h * 60):.1f}" y="{ay}" font-size="11" text-anchor="{anchor}">{h:02d}:00</text>')

    # Legend.
    ly = H - 18
    out.append(f'<circle cx="22" cy="{ly - 4}" r="5" fill="var(--now)"/><text class="sub" x="32" y="{ly}" font-size="12">Called now</text>')
    out.append(f'<circle cx="122" cy="{ly - 4}" r="5" fill="var(--next)"/><text class="sub" x="132" y="{ly}" font-size="12">Next call 12h+ later</text>')
    out.append(f'<line x1="270" x2="288" y1="{ly - 4}" y2="{ly - 4}" stroke="var(--sub)" stroke-width="1.5" stroke-dasharray="5 3"/>'
               f'<text class="sub" x="294" y="{ly}" font-size="12">12 hours later</text>')

    # One frame per tick.
    grid_top, grid_bot = TOP + 4, TOP + ROW_H * len(slots) + 2
    for k, called in enumerate(by_tick):
        now = k * TICK_MIN
        delay = -((TICKS - k) % TICKS) * FRAME_S
        g = [f'<g class="f" style="animation-delay:{delay:.1f}s">']
        g.append(f'<line x1="{x(now):.1f}" x2="{x(now):.1f}" y1="{grid_top}" y2="{grid_bot}" stroke="var(--now)" stroke-width="1.5"/>')
        if now + 720 < 1440:
            xd = x(now + 720)
            g.append(f'<line x1="{xd:.1f}" x2="{xd:.1f}" y1="{grid_top}" y2="{grid_bot}" stroke="var(--sub)" stroke-width="1.5" stroke-dasharray="6 4"/>')
            g.append(f'<text class="sub" x="{xd:.1f}" y="{grid_top - 4}" font-size="11" text-anchor="middle">+12h</text>')
        parts = []
        for t in called:
            y = row_y(t)
            nxt = next((m for m in calls[t] if m - now >= 720), None)
            for m, color in ((now, "var(--now)"), (nxt, "var(--next)")):
                if m is None:
                    continue
                g.append(f'<circle cx="{x(m):.1f}" cy="{y}" r="6" fill="{color}" stroke="var(--bg)" stroke-width="2"/>')
                g.append(f'<text x="{x(m):.1f}" y="{y - 9}" font-size="11" font-weight="600" text-anchor="middle">{hhmm(m)}</text>')
            parts.append(f"{t} again at {hhmm(nxt)}" if nxt is not None else f"{t}: next 12h+ call is tomorrow")
        g.append(f'<text x="16" y="50" font-size="13">{hhmm(now)}: {" and ".join(called)} called. {"; ".join(parts)}.</text>')
        g.append("</g>")
        out.extend(g)

    out.append("</svg>")
    path = Path(__file__).resolve().parent / "poll_schedule.svg"
    path.write_text("\n".join(out))
    print(f"wrote {path} ({path.stat().st_size // 1024} KB, {n_slots} slots, {total:.0f}s loop)")


if __name__ == "__main__":
    main()
