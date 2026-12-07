// Panel look and rendering, shared by the in-page panel and the settings preview.
(() => {
  const CSS = `
    :host { all: initial; }
    [hidden] { display:none !important; }
    /* Same fonts as the website and settings: Figtree for text, Bricolage Grotesque for headings (shipped with the
       extension and loaded by content.js under their own names; the settings page provides the plain names). */
    :host, .panel, .pill { --display: 'FN Bricolage', 'Bricolage Grotesque', system-ui, sans-serif; }
    * { box-sizing: border-box; font-family: 'FN Figtree', 'Figtree', system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }

    .pill { width:44px; height:44px; display:grid; place-items:center; padding:0;
      border-radius:calc(44px * 15 / 64); border:0; background:none; line-height:0; cursor:pointer;
      box-shadow:0 6px 20px rgba(0,0,0,.25); transition:transform .15s; }
    .pill:hover { transform:scale(1.08); }
    .pill svg, .head svg { display:block; flex:none; }
    /* Loading: a plum ring in the logo's own rounded-square shape (the corners follow border-radius above). */
    .pill.loading { animation:pulse 1.2s ease-out infinite; }
    @keyframes pulse { 0% { box-shadow:0 6px 20px rgba(0,0,0,.25), 0 0 0 0 rgba(126,47,99,.55); }
                       100% { box-shadow:0 6px 20px rgba(0,0,0,.25), 0 0 0 7px rgba(126,47,99,0); } }
    @media (prefers-reduced-motion: reduce) { .pill.loading { animation:none; opacity:.75; } }

    .panel { position:relative; width:360px; height:auto; max-height:min(820px, calc(100vh - 90px));
      min-width:280px; min-height:220px; display:flex; flex-direction:column; animation:drop .18s ease-out;
      background:var(--bg); color:var(--fg); border-radius:18px; box-shadow:0 12px 40px rgba(0,0,0,.28);
      overflow:hidden; font-size:13px; line-height:1.4; }
    .panel.sized { max-height:calc(100vh - 100px); }
    @keyframes drop { from { opacity:0; transform:translateY(8px); } }

    /* Invisible resize zone on the panel's inner corner (away from the screen corner). */
    .rz { position:absolute; width:16px; height:16px; z-index:3; touch-action:none; }
    .rz.tl { top:0; left:0; cursor:nwse-resize; }
    .rz.tr { top:0; right:0; cursor:nesw-resize; }
    .rz.bl { bottom:0; left:0; cursor:nesw-resize; }
    .rz.br { bottom:0; right:0; cursor:nwse-resize; }

    .head { display:flex; align-items:center; gap:8px; padding:9px 10px 9px 14px;
      background:var(--head); color:var(--headFg); font-size:13px; font-weight:600; flex:none; }
    .head .t { flex:1; min-width:0; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; font-family:var(--display); font-weight:700; font-size:14px; }
    .gear, .x, .hfav { background:none; border:0; color:inherit; opacity:.7; cursor:pointer; padding:3px; border-radius:6px; line-height:0; }
    .gear:hover, .x:hover, .hfav:hover { opacity:1; background:rgba(127,127,127,.18); }

    form { display:flex; gap:6px; padding:10px 16px; flex:none; background:var(--card); }
    input { flex:1; min-width:0; padding:7px 12px; border:1.5px solid var(--inputBorder); border-radius:999px; font-size:12.5px; color:var(--fg); background:var(--input); }
    input:focus { outline:none; border-color:var(--accent); }
    form button { padding:7px 14px; border:0; border-radius:999px; background:var(--accent); color:var(--onAccent); font-size:12.5px; font-weight:600; cursor:pointer; }
    .body { flex:1; overflow:auto; padding:12px 16px 16px; }

    h2 { font-family:var(--display); font-size:17px; font-weight:700; letter-spacing:-0.01em; line-height:1.2; margin:0 0 2px; }
    h3 { font-family:var(--display); font-size:14.5px; font-weight:700; letter-spacing:-0.01em; color:var(--fg); margin:16px 0 7px; overflow-wrap:break-word; }
    a { color:var(--accent); text-decoration:none; }
    a:hover { text-decoration:underline; }
    .muted { color:var(--muted); font-size:12px; }
    .meta { display:flex; flex-wrap:wrap; gap:4px 10px; color:var(--muted); font-size:12px; min-width:0; }
    .tier b { overflow-wrap:break-word; }
    .chip { max-width:100%; }

    .accs { display:flex; flex-direction:column; gap:3px; }
    .accbar { height:20px; display:flex; align-items:center; padding:0 8px; border-radius:0 6px 6px 0;
      font-size:11px; font-weight:600; text-transform:lowercase; white-space:nowrap; overflow:hidden; min-width:fit-content; max-width:100%; }
    [dir=rtl] .accbar { border-radius:6px 0 0 6px; }
    .simple .accbar { background:var(--chip) !important; color:var(--fg) !important; border-left:3px solid var(--accent); font-weight:500; }
    /* Simple style: same layout, quieter. */
    .simple .wc .fill, .simple .wc.hi .fill { background:var(--soft); }
    .simple .wc.hi .fill { background:var(--accent); opacity:.75; }
    .simple .pcol .pi { background:var(--chip) !important; color:var(--muted); }
    .simple .gtrack { background:var(--chip); }
    .simple .astrip i, .simple .achip i { filter:grayscale(.85) opacity(.7); }
    .simple .tile { background:var(--chip); backdrop-filter:none; }
    .simple .hero { background:var(--card); }

    .tier { margin:4px 0 8px; }
    .tier b { font-size:12px; display:block; margin-bottom:3px; }
    .chips { display:flex; flex-wrap:wrap; gap:4px; }
    .chip { display:inline-flex; align-items:center; gap:5px; padding:2px 9px 2px 2px; border-radius:8px; background:var(--chip); font-size:12px; }
    .chip.noimg { padding:3px 9px; }
    .chip img { width:22px; height:22px; border-radius:5px; object-fit:cover; background:#fff; flex:none; }

    .wear { display:grid; grid-template-columns:repeat(4, 1fr) 6px repeat(2, 1fr); gap:6px; align-items:end; }
    .wsep { align-self:stretch; width:1px; background:var(--border); margin:0 auto; }
    .wc .wp { display:block; font-size:10px; font-variant-numeric:tabular-nums; margin-bottom:2px; }
    .wc .wi { display:block; font-size:14px; line-height:1; margin:2px 0 1px; }
    .wc .wl { display:block; }
    .wc .wl::first-letter { text-transform:uppercase; }
    .pc { display:grid; grid-template-columns:repeat(auto-fit, minmax(210px, 1fr)); gap:10px 18px; }
    .pcol b { display:block; font-size:12px; margin-bottom:3px; }
    .pcol ul { list-style:none; margin:0; padding:0; display:flex; flex-direction:column; gap:4px; }
    .pcol li { display:grid; grid-template-columns:16px 1fr auto; gap:6px; align-items:start; font-size:12px; line-height:1.35; }
    .pcol .pi { width:16px; height:16px; border-radius:50%; display:grid; place-items:center; color:#fff; margin-top:0; }
    .pcol .pi svg { display:block; }
    .pcol .pro .pi { background:#3f9b62; }
    .pcol .con .pi { background:#c4553f; }
    .pcol em { font-style:normal; font-size:10.5px; color:var(--muted); font-variant-numeric:tabular-nums; margin-top:1px; }
    .chip.nb { cursor:pointer; transition:box-shadow .12s; }
    .chip.nb:hover, .chip.nb.on { box-shadow:0 0 0 2px var(--accent); }
    .notepop { margin:6px 0 2px; padding:10px; border-radius:10px; background:var(--card); border:1px solid var(--border); display:grid; grid-template-columns:48px 1fr; gap:10px; font-size:12px; line-height:1.45; }
    .notepop img { width:48px; height:48px; border-radius:10px; object-fit:cover; background:#fff; }
    .notepop .nn { font-weight:700; font-size:13px; display:flex; justify-content:space-between; gap:8px; }
    .notepop .nn a { font-weight:400; font-size:11px; color:var(--muted); text-decoration:none; }
    .notepop .nn a:hover { color:var(--accent); }
    .notepop .nl { color:var(--label); font-size:11px; font-weight:700; margin-top:5px; }
    .notepop .lat { font-weight:400; color:var(--muted); font-size:11.5px; }
    .notepop .nl + div { margin-bottom:2px; }
    .wc { text-align:center; font-size:10px; line-height:1.2; color:var(--muted); min-width:0; overflow-wrap:anywhere; hyphens:auto; }
    .wc::first-letter { text-transform:uppercase; }
    .wc .track { height:46px; background:var(--chip); border-radius:6px; display:flex; align-items:flex-end; overflow:hidden; margin-bottom:3px; }
    .wc .fill { width:100%; background:var(--soft); border-radius:6px 6px 0 0; }
    .wc.hi .fill { background:var(--accent); }
    .wc.hi { color:var(--fg); font-weight:600; }

    /* All vote blocks flow in one grid: 2 columns at the default width, more when wider,
       and the remaining blocks close up neatly when some are turned off. */
    /* Each block is one grid so labels, bars and counts line up across its rows. */
    .vote { min-width:0; display:grid; grid-template-columns:minmax(0, max-content) minmax(22px, 1fr) auto; column-gap:6px; row-gap:2px; align-items:center; align-content:start; }
    .vote h3, .vote b { grid-column:1 / -1; }
    .vote b { font-size:13px; margin-bottom:3px; overflow-wrap:break-word; }
    .vote b::first-letter { text-transform:uppercase; }
    .vrow { display:contents; font-size:11px; color:var(--muted); }
    .vrow > * { font-size:11px; color:var(--muted); }
    /* Long labels (e.g. "enttäuschende Haltbarkeit") wrap instead of running into the bars. */
    .vrow span { white-space:normal; line-height:1.2; overflow-wrap:break-word; hyphens:auto; min-width:0; }
    .vrow .bar { height:5px; border-radius:3px; background:var(--chip); overflow:hidden; display:block; }
    .vrow .bar i { display:block; height:100%; border-radius:3px; background:var(--soft); }
    .vrow.top .bar i { background:var(--accent); }
    .vrow em { font-style:normal; text-align:right; font-variant-numeric:tabular-nums; min-width:2.4em; }

    .top-info { display:flex; gap:12px; align-items:flex-start; }
    .top-info .photo { width:58px; height:72px; flex:none; border-radius:8px; background:#fff; object-fit:contain; padding:3px; border:1px solid var(--border); }
    .top-info .ti { min-width:0; flex:1; }
    .top-info h2 { overflow-wrap:anywhere; text-wrap:balance; }
    .fav { flex:none; background:none; border:0; padding:4px; margin:-2px -4px 0 0; border-radius:999px; color:var(--muted); cursor:pointer; line-height:0; }
    .fav:hover { color:var(--accent); background:var(--chip); }
    .fav.on { color:var(--accent); }
    .fav.on svg { fill:currentColor; }
    .fav.pop svg { animation:favPop .25s ease-out; }
    @keyframes favPop { 50% { transform:scale(1.25); } }
    @media (prefers-reduced-motion: reduce) { .fav.pop svg { animation:none; } }

    .sims { display:grid; grid-template-columns:repeat(auto-fill, minmax(150px, 1fr)); gap:6px; }
    .simc { display:flex; align-items:center; gap:8px; padding:6px 8px; border-radius:12px; background:var(--card); color:var(--fg); min-width:0; }
    .simc:hover { background:var(--chip); text-decoration:none; }
    .simc img { width:30px; height:30px; object-fit:contain; flex:none; border-radius:4px; background:#fff; }
    .ph { display:grid; place-items:center; flex:none; overflow:hidden; }
    .ph svg { height:100%; width:auto; display:block; }
    .ph text { font-family:var(--display); font-weight:700; fill:#2b1426; text-anchor:middle; }
    .simc .ph { width:30px; height:30px; }
    .row3 .simc .ph { width:52px; height:52px; }
    .simc .ph text { display:none; }
    .simc .t { min-width:0; display:flex; flex-direction:column; }
    .simc .n { font-size:12px; font-weight:600; line-height:1.25; overflow:hidden; display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; }
    .simc .b { display:flex; align-items:center; gap:4px; min-width:0; font-size:11px; color:var(--muted); }
    .simc .bn { min-width:0; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
    .simc .b .badge { flex:none; margin:0; }

    .badge { display:inline-block; margin-inline-start:4px; padding:0 7px; border-radius:999px; background:var(--accent); color:var(--onAccent);
      font-size:10.5px; font-weight:700; vertical-align:1px; }

    .perml { display:grid; grid-template-columns:auto auto 1fr; min-width:0; gap:3px 12px; font-size:12px; align-items:baseline; }
    .perml .ml { font-weight:600; }
    .perml .pp { color:var(--muted); text-align:end; font-variant-numeric:tabular-nums; }
    .perml.others { grid-template-columns:minmax(0,1fr) auto auto auto; }
    .perml.others a.ml { color:var(--fg); text-decoration:none; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; font-weight:500; }
    .perml.others a.ml:hover { color:var(--accent); text-decoration:underline; }
    .perml.others a.ml.cm::after { content:' •'; color:var(--soft); }
    .cmnote { margin-top:6px; font-size:11px; color:var(--muted); }
    .deal { display:inline-block; padding:0 7px; border:1px solid currentColor; border-radius:999px; font-size:10.5px; font-weight:600; vertical-align:1px; cursor:help; }
    .deal.great { color:var(--good); } .deal.fair { color:var(--muted); } .deal.over { color:var(--bad); }
    .perml .sz, .perml .pr { white-space:nowrap; color:var(--muted); }
    .sizes { display:flex; flex-direction:column; gap:6px; }
    .low { margin-top:6px; font-size:11px; color:var(--muted); }
    .low a { color:inherit; text-decoration:underline; text-decoration-color:var(--border); }
    .low a:hover { color:var(--accent); }
    .ask { margin:0 0 8px; padding:10px 12px; border-radius:12px; background:var(--card); border:1px solid var(--border); font-size:12px; }
    .ask b { display:block; font-family:var(--display); font-size:13.5px; font-weight:700; }
    .ask p { margin:4px 0 8px; color:var(--muted); line-height:1.45; }
    .ask p a { color:var(--accent); }
    .ask-btns { display:flex; gap:6px; flex-wrap:wrap; }
    .ask-btns button { border:0; border-radius:999px; padding:6px 13px; font-size:12px; font-weight:600; cursor:pointer; }
    .ask-on { background:var(--accent); color:var(--onAccent); }
    .ask-no { background:none; color:var(--accent); box-shadow:inset 0 0 0 1.5px var(--soft); }
    .teaser { display:block; margin-top:6px; font-size:11.5px; }
    .own { margin-top:6px; font-size:11px; color:var(--muted); }
    /* Same see-through look as the summary tiles, so it sits well on the coloured header. */
    .rate { display:inline-flex; align-items:center; gap:5px; margin-top:7px; padding:4px 11px; border-radius:999px; font-size:11.5px; font-weight:600; text-decoration:none; color:inherit; background:color-mix(in srgb, var(--bg) 78%, transparent); backdrop-filter:blur(4px); }
    .rate:hover { background:var(--bg); color:var(--accent); }
    .simple .rate { background:var(--chip); backdrop-filter:none; }
    .chip .ok { font-style:normal; font-weight:700; color:var(--good); margin-inline-start:4px; }
    .sz-card { background:var(--card); border-radius:12px; padding:8px 10px; font-size:12px; }
    .sz-top { display:grid; grid-template-columns:auto auto 1fr; gap:12px; align-items:baseline; }
    .sz-top .pr { color:var(--muted); white-space:nowrap; }
    .sz-top .pp { text-align:end; color:var(--muted); font-variant-numeric:tabular-nums; white-space:nowrap; }
    .rng { display:grid; grid-template-columns:auto 1fr auto; gap:8px; align-items:center; margin-top:7px; font-size:10.5px; color:var(--muted); font-variant-numeric:tabular-nums; }
    .rng .bar { position:relative; height:4px; border-radius:2px; background:var(--chip); margin-inline:5px; }
    .rng .tk, .rng .me { position:absolute; top:50%; translate:-50% -50%; border-radius:50%; }
    .rng .tk { width:6px; height:6px; background:var(--muted); opacity:.55; }
    .rng .me { width:11px; height:11px; background:var(--accent); box-shadow:0 0 0 2px var(--card); }
    .rng .me.great { background:var(--good); } .rng .me.over { background:var(--bad); }
    .why { display:flex; flex-wrap:wrap; align-items:center; gap:4px 8px; margin-top:6px; font-size:11px; color:var(--muted); }
    .why a { color:inherit; text-decoration:underline; text-decoration-color:var(--border); }
    .why a:hover { color:var(--accent); }
    .spin.sm { width:11px; height:11px; border-width:2px; margin:0; }
    .more { margin-top:4px; border:0; background:none; color:var(--accent); cursor:pointer; font:inherit; font-size:12px; padding:0; }
    .cands { display:flex; flex-direction:column; gap:6px; margin-top:8px; }
    .cand { display:flex; align-items:center; gap:10px; padding:6px 8px; border-radius:10px; background:var(--card); border:1px solid var(--border); cursor:pointer; text-align:start; font:inherit; color:var(--fg); }
    .cand:hover { outline:2px solid var(--accent); }
    .cand img { width:30px; height:40px; object-fit:contain; border-radius:4px; background:#fff; flex:none; }
    .cand .n { font-weight:600; display:block; }
    .cand .b { color:var(--muted); font-size:11.5px; text-transform:capitalize; }


    /* 6. Slim header: the search field only shows after clicking the magnifier (or when nothing was found). */
    .panel:not(.searching) form { display:none; }
    .srch { background:none; border:0; color:inherit; opacity:.7; cursor:pointer; padding:3px; border-radius:6px; line-height:0; }
    .srch:hover, .panel.searching .srch { opacity:1; background:rgba(127,127,127,.18); }

    /* 4. Hero: name and photo on a soft wash of the perfume's own accord colours. */
    .hero { margin:-12px -14px 0; padding:14px 14px 12px; background:var(--card); border-bottom:1px solid var(--border); }
    .hero .photo { box-shadow:0 2px 8px rgba(0,0,0,.08); }

    /* 1. Summary tiles. */
    .tiles { display:grid; grid-template-columns:repeat(auto-fit, minmax(128px, 1fr)); gap:8px; margin-top:12px; }
    .tile { min-width:0; padding:8px 11px; border-radius:10px; background:color-mix(in srgb, var(--bg) 78%, transparent);
      display:flex; flex-direction:column; gap:1px; backdrop-filter:blur(4px); }
    .tile b { font-size:12.5px; line-height:1.25; overflow-wrap:anywhere; display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; overflow:hidden; }
    .tile b::first-letter { text-transform:uppercase; }
    .tile .ic { letter-spacing:3px; font-size:15px; line-height:1.1; }
    .tile span { text-transform:none; }
    .tile span { text-transform:lowercase; } .tile span::first-letter { text-transform:uppercase; }
    .tile span { font-size:10px; color:var(--muted); overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }

    /* 3. Accord strip. */
    .astrip { display:flex; height:20px; border-radius:8px; overflow:hidden; gap:2px; }
    .astrip i { display:block; min-width:6px; }
    .achips { display:flex; flex-wrap:wrap; gap:4px 10px; margin-top:7px; }
    .achip { display:inline-flex; align-items:center; gap:5px; font-size:11.5px; }
    .achip i { width:9px; height:9px; border-radius:50%; flex:none; box-shadow:inset 0 0 0 1px color-mix(in srgb, var(--fg) 16%, transparent); }

    /* 5. Notes pyramid, as on fragrancenotes.app's perfume pages: the layers on a rail that deepens from a light tint
       (top notes, gone first) to the theme's accent (base notes, stay longest), each layer with when you smell it.
       Rich style shows the notes as picture tiles (a letter when there is no picture); Simple keeps small chips. */
    .pyr { display:flex; flex-direction:column; }
    .pyr:not(.flat) { padding-inline-start:22px; }
    .pyr .tier { margin:0; position:relative; padding:10px 0 12px; }
    .pyr .tier:first-child { padding-top:2px; }
    .pyr .tier + .tier { border-top:1px dashed var(--border); }
    .pyr .lv0 { --dot:color-mix(in srgb, var(--accent) 28%, var(--bg)); --next:color-mix(in srgb, var(--accent) 62%, var(--bg)); }
    .pyr .lv1 { --dot:color-mix(in srgb, var(--accent) 62%, var(--bg)); --next:var(--accent); }
    .pyr .lv2, .pyr .lv3 { --dot:var(--accent); --next:var(--accent); }
    .pyr:not(.flat) .tier:not(:last-child)::before { content:''; position:absolute; inset-inline-start:-16px; top:18px; bottom:-19px;
      width:2px; border-radius:2px; background:linear-gradient(var(--dot), var(--next)); }
    .pyr:not(.flat) .tier:first-child:not(:last-child)::before { top:10px; bottom:-19px; }
    .pyr .tl { position:relative; display:flex; flex-wrap:wrap; align-items:baseline; gap:2px 8px; margin-bottom:8px; }
    .pyr .tl b { font-family:var(--display); font-weight:700; font-size:13px; color:var(--fg); }
    .pyr .tl b { text-transform:lowercase; } .pyr .tl b::first-letter { text-transform:uppercase; }
    .pyr .tl small { font-size:11px; color:var(--muted); }
    .pyr:not(.flat) .tl::before { content:''; position:absolute; z-index:1; inset-inline-start:-21px; top:2px; width:12px; height:12px;
      border-radius:50%; background:var(--dot); box-shadow:0 0 0 3px var(--bg); }
    .pyr .notepop { margin:10px 0 0; }
    .pyr .chips { align-content:center; }
    .pyr .chip { padding:2px 10px 2px 2px; font-size:12px; }
    .pyr .chip img { width:28px; height:28px; }
    .pyr .chip.noimg { padding:5px 10px; }
    .chip .ni { display:none; }
    .pyr.tiles .chips { display:grid; grid-template-columns:repeat(auto-fill, minmax(54px, 1fr)); gap:10px 4px; }
    .pyr.tiles .chip, .pyr.tiles .chip.noimg { position:relative; flex-direction:column; justify-content:flex-start; gap:5px; padding:0;
      background:none; font-size:11px; line-height:1.2; text-align:center; overflow-wrap:break-word; hyphens:auto; cursor:pointer; }
    .pyr.tiles .chip img, .pyr.tiles .chip .ni { width:44px; height:44px; border-radius:12px; box-shadow:0 0 0 1px var(--border); transition:box-shadow .15s; }
    .pyr.tiles .chip .ni { display:grid; place-items:center; background:var(--chip); color:var(--muted); font:700 18px/1 var(--display); }
    .pyr.tiles .chip:hover img, .pyr.tiles .chip:hover .ni, .pyr.tiles .chip.on img, .pyr.tiles .chip.on .ni,
    .pyr.tiles .chip:focus-visible img, .pyr.tiles .chip:focus-visible .ni { box-shadow:0 0 0 2px var(--accent); }
    .pyr.tiles .chip:focus-visible { outline:none; }
    .pyr.tiles .chip.nb:hover, .pyr.tiles .chip.nb.on { box-shadow:none; }   /* only the picture is outlined */
    .pyr.tiles .chip .ok { position:absolute; top:-4px; inset-inline-end:calc(50% - 28px); margin:0; width:16px; height:16px; border-radius:50%;
      display:grid; place-items:center; background:var(--bg); font-size:10px; box-shadow:0 0 0 1px var(--border); }

    /* 2. Vote lines. */
    .votes { display:flex; flex-direction:column; gap:0; margin-top:12px; border-top:1px solid var(--border); }
    details.vline { border-bottom:1px solid var(--border); }
    details.vline > summary { list-style:none; cursor:pointer; display:grid; grid-template-columns:minmax(0, 1fr) auto minmax(0, 1.1fr) 10px;
      align-items:center; gap:10px; padding:8px 0; font-size:12px; }
    details.vline > summary::-webkit-details-marker { display:none; }
    details.vline > summary::after { content:'▾'; color:var(--muted); font-size:10px; transition:transform .15s; }
    details.vline[open] > summary::after { transform:rotate(180deg); }
    .vline .vt { color:var(--label); font-size:12px; font-weight:600; overflow-wrap:break-word; hyphens:auto; line-height:1.25; }
    .vline summary b { font-size:12.5px; overflow-wrap:break-word; hyphens:auto; line-height:1.25; text-align:end; }
    .vline summary b::first-letter { text-transform:uppercase; }
    .dots { display:inline-flex; gap:3px; width:68px; }
    .dots i { width:8px; height:8px; border-radius:50%; background:var(--chip); box-shadow:inset 0 0 0 1px var(--border); }
    .dots i.f { background:var(--accent); box-shadow:none; }
    details.vline .vote { padding:0 0 10px; }
    .gscale { display:inline-flex; align-items:center; gap:4px; width:68px; }
    .gscale .gs { font-size:11px; color:var(--muted); line-height:1; }
    .gtrack { position:relative; flex:1; height:6px; border-radius:3px;
      background:linear-gradient(90deg, #e58bb4, #c9b6d9 50%, #7fa6d9); }
    .gtrack i { position:absolute; top:50%; width:11px; height:11px; border-radius:50%; background:var(--bg);
      border:2px solid var(--fg); transform:translate(-50%, -50%); }

    /* Similar perfumes: three small bottle cards side by side. */
    .sims.row3 { display:grid; grid-template-columns:repeat(3, minmax(0, 1fr)); gap:8px; }
    .row3 .simc { flex-direction:column; align-items:center; text-align:center; gap:5px; padding:8px 6px; min-width:0; overflow:hidden; }
    .row3 .simc img { width:52px; height:52px; border-radius:8px; }
    .row3 .simc .t { align-items:center; width:100%; min-width:0; }
    .row3 .simc .n { font-size:11.5px; width:100%; overflow-wrap:anywhere; }
    .row3 .simc .b { flex-direction:column; gap:3px; width:100%; font-size:10.5px; }
    .row3 .simc .bn { display:block; width:100%; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }

    /* Loading placeholder. */
    .sk { display:block; border-radius:6px; background:linear-gradient(90deg, var(--chip) 0%, var(--border) 50%, var(--chip) 100%);
      background-size:200% 100%; animation:shimmer 1.3s ease-in-out infinite; }
    @keyframes shimmer { from { background-position:100% 0; } to { background-position:-100% 0; } }
    .skel { display:flex; flex-direction:column; gap:6px; }
    .sk-hero { display:flex; gap:12px; margin-bottom:6px; }
    .sk-hero > div { flex:1; display:flex; flex-direction:column; gap:8px; padding-top:4px; }
    .sk-photo { width:58px; height:72px; border-radius:8px; flex:none; }
    .sk-l { height:12px; }
    .w70 { width:70%; } .w40 { width:40%; }
    .sk-tiles { display:grid; grid-template-columns:1fr 1fr; gap:6px; margin-bottom:10px; }
    .sk-tiles .sk { height:38px; border-radius:10px; }
    .sk-h { width:110px; height:10px; margin:12px 0 4px; }
    .sk-bar { height:18px; }
    .sk-chips { display:flex; flex-wrap:wrap; gap:5px; }
    .sk-chips .sk { height:28px; border-radius:999px; }

    /* "Results ready" dot on the flower button. */
    .pill { position:relative; }
    .pill.ready::after { content:''; position:absolute; top:-3px; right:-3px; width:11px; height:11px; border-radius:50%;
      background:#4cc38a; box-shadow:0 0 0 2px var(--head); animation:pop .25s ease-out; }
    @keyframes pop { from { transform:scale(0); } }

    /* Calmer surfaces: fewer lines, more room between sections. */
    .body { padding:12px 16px 16px; }
    h3 { margin:20px 0 8px; }
    .hero { margin:-12px -16px 0; padding:16px 16px 14px; border-bottom:0; }
    .votes { border-top:0; margin-top:18px; gap:2px; }
    details.vline { border-bottom:0; border-radius:8px; padding:0 8px; margin:0 -8px; }
    details.vline:hover, details.vline[open] { background:var(--card); }
    details.others { margin-top:10px; border-radius:12px; background:var(--card); }
    details.others > summary { list-style:none; cursor:pointer; display:flex; align-items:center; gap:8px; padding:8px 10px; font-size:12px; }
    details.others > summary::-webkit-details-marker { display:none; }
    details.others > summary::after { content:'▾'; color:var(--muted); font-size:10px; transition:transform .15s; }
    details.others[open] > summary::after { transform:rotate(180deg); }
    details.others .ot { flex:1; min-width:0; color:var(--muted); }
    details.others .down { color:var(--accent); font-weight:700; font-variant-numeric:tabular-nums; }
    details.others > :not(summary) { margin-inline:10px; }
    details.others > :last-child { margin-bottom:10px; }
    details.others .perml { margin-top:2px; }
    .notepop { border:0; }
    .cand { border:0; }
    .top-info .photo { border:0; }
    /* the photo frame of fragrancenotes.app: a white mat, rounded photo, thin edge, soft shadow */
    .top-info .photo, .hero .photo { background:#fff; padding:5px; border:0; border-radius:10px; box-shadow:0 0 0 1px rgba(43,20,38,.12), 0 8px 18px -12px rgba(43,20,38,.5); }
    .foot { margin-top:20px; }

    .foot { margin-top:20px; display:flex; justify-content:space-between; gap:8px; }
    .linkbtn.back { display:block; margin-top:10px; text-align:start; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; max-width:100%; }
    .linkbtn { background:none; border:0; color:var(--accent); font-size:12px; cursor:pointer; padding:0; }
    .msg { padding:6px 0; }
    /* The spinner is the logo's rounded square (corners 15/64 of its size), turning. */
    .spin { width:18px; height:18px; border:2px solid var(--chip); border-top-color:var(--accent); border-radius:23%;
      animation:s .9s cubic-bezier(.6,.1,.4,.9) infinite; display:inline-block; vertical-align:middle; margin-right:8px; }
    @keyframes s { to { transform:rotate(360deg); } }
    @media (prefers-reduced-motion: reduce) { .spin { animation-duration:2.4s; } }
  `;

  // The Fragrance Notes logo (fn monogram, the same as the extension icon): the button on shop pages, the panel header.
  // Small sizes use the version with bigger letters. Kept under the old name flower() for the callers.
  const logo = FN.logo;   // settings.js
  const flower = logo;
  const heartIcon = `<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" aria-hidden="true"><path d="M12 20.5s-7.5-4.6-9.3-9.2C1.4 8 3.4 4.5 7 4.5c2.1 0 3.6 1.2 5 3 1.4-1.8 2.9-3 5-3 3.6 0 5.6 3.5 4.3 6.8-1.8 4.6-9.3 9.2-9.3 9.2z"/></svg>`;
  const closeIcon = `<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"/></svg>`;
  const gearIcon = `<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06A1.65 1.65 0 0 0 4.68 15a1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06A1.65 1.65 0 0 0 9 4.68a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06A1.65 1.65 0 0 0 19.4 9c.2.6.77 1 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg>`;

  const searchIcon = `<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>`;

  // CSS variables for a theme.
  function themeCss(themeKey) {
    const base = FN.THEMES[themeKey] || FN.THEMES.plum;
    // --good / --bad: the "Great deal" and "Overpriced" labels, readable on light and dark backgrounds.
    const t = { onAccent: '#ffffff', good: base.dark ? '#7fd6a3' : '#2b7a4b', bad: base.dark ? '#f2998f' : '#b3402f', ...base };
    return `:host { ${Object.entries(t).filter(([k]) => k !== 'name' && k !== 'dark').map(([k, v]) => `--${k}:${v};`).join(' ')} }`;
  }

  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const fmt = n => (n >= 10000 ? (n / 1000).toFixed(0) + 'k' : n >= 1000 ? (n / 1000).toFixed(1).replace(/\.0$/, '') + 'k' : String(n));
  const safeColor = (c, fallback) =>
    /^(#[0-9a-f]{3,8}|rgba?\([\d\s.,%]+\))$/i.test(String(c || '').trim()) ? c.trim() : fallback;

  // No photo: the drawn bottle the website uses (server/pages.py placeholder), in the perfume's accord colours with its
  // name on the label (hidden where the bottle is too small to read it).
  let bottles = 0;
  function bottle(name, colours, cls) {
    let cols = colours.map(c => safeColor(c, '')).filter(Boolean).slice(0, 3);
    if (!cols.length) cols = ['#c58bb0', '#7e2f63'];
    if (cols.length === 1) cols = [cols[0], cols[0]];
    const id = 'fnph' + (++bottles);
    const words = String(name).split(/\s+/).filter(Boolean);
    let lines = [String(name).slice(0, 22)];
    if (String(name).length > 11 && words.length > 1) {   // two lines, split at the word nearest the middle
      let best = 1;
      for (let i = 1; i < words.length; i++) {
        const diff = j => Math.abs(words.slice(0, j).join(' ').length - words.slice(j).join(' ').length);
        if (diff(i) < diff(best)) best = i;
      }
      lines = [words.slice(0, best).join(' ').slice(0, 22), words.slice(best).join(' ').slice(0, 22)];
    }
    const size = Math.min(11.5, 58 / (0.56 * Math.max(1, ...lines.map(x => x.length))));
    const y0 = 104 - (lines.length - 1) * size * 0.6;
    return `<span class="${cls}" aria-hidden="true"><svg viewBox="0 0 100 150" focusable="false"><defs><linearGradient id="${id}" x1="0" y1="0" x2="1" y2="1">${
      cols.map((c, i) => `<stop offset="${(i / (cols.length - 1)).toFixed(2)}" stop-color="${c}"/>`).join('')}</linearGradient></defs>` +
      '<rect x="39" y="8" width="22" height="20" rx="4" fill="#2b1426"/><rect x="33" y="27" width="34" height="9" rx="2" fill="#4a1a3b"/>' +
      `<rect x="14" y="36" width="72" height="106" rx="12" fill="url(#${id})"/><rect x="14" y="36" width="72" height="106" rx="12" fill="#fff" opacity=".18"/>` +
      `<rect x="18" y="${(y0 - size - 6).toFixed(1)}" width="64" height="${(lines.length * size * 1.15 + 12).toFixed(1)}" rx="3" fill="#fff" opacity=".92"/>${
      lines.map((x, i) => `<text x="50" y="${(y0 + i * size * 1.15).toFixed(1)}" font-size="${size.toFixed(1)}">${esc(x)}</text>`).join('')}</svg></span>`;
  }

  // Builds the results HTML (d: FN.panelData). `opts.allowRemote` lets the settings preview use our own https photos;
  // on shop pages only embedded (data:) images are used.
  function renderBody(d, S, opts = {}) {
    const on = S.sections;
    const accs = d.accords || [];   // worked out from the notes shops confirmed (server/accords.py)
    const simple = S.style === 'simple';   // same layout, but quieter: no emoji, note pictures or colour washes
    // Dark themes: tone the bright accord colours down by mixing them with the background.
    const isDark = !!(FN.THEMES[FN.resolveTheme ? FN.resolveTheme(S) : S.theme] || {}).dark;
    const accBg = c => { const v = safeColor(c, 'var(--soft)'); return isDark ? `color-mix(in oklab, ${v} 58%, var(--bg))` : v; };
    const accFg = c => isDark ? 'var(--fg)' : safeColor(c, 'var(--fg)');
    const L = d.labels || {};
    const T = key => L[key] || FN.t(S.lang, key);
    const okSrc = src => !!src && (/^data:image\//.test(src) || (!!opts.allowRemote && /^https:\/\/api\.fragrancenotes\.app\/photo\//.test(src)));
    const okImg = src => S.style !== 'simple' && okSrc(src);

    // Vote line: "Longevity ●●●●○ Long lasting". The dots show where the average vote sits on the scale
    // (for gender: one dot marks the position between female and male). Click to open all votes.
    const meanIndex = v => {
      const tot = v.rows.reduce((a, r) => a + r.n, 0) || 1;
      return v.rows.reduce((a, r, i) => a + i * r.n, 0) / tot;
    };
    const dots = (v, single) => {
      const n = v.rows.length, pos = Math.round(meanIndex(v));
      return `<span class="dots">${v.rows.map((r, i) => `<i class="${single ? (i === pos ? 'f' : '') : (i <= pos ? 'f' : '')}"></i>`).join('')}</span>`;
    };
    // Gender: a female ↔ male scale with a marker where the votes lean, instead of dots.
    const gscale = v => {
      const pos = v.rows.length > 1 ? meanIndex(v) / (v.rows.length - 1) * 100 : 50;
      return `<span class="gscale"><span class="gs">♀</span><span class="gtrack"><i style="left:${pos.toFixed(1)}%"></i></span><span class="gs">♂</span></span>`;
    };
    const voteBlock = (title, v, single = false) => {
      if (!v) return '';
      const max = Math.max(...v.rows.map(r => r.n), 1);
      return `<details class="vline"><summary><span class="vt">${title}</span>${single ? gscale(v) : dots(v)}<b>${esc(v.top)}</b></summary><div class="vote">${v.rows.map(r =>
        `<div class="vrow ${r.label === v.top ? 'top' : ''}" title="${r.n} votes"><span>${esc(r.label)}</span><span class="bar"><i style="width:${Math.max(3, Math.round(r.n / max * 100))}%"></i></span><em>${fmt(r.n)}</em></div>`
      ).join('')}</div></details>`;
    };
    // When to wear: seasons and day/night as two groups, each bar its share of the group (worked out from the accords,
    // d.wearEstimated, so the heading says "based on its notes"); the favourites are highlighted.
    const WEAR_ICONS = simple ? ['', '', '', '', '', ''] : ['❄️', '🌱', '☀️', '🍂', '🌞', '🌙'];
    const wearBlock = w => {
      if (!w || !w.some(x => x.n)) return '';
      const groups = [w.slice(0, 4).map((x, i) => ({ ...x, icon: WEAR_ICONS[i] })), w.slice(4, 6).map((x, i) => ({ ...x, icon: WEAR_ICONS[4 + i] }))];
      const cols = groups.map(g => {
        const sum = g.reduce((a, x) => a + x.n, 0) || 1, max = Math.max(...g.map(x => x.n), 1);
        return g.map(x => {
          const share = Math.round(x.n / sum * 100), top = x.n >= max * 0.85;
          return `<div class="wc ${top ? 'hi' : ''}" title="${esc(x.label)}: ${share}%"><span class="wp">${share}%</span><div class="track"><div class="fill" style="height:${Math.max(6, Math.round(x.n / max * 100))}%"></div></div>${x.icon ? `<span class="wi">${x.icon}</span>` : ''}<span class="wl">${esc(x.label)}</span></div>`;
        }).join('');
      });
      return `<h3>${esc(T('wear'))}${d.wearEstimated ? ` <small class="muted">· ${esc(FN.t(S.lang, 'fromNotes'))}</small>` : ''}</h3><div class="wear">${cols[0]}<span class="wsep"></span>${cols[1]}</div>`;
    };

    const noteChip = n => {
      const name = typeof n === 'string' ? n : n.name;
      const img = typeof n === 'string' ? '' : n.img;
      const url = typeof n === 'string' ? '' : n.url || '';
      // Every note opens its pop-up with its description from fragrancenotes.app.
      const attrs = ` data-note="${esc(url)}" data-name="${esc(name)}" data-img="${esc(okImg(img) ? img : '')}" role="button" tabindex="0"`;
      return okImg(img)
        ? `<span class="chip nb"${attrs}><img src="${esc(img)}" alt="">${esc(name)}</span>`
        : `<span class="chip noimg nb"${attrs}><b class="ni" aria-hidden="true">${esc([...name.trim()][0] || '·')}</b>${esc(name)}</span>`;
    };
    const votes = [
      on.longevity && voteBlock(esc(T('longevity')), d.longevity),
      on.sillage && voteBlock(esc(T('sillage')), d.sillage),
      on.priceValue && voteBlock(esc(T('priceValue')), d.priceValue),
      on.gender && voteBlock(esc(T('gender')), d.gender, true)
    ].filter(Boolean).join('');
    const photo = !on.photo ? '' : okSrc(d.photo) ? `<img class="photo" src="${esc(d.photo)}" alt="">`
      : bottle(d.name || d.title || '', accs.map(a => a.bg), 'photo ph');
    const maxAcc = Math.max(...accs.map(a => a.width), 1);
    const simCard = s => `<a class="simc" href="${esc(s.url)}" target="_blank" rel="noopener" title="${esc((s.brand ? s.brand + ' – ' : '') + s.name)}">${okImg(s.img) ? `<img src="${esc(s.img)}" alt="">` : simple ? '' : bottle(s.name, [], 'ph')}<span class="t"><span class="n">${esc(s.name)}</span>${s.brand ? `<span class="b"><span class="bn">${esc(s.brand)}</span></span>` : ''}</span></a>`;

    // Price per ml, from the sizes and prices on the shop page.
    const prices = opts.prices || [];
    const bestPer = prices.length ? Math.min(...prices.map(x => x.price / x.ml)) : 0;
    const money = (n, cur) => { try { return new Intl.NumberFormat(S.lang, { style: 'currency', currency: cur || 'EUR' }).format(n); } catch { return (cur || '') + ' ' + n.toFixed(2); } };
    const C = opts.community;   // shared prices (opt-in), see the deal label further down
    // Price per ml at other shops the user looked at this perfume (saved locally while browsing).
    // Other shops: prices you saw yourself on other shops (opts.elsewhere),
    // merged into one list — one line per shop (its cheapest per ml), cheapest first.
    const herePer = prices.length ? bestPer : Infinity;
    const hereCur = prices[0]?.currency;
    let ago = () => '';
    try {
      const rtf = new Intl.RelativeTimeFormat(S.lang, { numeric: 'auto' });
      ago = t => { const d = Math.round((t - Date.now()) / 864e5); return Math.abs(d) < 30 ? rtf.format(d, 'day') : rtf.format(Math.round(d / 30), 'month'); };
    } catch {}
    // One key per shop domain: "www.douglas.nl" and "douglas.nl" match, douglas.nl and douglas.de don't
    // (different countries, different prices).
    const shopKey = s => { const h = String(s || '').toLowerCase().replace(/^www\./, ''); return (FN.builtInShop && FN.builtInShop(h)) || h; };
    // One line per shop (its cheapest per ml), cheapest first; the shop you're on is left out.
    const best = new Map();
    for (const o of opts.elsewhere || []) {
      const r = { shop: o.host, ml: o.ml, price: o.per * (o.ml || 1), per: o.per, currency: o.currency, url: o.url, note: ago(o.t) };
      const k = shopKey(r.shop);
      if (!(r.per > 0) || k === shopKey(opts.host)) continue;
      if (!best.has(k) || r.per < best.get(k).per) best.set(k, r);
    }
    // Other users' cheapest shops (built-in shops only). A shop you visited yourself keeps its product link.
    for (const c of C?.cheapest || []) {
      const shop = FN.builtInShop ? FN.builtInShop(c.shop) : c.shop;
      const k = shopKey(shop);
      if (!shop || !(c.perMl > 0) || k === shopKey(opts.host) || (best.has(k) && best.get(k).per <= c.perMl)) continue;
      best.set(k, { shop, ml: c.ml, price: c.price, per: c.perMl, currency: C.currency, community: true,
        url: best.get(k)?.url || `https://${shop}/`, note: FN.t(S.lang, 'community') + (c.t ? ' · ' + ago(c.t) : '') });
    }
    const list = [...best.values()].sort((x, y) => x.per - y.per);
    const shown = opts.othersAll ? list : list.slice(0, 5);
    const elsewhere = list.length ? `<div class="perml others">${shown.map(r => {
      const cheaper = r.currency === hereCur && r.per < herePer - 1e-9;
      return `<a class="ml${r.community ? ' cm' : ''}" href="${esc(r.url)}" target="_blank" rel="noopener noreferrer" title="${esc(r.shop + (r.note ? ' · ' + r.note : ''))}">${esc(r.shop)}</a><span class="sz">${r.ml ? esc(String(r.ml)) + ' ml' : ''}</span><span class="pr">${r.ml ? esc(money(r.price, r.currency)) : ''}</span><span class="pp ${cheaper ? 'best' : ''}">${esc(money(r.per, r.currency))}/ml</span>`;
    }).join('')}</div>${list.length > shown.length ? `<button class="more" type="button">+${list.length - shown.length}</button>` : ''}${
      shown.some(r => r.community) ? `<div class="cmnote">• ${esc(FN.t(S.lang, 'community'))}</div>` : ''}` : '';

    // Prices: this shop's sizes are shown; other shops sit in a fold-out underneath.
    const cheapest = list[0];
    const cheaperElsewhere = cheapest && (!prices.length || (cheapest.currency === hereCur && cheapest.per < herePer - 1e-9));
    const othersFold = on.elsewhere && list.length ? `<details class="others"${opts.pricesOpen ? ' open' : ''}><summary><span class="ot">${esc(FN.t(S.lang, 'elsewhere'))}</span>${
      cheaperElsewhere ? `<span class="down">${prices.length ? '↓ ' : ''}${esc(money(cheapest.per, cheapest.currency))}/ml</span>` : ''}</summary>${elsewhere}</details>` : '';

    // ---- Price comparison per size (shared prices, opt-in) ----
    // The server sends, per size, one typical price per shop (that shop's median, outliers already left out).
    // Each size on this page is compared with the OTHER shops selling that size in the same currency:
    //   Great deal: the cheapest known price or within 5% of it, and not above the others' median.
    //   Overpriced: 10% or more above the others' median.   Fair price: anything in between.
    // A verdict needs DEAL_MIN_SHOPS other shops; with fewer, the row still shows where the price sits.
    const DEAL_MIN_SHOPS = 2;
    const median = a => (a.length % 2 ? a[(a.length - 1) / 2] : (a[a.length / 2 - 1] + a[a.length / 2]) / 2);
    const shopUrl = shop => (opts.elsewhere || []).find(o => shopKey(o.host) === shopKey(shop))?.url || `https://${shop}/`;
    const country = shop => (FN.shopCountry ? FN.shopCountry(shop) : '');
    const hereCountry = country(opts.host);
    // "douglas.de (DE)": the country code is only added for shops in another country than this one.
    const shopLabel = o => o.shop + (hereCountry && o.country && o.country !== hereCountry ? ` (${o.country})` : '');
    const judge = x => {
      if (!C || !x.currency || C.currency !== x.currency) return null;
      const size = (C.sizes || []).find(s => Math.abs(s.ml - x.ml) < 0.01);
      const all = Object.entries(size?.shops || {})
        .filter(([s, v]) => v > 0 && shopKey(s) !== shopKey(opts.host))
        .map(([shop, per]) => ({ shop, per, country: country(shop) })).sort((a, b) => a.per - b.per);
      // Only shops in the same country as this one count (prices, VAT and delivery differ per country).
      // Without enough of those, show the other countries' prices too, with a country code but no verdict.
      const same = hereCountry ? all.filter(o => o.country === hereCountry) : all;
      const local = same.length >= DEAL_MIN_SHOPS;
      const others = local || !all.length ? same : all;
      if (!others.length) return null;
      const per = x.price / x.ml, mid = median(others.map(o => o.per)), r = per / mid, min = others[0];
      const k = !local ? '' : per <= min.per * 1.05 && per <= mid ? 'great' : r >= 1.1 ? 'over' : 'fair';
      return { x, per, mid, min, others, n: others.length, r, k };
    };
    const judged = on.perMl ? prices.map(x => ({ x, j: judge(x) })) : [];
    const verdict = judged.map(v => v.j).filter(j => j?.k).sort((a, b) => a.r - b.r)[0];

    // Header: one calm label, the best-judged size.
    const dealLabel = verdict ? `<span class="deal ${verdict.k}" title="${esc(FN.t(S.lang, 'dealTip')
      .replace('{ml}', verdict.x.ml).replace('{here}', money(verdict.x.price, verdict.x.currency)).replace('{n}', verdict.n)
      .replace('{p}', money(verdict.mid * verdict.x.ml, verdict.x.currency)).replace('{min}', money(verdict.min.per * verdict.x.ml, verdict.x.currency)))}">${
      esc(FN.t(S.lang, verdict.k))}${prices.length > 1 ? `, ${esc(String(verdict.x.ml))} ml` : ''}</span>` : '';

    // This shop's sizes: one card per size, with where its price sits among the other shops.
    const sizeCard = ({ x, j }) => {
      const per = x.price / x.ml;
      let cmp = '';
      if (j) {
        const all = [per, ...j.others.map(o => o.per)], lo = Math.min(...all), hi = Math.max(...all);
        const pos = v => hi > lo ? ((v - lo) / (hi - lo) * 100).toFixed(1) : '50';
        const full = v => money(v * x.ml, x.currency);   // compare as the full price for this size
        const ticks = j.others.map(o => `<i class="tk" style="inset-inline-start:${pos(o.per)}%" title="${esc(shopLabel(o) + ' · ' + full(o.per))}"></i>`).join('');
        const lowest = per <= j.min.per + 1e-9;
        cmp = `<div class="rng"><span class="lo">${esc(full(lo))}</span><span class="bar">${ticks}<i class="me ${j.k}" style="inset-inline-start:${pos(per)}%"></i></span><span class="hi">${esc(full(hi))}</span></div>
          <div class="why">${j.k ? `<span class="deal ${j.k}">${esc(FN.t(S.lang, j.k))}</span>` : ''}<span${
            j.n > 1 ? ` title="${esc(FN.t(S.lang, 'typicalAt').replace('{p}', full(j.mid)).replace('{n}', j.n))}"` : ''}>${lowest
            ? esc(FN.t(S.lang, 'lowestKnown'))
            : esc(FN.t(S.lang, 'cheapestShort')).replace('{shop}', `<a href="${esc(shopUrl(j.min.shop))}" target="_blank" rel="noopener noreferrer">${esc(shopLabel(j.min))}</a>`).replace('{min}', esc(full(j.min.per)))}${
            j.n > 1 ? ', ' + esc(FN.t(S.lang, 'typicalShort').replace('{p}', full(j.mid))) : ''}</span></div>`;
      }
      // Lowest actual price for this size in the last 30 days, in this shop's country (this shop included),
      // to spot "discounts" that aren't. Only when the server sends per-shop lows for this size.
      let low = '';
      if (C && C.currency === x.currency) {
        const size = (C.sizes || []).find(s => Math.abs(s.ml - x.ml) < 0.01);
        const lows = Object.entries(size?.lows || {}).filter(([, v]) => v > 0).map(([shop, price]) => ({ shop, price, country: country(shop) }));
        const near = hereCountry && lows.some(o => o.country === hereCountry) ? lows.filter(o => o.country === hereCountry) : lows;
        const best = near.sort((a, b) => a.price - b.price)[0];
        const cheapestNow = Math.min(x.price, j ? j.min.per * x.ml : Infinity);
        if (best && best.price < cheapestNow - 0.005) low = `<div class="low">${esc(FN.t(S.lang, 'lowest30')).replace('{p}', esc(money(best.price, x.currency)))
          .replace('{shop}', `<a href="${esc(shopUrl(best.shop))}" target="_blank" rel="noopener noreferrer">${esc(shopLabel(best))}</a>`)}</div>`;
      }
      return `<div class="sz-card"><div class="sz-top"><b>${esc(String(x.ml))} ml</b><span class="pr">${esc(money(x.price, x.currency))}</span><span class="pp">${esc(money(per, x.currency))}/ml</span></div>${cmp}${low}</div>`;
    };
    const perMl = judged.length ? `<div class="sizes">${judged.map(sizeCard).join('')}</div>` : '';
    const ask = opts.askShare && on.perMl && prices.length ? `<div class="ask"><b>${esc(FN.t(S.lang, 'shareAsk'))}</b>
      <p>${esc(FN.t(S.lang, 'shareAskD'))} <a href="https://fragrancenotes.app/privacy" target="_blank" rel="noopener">${esc(FN.t(S.lang, 'privacy'))}</a></p>
      <div class="ask-btns"><button type="button" class="ask-on">${esc(FN.t(S.lang, 'shareOn'))}</button><button type="button" class="ask-no">${esc(FN.t(S.lang, 'shareNo'))}</button></div></div>` : '';
    // Without sharing: a quiet link to what sharing gives (it brings back the card above, with its explanation).
    const teaser = !ask && opts.teaser && on.perMl && prices.length
      ? `<button type="button" class="linkbtn teaser">${esc(FN.t(S.lang, 'shareTeaser'))} →</button>` : '';
    const pricesBlock = perMl || othersFold ? `<h3>${esc(FN.t(S.lang, 'perMl'))}</h3>${ask}${perMl}${teaser}${othersFold}` : '';

    // 4. Header tinted with the perfume's top accord colours.
    const tint = (c, a) => {
      const m = String(c || '').match(/rgba?\(\s*(\d+)[\s,]+(\d+)[\s,]+(\d+)/);
      if (m) return `rgba(${m[1]}, ${m[2]}, ${m[3]}, ${a})`;
      const h = String(c || '').match(/^#([0-9a-f]{6})$/i);
      return h ? `rgba(${parseInt(h[1].slice(0, 2), 16)}, ${parseInt(h[1].slice(2, 4), 16)}, ${parseInt(h[1].slice(4, 6), 16)}, ${a})` : '';
    };
    const dark = isDark;
    const accCols = accs.slice(0, 3).map(a => tint(a.bg, dark ? 0.24 : 0.28)).filter(Boolean);
    const heroBg = S.style !== 'simple' && accCols.length
      ? `background:linear-gradient(120deg, ${accCols.join(', ')}${accCols.length === 1 ? ', transparent' : ''});` : '';

    // 1. Summary strip: rating, longevity, sillage and when to wear.
    const wearBest = (() => {
      const w = d.wear || [];
      if (!w.some(x => x.n)) return null;
      const pick = g => { const max = Math.max(...g.map(x => x.n), 1); return g.filter(x => x.n >= max * 0.85); };
      const seasons = pick(w.slice(0, 4).map((x, i) => ({ ...x, icon: WEAR_ICONS[i] })));
      const time = pick(w.slice(4, 6).map((x, i) => ({ ...x, icon: WEAR_ICONS[4 + i] })));
      return { icons: [...seasons, ...time].map(x => x.icon).join(''), text: [...seasons, ...time].map(x => x.label).join(', ') };
    })();
    const tile = (value, caption, title = '') => `<div class="tile" title="${esc(title || value)}"><b>${value}</b><span>${esc(caption)}</span></div>`;
    const summary = on.summary !== false ? [
      d.rating && tile(`★ ${esc(d.rating)}`, `${T('rating')}, ${fmt(+d.ratingCount || 0)}`),
      d.longevity && tile(esc(d.longevity.top), T('longevity')),
      d.sillage && tile(esc(d.sillage.top), T('sillage')),
      wearBest && (simple ? tile(esc(wearBest.text), T('wear')) : tile(`<span class="ic">${wearBest.icons}</span>`, T('wear'), wearBest.text))
    ].filter(Boolean).join('') : '';

    // 3. Accords: bars (default) or one colour strip with labelled chips underneath (no percentages: too busy here).
    const accHtml = !(on.accords && accs.length) ? '' : S.accStyle !== 'bars'
      ? `<h3>${esc(T('accords'))}</h3><div class="astrip">${accs.map(a =>
          `<i title="${esc(a.name)} · ${Math.round(a.width)}%" style="flex-grow:${Math.max(4, a.width)};background:${accBg(a.bg)}"></i>`).join('')}</div>
        <div class="achips">${accs.map((a, i) => `<span class="achip"><i style="background:${accBg(a.bg)}"></i>${esc(a.name)}</span>`).join('')}</div>`
      : `<h3>${esc(T('accords'))}</h3><div class="accs">${accs.map(a =>
          `<div class="accbar" title="${esc(a.name)} · ${Math.round(a.width)}%" style="width:${Math.max(30, Math.round(a.width / maxAcc * 100))}%;background:${accBg(a.bg)};color:${accFg(a.fg)}">${esc(a.name)}</div>`).join('')}</div>`;

    // 5. Notes as a pyramid: tier name in a narrow column on the left, notes on the right. A line under it says where
    // they come from: the database (confirmed by 2+ shops) or this shop's own page (d.notesFrom).
    const multi = (d.notes || []).length > 1;
    // "Own it? Rate it": opens the perfume's rating page on fragrancenotes.app (only when the database knows it).
    // Sits in the header under the name, so it's seen without scrolling.
    const rateBtn = opts.rate && /^https:\/\/fragrancenotes\.app\//.test(opts.rate)
      ? `<a class="rate" href="${esc(opts.rate)}" target="_blank" rel="noopener">★ ${esc(FN.t(S.lang, 'rateIt'))}</a>` : '';
    const ownLine = d.notesFrom === 'db' ? `<div class="own">✓ ${esc(FN.t(S.lang, 'ownNotes'))} (ODbL)</div>`
      : d.notesFrom === 'shop' ? `<div class="own">${esc(FN.t(S.lang, 'shopNotes'))}</div>` : '';
    // Which layer each tier is: given by the pyramid (t.tier); else by position when it has all three.
    const LAYERS = ['top', 'heart', 'base'];
    const layerOf = (t, i) => t.tier || (d.notes.length === 3 ? LAYERS[i] : '');
    const hints = globalThis.FN_TIER_HINTS?.[S.lang] || globalThis.FN_TIER_HINTS?.en || [];
    const tierHead = (t, i) => {
      const L = layerOf(t, i), hint = L ? hints[LAYERS.indexOf(L)] : '';
      return `<div class="tl"><b>${esc(t.label)}</b>${hint ? `<small>${esc(hint)}</small>` : ''}</div>`;
    };
    const notesHtml = !on.notes ? '' : `<h3>${esc(FN.t(S.lang, 'notes'))}</h3>${d.notes?.length
      ? `<div class="pyr${multi ? '' : ' flat'}${simple ? '' : ' tiles'}">${d.notes.map((t, i) => {
          const L = layerOf(t, i), lv = L ? LAYERS.indexOf(L) : Math.min(i, 2);
          return `<div class="tier lv${lv}">${multi && t.label ? tierHead(t, i) : ''}<div class="chips">${t.names.map(noteChip).join('')}</div></div>`;
        }).join('')}</div>${ownLine}`
      : `<div class="muted">${esc(FN.t(S.lang, 'noNotes'))}</div>`}`;

    return `
      <div class="hero" style="${heroBg}">
        <div class="top-info">
          ${photo}
          <div class="ti">
            <h2>${d.url ? `<a href="${esc(d.url)}" target="_blank" rel="noopener">${esc(d.title || opts.query || '')}</a>` : esc(d.title || opts.query || '')}</h2>
            ${on.meta || dealLabel ? `<div class="meta">${(line => line ? `<span>${line}</span>` : '')([
              on.meta && d.year && esc(d.year),
              on.meta && d.audience && esc(d.audience),
              on.meta && !summary && d.rating && `★ ${esc(d.rating)} (${fmt(+d.ratingCount || 0)})`
            ].filter(Boolean).join(', '))}${dealLabel}</div>` : ''}
            ${rateBtn}
          </div>
          ${opts.fav ? `<button class="fav${opts.fav.on ? ' on' : ''}" type="button" aria-pressed="${opts.fav.on}" title="${esc(FN.t(S.lang, opts.fav.on ? 'faved' : 'fav'))}" aria-label="${esc(FN.t(S.lang, 'fav'))}">${heartIcon}</button>` : ''}
        </div>
        ${summary ? `<div class="tiles">${summary}</div>` : ''}
      </div>

      ${accHtml}

      ${notesHtml}

      ${on.wear ? wearBlock(d.wear) : ''}

      ${votes ? `<div class="votes">${votes}</div>` : ''}

      ${pricesBlock}

      ${on.similar && d.similar?.length ? `<h3>${esc(T('similar'))}</h3><div class="sims row3">${d.similar.slice(0, 3).map(simCard).join('')}</div>` : ''}

      <div class="foot">
        <span class="muted">${esc(FN.t(S.lang, 'data'))}, ${esc(FN.t(S.lang, 'notAffiliated'))}${opts.cached ? ', ' + esc(FN.t(S.lang, 'cached')) : ''}</span>
        ${opts.noRefresh ? '' : `<button class="linkbtn refresh">${esc(FN.t(S.lang, 'refresh'))}</button>`}
      </div>`;
  }

  // Panel markup (header, search form, body). Used in-page and in the preview.
  const panelHtml = `
    <div class="rz"></div>
    <div class="head">${flower(16)}<span class="t">Fragrance notes</span><button class="hfav" type="button" title="Favourites">${heartIcon.replace('width="20" height="20"', 'width="15" height="15"')}</button><button class="srch" type="button" title="Search">${searchIcon}</button><button class="gear" title="Settings">${gearIcon}</button><button class="x" type="button" title="Close" aria-label="Close">${closeIcon}</button></div>
    <form><input name="q" placeholder="Brand + perfume"><button>Search</button></form>
    <div class="body"></div>`;

  // Translate the panel's fixed text (title, search box) for the chosen language.
  function localizeChrome(root, lang) {
    const set = (sel, fn) => { const el = root.querySelector(sel); if (el) fn(el); };
    set('.panel', el => { el.lang = lang; el.dir = ['ar', 'he'].includes(lang) ? 'rtl' : 'ltr'; });
    set('.head .t', el => { el.textContent = FN.t(lang, 'title'); });
    set('form input', el => { el.placeholder = FN.t(lang, 'placeholder'); });
    set('form button', el => { el.textContent = FN.t(lang, 'search'); });
    set('.srch', el => { el.title = FN.t(lang, 'search'); });
    set('.hfav', el => { el.title = FN.t(lang, 'favs'); el.setAttribute('aria-label', el.title); });
    set('.x', el => { el.title = FN.t(lang, 'close'); el.setAttribute('aria-label', el.title); });
  }

  globalThis.FN_UI = { localizeChrome, CSS, flower, gearIcon, themeCss, renderBody, panelHtml, esc };
})();
