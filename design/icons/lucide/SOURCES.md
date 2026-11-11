# Icon sources

The icons in this directory are **verbatim copies** of Lucide static SVGs,
committed so the build never needs the network.

- Upstream: <https://lucide.dev> — static package `lucide-static`
- Fetched from: `https://cdn.jsdelivr.net/npm/lucide-static@latest/icons/<name>.svg`
  (pinned into the tree on 2026-11-10 at `lucide-static v1.70.0`; the six
  navigation icons added for V3.0 on 2026-11-11 came from `v1.71.0`)
- Grid: 24×24, `fill="none"`, `stroke="currentColor"`, `stroke-width="2"`,
  round caps and joins
- Only `<path>`, `<circle>` and `<rect>` are used, which is what
  `tools/gen_icons.py` knows how to convert. A `<rect>` becomes an explicit
  rounded-rectangle path on the desktop side (the platform has no rect
  primitive), keeping its `rx`/`ry` as quarter arcs. Adding an icon that uses
  `<line>`, `<polyline>` or `<ellipse>` makes the generator stop with an explicit
  error rather than emit a half-drawn icon.

`refresh.svg` is upstream `refresh-cw.svg`, renamed to the product vocabulary
("refresh" is the action the console shows). Its geometry is unchanged.
`layout-dashboard` (总览), `layers` (记忆), `git-branch` (流程), `user-round`
(人格), `plug` (接入) and `cpu` (模型) were added for the V3.0 shell so every
navigation destination has one glyph instead of a text-only list.

## Licence

ISC License

Copyright (c) 2026 Lucide Icons and Contributors

Permission to use, copy, modify, and/or distribute this software for any
purpose with or without fee is hereby granted, provided that the above
copyright notice and this permission notice appear in all copies.

THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES
WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF
MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR
ANY SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES
WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN
ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF
OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THIS SOFTWARE.

## Adding an icon

1. Download the SVG into this directory (`<name>.svg`, kebab-case).
2. `python tools/gen_icons.py --write`
3. `python -m unittest tests.test_icons -v`

The generator derives both products from the directory listing, so the web
sprite (`i-<name>`) and the Avalonia resource (`Icon.<Name>`) can never drift.
