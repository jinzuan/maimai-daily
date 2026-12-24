"""公开只读观察层 UI：动态仪表盘 + 连续模拟心电（无外部依赖）。"""
from __future__ import annotations

OBSERVER_HTML = r"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex, nofollow, noarchive">
<title>麦麦 · 生活观测窗</title>
<style>
:root{color-scheme:light;--bg:#f4f4dd;--paper:#fffef4;--ink:#1e3f2e;--muted:#5f7b66;
--faint:#829580;--line:rgba(45,82,55,.13);--line-strong:rgba(45,82,55,.22);--cyan:#3a9278;
--blue:#549196;--pink:#df5964;--amber:#a97a2f;--green:#3b996d;--red:#ce5d57;
--lemon:#ffe36b;--lemon-soft:#fff3b3;--leaf:#77ac78;--leaf-deep:#2e5d43;--leaf-soft:#eaf4da;
--serif:"Iowan Old Style","Palatino Linotype","Noto Serif SC","Songti SC",serif;
--shadow:0 18px 55px rgba(64,101,66,.09);--shadow-soft:0 10px 30px rgba(64,101,66,.055)}
*{box-sizing:border-box}html{background:var(--bg)}
body{margin:0;min-height:100vh;color:var(--ink);font-family:ui-sans-serif,system-ui,"Segoe UI",
"Microsoft YaHei","PingFang SC",sans-serif;background:
radial-gradient(720px 520px at 94% 0%,rgba(255,227,103,.42),transparent 70%),
radial-gradient(760px 620px at -8% 26%,rgba(142,194,147,.24),transparent 70%),
linear-gradient(180deg,#fffdf2 0%,#fbfbe9 55%,#f0f6e0 100%)}
body:before,body:after{content:"";position:fixed;z-index:0;border-radius:50%;pointer-events:none}
body:before{width:46vmin;height:46vmin;right:-13vmin;top:4vh;border:1px solid rgba(255,255,255,.8);
background:radial-gradient(circle at 30% 28%,rgba(255,255,255,.62),rgba(239,248,199,.16) 55%,transparent 71%);
opacity:.65}
body:after{width:28vmin;height:28vmin;left:-8vmin;bottom:4vh;border:1px solid rgba(255,255,255,.7);
background:radial-gradient(circle at 30% 28%,rgba(255,255,255,.6),rgba(230,246,184,.14) 56%,transparent 72%);
opacity:.55}
a{color:inherit}.topbar{position:sticky;top:0;z-index:20;display:flex;justify-content:space-between;
align-items:center;gap:12px;flex-wrap:wrap;padding:14px clamp(16px,2.1vw,28px);
background:rgba(255,253,242,.88);backdrop-filter:blur(16px);border-bottom:1px solid var(--line)}
.brand{display:flex;align-items:center;gap:11px;min-width:0}.orb{position:relative;width:35px;height:35px;
flex:none;border-radius:50%;border:2px solid #e3c84c;box-shadow:0 5px 14px rgba(205,171,40,.24);
background:repeating-conic-gradient(from 7deg,var(--lemon) 0 8deg,var(--lemon-soft) 8deg 28deg);
animation:breathe 6s ease-in-out infinite}
.orb:after{content:"";position:absolute;inset:8px;border-radius:50%;background:var(--paper);
box-shadow:0 0 0 2px var(--lemon)}
.brand b{font-size:15px;letter-spacing:.05em}.brand b span{color:var(--muted);font-weight:500;
margin-left:8px;letter-spacing:0}.brand small{display:block;color:var(--faint);font-size:10px;
letter-spacing:.15em;margin-top:2px}.topright{display:flex;align-items:center;gap:13px;
font-size:12px;color:var(--muted);white-space:nowrap}
.topleft{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.backlink{color:var(--muted);text-decoration:none;border:1px solid var(--line);border-radius:999px;
padding:4px 9px;font-size:11px;background:rgba(255,255,242,.55)}.backlink:hover{color:var(--leaf-deep)}
.live{display:inline-flex;align-items:center;gap:6px;color:var(--green);font-weight:700;
letter-spacing:.12em;font-size:11px}.live i,.pulse-dot{width:8px;height:8px;border-radius:50%;
background:var(--green);display:inline-block;box-shadow:0 0 0 0 rgba(62,157,108,.5);
animation:ping 1.8s infinite}
main{position:relative;z-index:1;max-width:1440px;margin:0 auto;padding:24px 24px 10px;display:grid;
grid-template-columns:repeat(12,minmax(0,1fr));gap:16px}
.cards{display:grid;grid-template-columns:repeat(12,minmax(0,1fr));gap:16px;
grid-column:span 12;grid-auto-flow:dense}
.span3{grid-column:span 3}.span4{grid-column:span 4}.span6{grid-column:span 6}
.span8{grid-column:span 8}.span12{grid-column:span 12}
.card{position:relative;min-width:0;overflow:hidden;padding:19px 22px 18px;border-radius:22px;
border:1px solid var(--line);background:linear-gradient(155deg,rgba(255,255,248,.84),
rgba(255,255,242,.72));box-shadow:var(--shadow-soft)}
.card:before{content:"";position:absolute;left:22px;top:0;width:26px;height:3px;border-radius:0 0 4px 4px;
background:linear-gradient(90deg,var(--lemon),var(--leaf))}
.eyebrow{display:flex;align-items:center;gap:6px;font-size:10px;letter-spacing:.15em;color:var(--leaf);
font-weight:750;line-height:1.2}
.eyebrow:before{content:"";display:inline-block;width:6px;height:6px;border-radius:50%;flex:none;
background:var(--lemon);box-shadow:0 0 0 3px rgba(255,227,107,.28)}
.card h2{font-size:18px;line-height:1.28;margin:5px 0 0;font-weight:650;letter-spacing:-.01em}
.chead{display:flex;justify-content:space-between;align-items:flex-start;gap:10px;margin-bottom:13px}
.muted{color:var(--muted);font-size:12px}.fineprint{color:var(--faint);font-size:11px;line-height:1.65}
.empty{color:var(--faint);font-size:13px;margin:4px 0}
.hero{position:relative;overflow:hidden;grid-column:span 12;display:grid;
grid-template-columns:minmax(0,1fr) auto;gap:26px;padding:34px 36px 31px;border-radius:30px;
border:1px solid rgba(76,121,69,.19);background:
radial-gradient(600px 360px at 94% -30%,rgba(255,250,188,.8),transparent 70%),
linear-gradient(120deg,rgba(255,240,158,.94) 0%,rgba(252,251,225,.9) 50%,rgba(232,245,215,.9) 100%);
box-shadow:var(--shadow)}
.hero:after{content:"";position:absolute;right:-160px;top:-230px;width:560px;height:560px;border-radius:50%;
background:repeating-conic-gradient(from 0deg,rgba(255,227,107,.43) 0deg 6deg,transparent 6deg 25deg);
opacity:.4;pointer-events:none}
.hero-copy{position:relative;z-index:1;min-width:0}.hero .eyebrow{color:var(--leaf-deep)}
.hero h1{font-family:var(--serif);font-size:clamp(42px,4.7vw,66px);line-height:1.06;
margin:10px 0 9px;letter-spacing:-.045em;font-weight:700;color:#17412e}
.hero-path{color:var(--muted);font-size:13.5px;line-height:1.65}
.hero .activity{display:flex;align-items:center;gap:9px;font-size:16px;margin:15px 0 14px;font-weight:600}
.act-label{font-size:10px;color:var(--leaf-deep);border:1px solid rgba(59,123,90,.25);
border-radius:999px;padding:3px 9px;background:rgba(255,255,245,.55);font-weight:600}
.chips{display:flex;flex-wrap:wrap;gap:6px}.chip,.tag{display:inline-flex;align-items:center;gap:5px;
border:1px solid var(--line);background:rgba(255,255,244,.66);color:#4c6952;border-radius:999px;
padding:4px 9px;font-size:11px;line-height:1.2}
.tag.warn{border-color:rgba(169,122,47,.3);color:var(--amber);background:rgba(255,231,170,.35)}
.tag.now{border-color:rgba(59,123,90,.4);color:var(--leaf-deep);background:rgba(228,243,202,.85)}
.hstats{position:relative;z-index:1;display:flex;gap:26px;align-items:flex-end;padding-left:10px}
.hstat{min-width:80px}.hstat+.hstat{padding-left:20px;border-left:1px solid rgba(59,99,61,.15)}
.hstat span{display:block;color:var(--muted);font-size:11px;letter-spacing:.06em;margin-bottom:3px}
.hstat b{font-size:40px;line-height:1;font-weight:600;letter-spacing:-.03em;font-variant-numeric:tabular-nums}
.hstat b i{font-style:normal;font-size:13px;color:var(--muted);margin-left:3px}
.hmini{height:4px;background:rgba(107,141,96,.16);border-radius:99px;margin-top:9px;overflow:hidden}
.hmini i{display:block;height:100%;background:linear-gradient(90deg,var(--lemon),var(--leaf));border-radius:99px}
.ecg-wrap{position:relative;border-radius:16px;overflow:hidden;border:1px solid var(--line-strong);
background:#fffef2;box-shadow:inset 0 0 0 4px rgba(255,255,255,.45)}
.ecg-wrap canvas{display:block;width:100%;height:210px}
.ecg-card .chead{align-items:center}.ecg-rate b{font-size:33px;letter-spacing:-.03em;font-variant-numeric:tabular-nums}
.ecg-rate span{font-size:11px;color:var(--muted);margin-left:4px}.ecg-meta{display:grid;
grid-template-columns:repeat(4,minmax(0,1fr));gap:8px;margin:13px 0 8px}
.ecg-meta div{background:rgba(255,255,247,.65);border:1px solid var(--line);border-radius:12px;
padding:8px 10px;font-size:11px;color:var(--muted)}.ecg-meta b{display:block;color:var(--ink);
font-size:14px;font-weight:600;margin-top:2px}.heartbig{display:flex;align-items:center;gap:15px;
padding:12px 0 14px}.heart-emoji{display:inline-block;font-size:54px;line-height:1;color:var(--pink);
text-shadow:0 0 24px rgba(223,89,100,.32);animation:beat var(--beat,.86s) ease-in-out infinite}
.hn{font-size:58px;line-height:.9;font-weight:600;letter-spacing:-.05em;color:var(--pink);
font-variant-numeric:tabular-nums}.unit{font-size:12px;color:var(--muted);margin-left:4px}
.heartbig .muted{margin-top:3px}
.minigrid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;margin-top:6px}
.mini{background:rgba(255,255,248,.58);border:1px solid var(--line);border-radius:12px;padding:8px}
.mini small{display:block;color:var(--faint);font-size:10px}.mini b{font-size:17px;font-weight:600}
.mini i{font-style:normal;font-size:10px;color:var(--faint);margin-left:2px}
.metric-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:11px 18px}
.meter .mt{display:flex;justify-content:space-between;align-items:baseline;font-size:12px;color:var(--muted);
margin-bottom:5px}.meter .mt b{font-size:14px;color:var(--ink);font-weight:600}
.meter .mt small{font-size:10px;color:var(--faint);font-weight:400;margin-left:2px}
.track{height:6px;border-radius:99px;background:rgba(108,136,90,.14);overflow:hidden}
.track.short{height:4px}.fill{display:block;height:100%;border-radius:99px;transition:width .5s ease;
background:linear-gradient(90deg,#8bbd73,var(--cyan))}
.fill.warn{background:linear-gradient(90deg,#c49a4c,var(--amber))}
.fill.danger,.fill.high{background:linear-gradient(90deg,#d67a6d,var(--red))}
.fill.low{background:linear-gradient(90deg,#c6a064,var(--amber))}
.fill.cyan{background:linear-gradient(90deg,#79b895,var(--blue))}
.tagrow{display:flex;flex-wrap:wrap;gap:6px;margin-top:10px}
.hgrid{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:9px 14px}
.horm{padding:4px 0}.hrow{display:flex;justify-content:space-between;gap:8px;font-size:12px}
.horm .hrow b{font-weight:600;color:var(--ink)}.eff{color:var(--faint);font-size:10px;
line-height:1.45;margin-top:4px;min-height:29px}
.vitalgrid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}
.vital{border:1px solid var(--line);background:rgba(255,255,248,.55);border-radius:12px;padding:9px 11px}
.vital>span{display:block;color:var(--faint);font-size:10px}.vital b{font-size:20px;font-weight:600}
.vital i{font-style:normal;font-size:10px;color:var(--faint);margin-left:4px}
.brains{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:9px 14px;margin-top:10px}
.brain>div:first-child{display:flex;justify-content:space-between;font-size:11px;color:var(--muted);
margin-bottom:4px}.brain b{font-weight:500;color:var(--leaf-deep)}
ul{list-style:none;margin:0;padding:0}.dots li{position:relative;padding:6px 0 6px 15px;
border-bottom:1px solid var(--line);font-size:13px}.dots li:before{content:"";position:absolute;
left:1px;top:14px;width:5px;height:5px;border-radius:50%;background:var(--leaf)}
.datatable li{display:flex;justify-content:space-between;gap:10px;padding:5px 0;
border-bottom:1px solid var(--line);font-size:12px}.datatable b{font-weight:500;color:#335c46}
.warnlist{margin-top:8px}.warnlist div{font-size:11px;color:var(--amber);line-height:1.5}
.minilabel{font-size:11px;color:var(--faint);margin:8px 0 3px}.schedule{font-size:12px;color:var(--muted);
line-height:1.8}.scene-grid{display:flex;flex-wrap:wrap;gap:6px;margin-top:4px}
.metrics-list li{display:flex;justify-content:space-between;gap:8px;padding:5px 0;font-size:12px;
border-bottom:1px solid var(--line)}.metrics-list .flag{color:var(--amber);font-size:10px}
.notes-list{max-height:250px;overflow:auto}.note{font-size:12px;line-height:1.7;color:#4d6a54;
padding:6px 0;border-bottom:1px solid var(--line)}
.explorer .chead{align-items:center;flex-wrap:wrap}
.explorer-actions{display:flex;gap:6px;flex-wrap:wrap}
.explorer-actions button{font:inherit;cursor:pointer;background:var(--paper);color:var(--ink);
border:1px solid var(--line-strong);border-radius:999px;padding:5px 11px;font-size:11px}
.explorer-actions button:hover{border-color:var(--leaf);color:var(--leaf-deep)}
.crumbs{display:flex;flex-wrap:wrap;gap:3px;align-items:center}
.crumbs button{font:inherit;cursor:pointer;border:0;background:none;color:var(--cyan);
font-size:12px;padding:2px 4px;border-radius:6px}.crumbs button:hover{background:rgba(119,172,120,.14)}
.crumbs .sep{color:var(--faint);font-size:12px}
.explorer-grid{display:grid;grid-template-columns:minmax(220px,280px) minmax(0,1fr);gap:18px;
margin-top:10px;border-top:1px solid var(--line);padding-top:14px}
.scene-nav{display:flex;flex-direction:column;gap:7px;min-width:0}
.navtitle{font-size:11px;color:var(--muted);font-weight:600;margin-bottom:5px}
.navtitle span{color:var(--faint);font-weight:400}.navtitle em{font-style:normal;color:var(--faint);
font-weight:400;font-size:10px;margin-left:6px}
.scene-node{display:flex;justify-content:space-between;align-items:center;gap:8px;text-align:left;
width:100%;font:inherit;cursor:pointer;background:rgba(255,255,246,.62);border:1px solid var(--line);
border-radius:14px;padding:9px 11px;color:var(--ink)}
.scene-node:hover,.scene-node:focus{border-color:rgba(59,123,90,.32);background:rgba(245,250,218,.95)}
.scene-node.now{border-color:rgba(59,123,90,.4);background:rgba(236,247,205,.95)}
.scene-node b{display:block;font-size:12px;font-weight:600}.scene-node em{display:block;font-style:normal;
color:var(--faint);font-size:10px;margin-top:2px}.scene-node i{font-style:normal;font-size:10px;
color:var(--faint);white-space:nowrap}
.scene-main{min-width:0}.scene-main h3{font-family:var(--serif);margin:0;font-size:27px;
letter-spacing:-.025em}
.scenehint{color:#4e6e55;font-size:13px;line-height:1.65;margin:7px 0 0}
.subblock{margin-top:15px}.table-wrap{overflow-x:auto}
.objtable{width:100%;border-collapse:collapse;min-width:420px}
.objtable th{font-size:10px;color:var(--faint);font-weight:500;text-align:left;letter-spacing:.08em;
padding:0 6px 5px;border-bottom:1px solid var(--line)}
.objtable td{padding:7px 6px;border-bottom:1px solid var(--line);font-size:12px;
color:var(--muted);vertical-align:top}.objtable tbody tr{cursor:pointer}
.objtable tbody tr:hover{background:rgba(255,243,179,.35)}.objtable tr.selected{background:rgba(255,236,145,.5)}
.objname{color:var(--ink);font-weight:600}.objid{display:block;color:var(--faint);font-size:9px}
.obj-detail{margin-top:12px;border:1px solid rgba(59,123,90,.25);border-radius:16px;
padding:13px 15px;background:rgba(246,250,216,.7)}.obj-detail h3{font-size:18px;margin:3px 0 6px}
.obj-detail p{font-size:12px;line-height:1.65;color:#4e6d57;margin:5px 0}
.obj-detail pre{white-space:pre-wrap;background:rgba(92,118,76,.08);padding:8px;border-radius:8px;
font-size:11px;color:#506c53;max-height:200px;overflow:auto}
.kvline{display:flex;gap:8px;align-items:baseline;font-size:11px;color:var(--faint);margin-top:5px}
.kvline b{color:var(--ink);font-weight:500}.contents li{font-size:11px;color:var(--muted);padding:2px 0}
.obj-hint{font-size:11px;color:var(--faint);margin-top:10px}
.footer{position:relative;z-index:1;max-width:1440px;margin:0 auto;padding:14px 24px 26px;
color:var(--faint);font-size:11px}.footer a{color:var(--faint)}
#hero.loading{color:var(--muted);font-size:14px}.offline{color:var(--amber)!important}
button{font:inherit}@keyframes beat{0%,100%{transform:scale(1)}15%{transform:scale(1.13)}
30%{transform:scale(.99)}}@keyframes ping{0%{box-shadow:0 0 0 0 rgba(62,157,108,.45)}
70%{box-shadow:0 0 0 6px rgba(62,157,108,0)}100%{box-shadow:0 0 0 0 rgba(62,157,108,0)}}
@keyframes breathe{50%{transform:scale(1.045)}}@keyframes appear{from{opacity:.7}to{opacity:1}}
.nowline{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:16px;padding:17px 20px}
.nowline .k{color:var(--leaf);font-size:10px;letter-spacing:.16em;font-weight:700}
.nowline .v{font-size:20px;line-height:1.3;font-weight:600;margin-top:3px}
.nowline .v.big{font-family:var(--serif);font-size:26px}.nowline .vsub{color:var(--muted);font-size:11px;
line-height:1.5;margin-top:3px}
.feelings-card{display:grid;grid-template-columns:minmax(0,1.1fr) minmax(280px,.9fr);gap:22px;
align-items:center;padding:20px 22px}
.feeling-summary{font-family:var(--serif);font-size:23px;line-height:1.5;margin:5px 0 0;
letter-spacing:-.015em;color:var(--ink)}
.sensory-col{display:flex;flex-wrap:wrap;gap:7px;justify-content:flex-end}
.sensory-chip{display:inline-flex;align-items:baseline;gap:5px;border:1px solid var(--line);
border-radius:14px;background:rgba(255,255,247,.62);padding:6px 10px;font-size:11px;
line-height:1.5;color:#536e57}
.sensory-chip b{font-size:10px;letter-spacing:.08em;color:var(--leaf-deep)}
.sensory-chip em{font-style:normal;color:var(--faint);font-size:10px}
.map-card{padding:20px 22px}
.map-wrap{width:100%;margin:8px auto 0;border:1px solid var(--line);border-radius:16px;
background:linear-gradient(180deg,rgba(255,255,247,.85),rgba(248,246,229,.82));overflow:hidden}
.map-wrap svg{display:block;width:100%;height:auto;max-height:470px}
.map-lines line{stroke:rgba(112,133,102,.28);stroke-width:.32}
.map-pin circle{fill:#dce9cb;stroke:#88a878;stroke-width:.22}
.map-pin.on circle{fill:#f4cd44;stroke:#5d7d4e;stroke-width:.38}
.map-pin text{font-size:2.2px;fill:#6c826f;text-anchor:middle;font-family:var(--serif)}
.map-pin.on text{font-weight:700;fill:#2e4d35}
.map-caption{display:flex;flex-wrap:wrap;justify-content:space-between;gap:6px 16px;
align-items:baseline;margin-top:7px;font-size:12px;color:#5d7560}
.map-caption small{color:var(--faint)}
.map-scale{font-size:10px;letter-spacing:.06em;color:var(--faint)}
@media(max-width:1080px){.span8{grid-column:span 12}.span4{grid-column:span 6}
.span6{grid-column:span 12}.hero{grid-template-columns:1fr}.hstats{margin-top:10px}}
@media(max-width:720px){main{padding:12px;gap:12px}.cards{gap:12px}.topbar{padding:11px 14px;gap:8px;flex-wrap:nowrap}
.topleft{gap:7px;flex-wrap:nowrap}.brand small{display:none}.brand b{font-size:14px}
.topright #updated{display:none}
.span3,.span4,.span6,.span8,.span12,.cards{grid-column:span 12}
.metric-grid,.brains{grid-template-columns:1fr}.explorer-grid{grid-template-columns:1fr}
.objtable{min-width:360px}.hstats{gap:16px}.hstat{min-width:0}.hstat+.hstat{padding-left:16px}
.hstat b{font-size:32px}.hero{padding:23px 22px 21px}.card{padding:18px 18px 17px}
.ecg-wrap canvas{height:180px}.hero .eyebrow{letter-spacing:.12em}
.nowline{grid-template-columns:repeat(2,minmax(0,1fr));gap:13px}
}
@media(max-width:720px){.feelings-card{grid-template-columns:1fr;gap:10px}
.sensory-col{justify-content:flex-start}.feeling-summary{font-size:22px}}
@media(prefers-reduced-motion:reduce){*{animation:none!important}}
</style></head><body>
<header class="topbar"><div class="topleft"><a class="backlink" href="/">← 碳酸月球</a>
<div class="brand"><span class="orb"></span><div><b>麦麦<span>生活观测窗</span></b>
<small>MAIMAI · LIVE OBSERVATORY</small></div></div></div>
<div class="topright"><span class="live"><i></i>LIVE</span>
<span id="updated">连接中…</span></div></header>
<main id="app">
<section id="runtimebar" class="card span12"></section>
<section id="hero" class="hero loading">正在读取她的此刻…</section>
<section id="nowline" class="card nowline span12"></section>
<section id="feelings" class="card span12 feelings-card"></section>
<section id="map" class="card span12 map-card"></section>
<section class="card span8 ecg-card"><div class="chead"><div><div class="eyebrow">HEART SIGNAL · 模拟</div>
<h2>此刻的心电图</h2></div><div class="ecg-rate"><b id="ecgBpm">--</b><span>bpm</span></div></div>
<div class="ecg-wrap"><canvas id="ecgCanvas" aria-label="模拟心电波形"></canvas></div>
<div class="ecg-meta" id="ecgMeta"></div>
<div class="fineprint">随心率 / PR / QRS / QT / 振幅连续绘制的模拟波形 · 不是电生理采集或诊断</div>
</section><section class="card span4 heart-card" id="heartCard"></section>
<div id="cards" class="cards"></div>
<section id="explorer" class="card span12 explorer"></section>
<section id="metricsHistory" class="card span12"></section>
<section id="tables" class="card span12"></section></main>
<footer class="footer">只读观察层 · 不收录、不写入 · 数值每 4 秒自动更新（不刷新整页） ·
<a href="https://beian.miit.gov.cn/" target="_blank" rel="noopener noreferrer">冀ICP备2026036035号</a>
<br>本插件（麦麦琐事）为免费开源的插件，至少此版本为免费开源提供的版本，
由作者表（AUTHORS.md）所列作者开发维护。本插件作者的确在使用。免费插件，请勿转卖。
开源地址：https://github.com/jinzuan/maimai-daily</footer>
<script>
(function(){
  var hero=document.getElementById('hero'),heartCard=document.getElementById('heartCard');
  var nowline=document.getElementById('nowline');
  var feelingsCard=document.getElementById('feelings');
  var mapCard=document.getElementById('map');
  var cards=document.getElementById('cards'),updatedEl=document.getElementById('updated');
  var explorer=document.getElementById('explorer');
  var historyCard=document.getElementById('metricsHistory');
  var tablesCard=document.getElementById('tables');
  var exState={scene:'',object:''},lastData=null;
  var histState={hours:24,group:'core',level:'standard',data:null,busy:false};
  var busy=false;
  function esc(v){return String(v==null?'':v).replace(/[&<>"]/g,function(c){
    return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];});}
  function fmt(v,d){if(v==null||v==='')return '—';var x=Number(v);if(!isFinite(x))return '—';
    return x.toFixed(d==null?0:d);}
  function pct(v){var x=Number(v);return isFinite(x)?Math.round(x*100):0;}
  function clamp(v,a,b){return Math.max(a,Math.min(b,Number(v)||0));}
  function lowGood(v,warn,danger){return v<danger?'danger':v<warn?'warn':'good';}
  function highBad(v,warn,danger){return v>danger?'danger':v>warn?'warn':'good';}
  function meter(label,value,tone,suffix){
    var v=clamp(value,0,100);
    return '<div class="meter"><div class="mt"><span>'+esc(label)+'</span><b>'+Math.round(v)+
      '<small>'+esc(suffix||'%')+'</small></b></div><div class="track"><i class="fill '+
      (tone||'good')+'" style="width:'+v+'%"></i></div></div>';
  }
  function panel(kicker,title,body,span){
    return '<section class="card '+(span||'span4')+'"><div class="chead"><div>'+
      '<div class="eyebrow">'+esc(kicker)+'</div><h2>'+esc(title)+'</h2></div></div>'+body+'</section>';
  }
  function vital(label,value,unit){
    return '<div class="vital"><span>'+esc(label)+'</span><div><b>'+esc(value)+'</b><i>'+
      esc(unit)+'</i></div></div>';
  }
  function mini(label,value,unit){
    return '<div class="mini"><small>'+esc(label)+'</small><b>'+esc(value)+'</b><i>'+
      esc(unit)+'</i></div>';
  }
  function sleepStageLabel(s){
    return {awake:'醒着',dozing:'打盹',light_sleep:'浅睡',deep_sleep:'深睡',rem_sleep:'REM'}[s.sleep_stage]||'';
  }
  function activityDisplay(s,fallback){
    if(s.activity)return s.activity;
    var st=sleepStageLabel(s);
    if(s.phase==='sleeping'||(s.sleep_stage&&s.sleep_stage!=='awake')){
      return st&&st!=='醒着'?'正在'+st:'正在睡觉';
    }
    return fallback;
  }
  function airWord(v){
    if(v==null)return '';
    if(v>=0.75)return '清新';
    if(v>=0.5)return '还行';
    if(v>=0.3)return '有点闷';
    return '浑浊';
  }
  function renderHero(d){
    var s=d.status||{},w=d.world||{};
    var loc=w.name||'还未进入场景';
    var path=(w.path||[]).join(' › ')||'生活圈正在展开';
    var chips=[];
    if(s.date)chips.push(s.date);
    if(w.ambient_temp_c!=null)chips.push(fmt(w.ambient_temp_c,1)+'°C');
    if(w.environment&&w.environment.freshness!=null)chips.push('空气 '+airWord(w.environment.freshness));
    if(s.phase)chips.push(s.phase);
    if(s.schedule_count)chips.push('今日安排 '+s.schedule_count);
    if(w.pose)chips.push(w.pose);
    var st=[['精力',pct(s.energy)],['心情',pct(s.mood)],['健康',pct(s.health)]];
    var out='<div class="hero-copy"><div class="eyebrow">NOW · 此刻的麦麦</div><h1>'+esc(loc)+
      '</h1><div class="hero-path">'+esc(path)+'</div><div class="activity"><span class="pulse-dot">'+
      '</span><span class="act-label">此刻在做</span>'+
      esc(activityDisplay(s,'空闲'))+'</div><div class="chips">'+chips.map(function(x){
        return '<span class="chip">'+esc(x)+'</span>';}).join('')+'</div></div><div class="hstats">'+
      st.map(function(x){return '<div class="hstat"><span>'+x[0]+'</span><b>'+x[1]+'<i>%</i></b>'+
        '<div class="hmini"><i style="width:'+x[1]+'%"></i></div></div>';}).join('')+'</div>';
    return out;
  }
  function renderNow(d){
    var s=d.status||{},w=d.world||{};
    var path=(w.path||[]).join(' › ')||'还没进入世界';
    var ph={busy:'在忙',awake:'醒着',sleeping:'睡觉中'}[s.phase]||s.phase||'—';
    var st=sleepStageLabel(s);
    var ex={indoor:'室内',outdoor:'室外',semi_open:'半开放'}[w.exposure]||w.exposure||'—';
    var env=w.environment||{},envBits=[];
    var ss=s.sleep_settlement||{},as=s.activity_settlement||{},settleBits=[];
    if(ss.credited_seconds>0)settleBits.push('睡眠已结算 '+(ss.credited_seconds/3600).toFixed(1)+'/9h');
    if(as&&as.settled_ratio!=null)settleBits.push('活动进度 '+Math.round(as.settled_ratio*100)+'%');
    if(env.available){
      var ind=env.indoor||{};
      if(ind.humidity!=null)envBits.push('湿度 '+fmt(ind.humidity,0)+'%');
      if(ind.co2_ppm!=null)envBits.push('CO₂ '+Math.round(ind.co2_ppm)+'ppm');
      if(ind.pm25_ug_m3!=null)envBits.push('PM2.5 '+Math.round(ind.pm25_ug_m3));
      if(ind.ach_effective!=null)envBits.push('换气 '+fmt(ind.ach_effective,1)+'/h');
      if(ind.air_speed_mps!=null)envBits.push('风感 '+fmt(ind.air_speed_mps,2)+'m/s');
      if(ind.window_open!=null)envBits.push(ind.window_open?'窗 开':'窗 关');
      if(env.windows&&env.windows.length&&env.windows[0].orientation_deg!=null)envBits.push(
        '窗向 '+Math.round(env.windows[0].orientation_deg)+'°');
      if(env.wind_channel_factor&&Math.abs(env.wind_channel_factor-1)>0.01)envBits.push(
        '狭管×'+fmt(env.wind_channel_factor,2));
      var ow=env.outdoor||{};
      if(ow.temp_c!=null)envBits.push('室外 '+fmt(ow.temp_c,1)+'°C');
      if(ow.wind_kmh&&ow.wind_kmh>0)envBits.push('外风 '+fmt(ow.wind_kmh,1)+'km/h'+
        (ow.wind_dir_deg!=null?' '+Math.round(ow.wind_dir_deg)+'°':''));
      if(w.thermoregulation&&w.thermoregulation.clothing_clo!=null)envBits.push(
        '衣物 '+fmt(w.thermoregulation.clothing_clo,2)+'clo');
      if(env.freshness!=null)envBits.push('空气'+airWord(env.freshness));
      if(env.odor>=0.25)envBits.push(env.odor_note||'有点异味');
      if(env.occupants)envBits.push(env.occupants+' 人在场');
      if(env.heat_w)envBits.push('热源 '+Math.round(env.heat_w)+'W');
      if(env.facility_burden&&env.facility_burden.total_w)envBits.push(
        '电器 '+Math.round(env.facility_burden.total_w)+'W≈'+env.facility_burden.yuan_per_hour+'元/h');
      if(env.heating&&env.heating.length){
        var ht=env.heating[0];
        envBits.push('暖气'+(ht.power?'开':'关')+(ht.setpoint_c!=null?' '+fmt(ht.setpoint_c,0)+'°C':''));
      }
    }
    return '<div><div class="k">LOCATION · 地点</div><div class="v big">'+esc(w.name||'未进入场景')+
      '</div><div class="vsub">'+esc(path)+'</div></div>'+
      '<div><div class="k">DOING · 正在做什么</div><div class="v big">'+esc(activityDisplay(s,'没在做什么'))+
      '</div><div class="vsub">'+esc(ph)+(st?' · '+esc(st):'')+
      (settleBits.length?' · '+esc(settleBits.join(' · ')):'')+'</div></div>'+
      '<div><div class="k">环境</div><div class="v">'+esc(fmt(w.ambient_temp_c,1))+'°C</div>'+
      '<div class="vsub">'+esc(ex)+(w.pose?' · '+esc(w.pose):'')+'</div>'+
      (envBits.length?'<div class="vsub">'+esc(envBits.join(' · '))+'</div>':'')+'</div>'+
      '<div><div class="k">此刻</div><div class="v">'+esc(s.date||'')+'</div>'+
      '<div class="vsub">地点与活动每 4 秒同步</div></div>';
  }
  function renderHeart(d){
    var s=d.status||{},vt=s.vitals||{};
    var bpm=Number(vt.heart_rate_bpm||0)||70;
    var beat=(60/Math.max(40,bpm)).toFixed(2);
    return '<div class="chead"><div><div class="eyebrow">CARDIO · 软模拟</div><h2>心跳读数</h2></div>'+
      '<span class="tag">规律 · 模拟</span></div><div class="heartbig" style="--beat:'+beat+
      's"><span class="heart-emoji">♥</span><div><span class="hn">'+Math.round(bpm)+
      '</span><span class="unit">bpm</span><div class="muted">当前心率</div></div></div>'+
      '<div class="minigrid">'+mini('HRV',fmt(vt.hrv_ms,1),'ms')+mini('呼吸',
      fmt(vt.respiratory_rate,1),'/min')+mini('血糖',fmt(s.blood_glucose,1),'mmol/L')+
      '</div><div class="fineprint" style="margin-top:10px">心跳与心律均为生活软模拟。</div>';
  }
  function bodyNeeds(s){
    var en=pct(s.energy),mo=pct(s.mood),he=pct(s.health),st=pct(s.stress);
    var sa=Number(s.satiety_percent)||0,hy=Number(s.hydration_percent)||0;
    var bl=Number(s.bladder_percent)||0,bo=Number(s.bowel_percent)||0;
    var out='<div class="metric-grid">';
    out+=meter('精力',en,lowGood(en,30,15))+meter('心情',mo,lowGood(mo,35,20));
    out+=meter('健康',he,lowGood(he,60,40))+meter('压力',st,highBad(st,50,75));
    out+=meter('饱腹',sa,(sa<15||sa>110)?'danger':(sa<30||sa>100)?'warn':'good');
    out+=meter('水分',hy,lowGood(hy,50,20));
    out+=meter('尿意',bl,highBad(bl,70,90))+meter('便意',bo,highBad(bo,70,90));
    out+='</div><div class="tagrow">';
    if(s.activity_blocked)out+='<span class="tag warn">行动受阻</span>';
    if(s.diarrhea_count)out+='<span class="tag warn">腹泻 '+esc(s.diarrhea_count)+' 次</span>';
    if(Number(s.dehydration_percent)>0)out+='<span class="tag warn">脱水 '+esc(s.dehydration_percent)+'%</span>';
    out+='</div>';return out;
  }
  function bodyHormones(hs){
    if(!hs.length)return '<p class="empty">还没有激素数据</p>';
    return '<div class="hgrid">'+hs.map(function(x){
      var v=clamp(x.percent,0,100),lv=x.level==='high'?'high':x.level==='low'?'low':'normal';
      return '<div class="horm" title="'+esc(x.effect||'')+'"><div class="hrow"><span>'+
        esc(x.name||x.id)+'</span><b>'+Math.round(v)+'%</b></div><div class="track short"><i class="fill '+
        lv+'" style="width:'+v+'%"></i></div><div class="eff">'+esc(x.effect||'')+'</div></div>';
    }).join('')+'</div>';
  }
  function bodyVitals(d){
    var s=d.status||{},vt=s.vitals||{};
    var bp=fmt(vt.blood_pressure_systolic)+'/'+fmt(vt.blood_pressure_diastolic);
    return '<div class="vitalgrid">'+vital('血压',bp,'mmHg')+vital('核心体温',fmt(vt.body_temp_c,1),'°C')+
      vital('血氧',fmt(vt.oxygen_saturation_percent,1),'%')+
      vital('呼吸',fmt(vt.respiratory_rate,1),'/min')+vital('血糖',fmt(s.blood_glucose,1),'mmol/L')+
      vital('平均动脉压',fmt(vt.mean_arterial_pressure),'mmHg')+
      '</div><div class="fineprint" style="margin-top:8px">一般参考范围仅作软模拟展示；非测量、非诊断。</div>';
  }
  function bodyMind(vt,cognition){
    var eye=Math.round(Number(vt.eye_strain||0)*100);
    var out=meter('眼疲劳',eye,highBad(eye,55,75));
    var cog=cognition||{},eff=Math.round(Number(cog.efficiency||0)*100);
    out+='<div class="tagrow"><span class="tag">视力 '+esc(fmt(vt.vision,2))+
      '</span><span class="tag">脑区疲劳（越高越累）</span><span class="tag">认知效率 '+
      eff+'%</span></div><div class="brains">'+
      (vt.brain_regions||[]).map(function(b){
        var v=clamp(b.percent,0,100);
        return '<div class="brain"><div><span>'+esc(b.name)+'</span><b>'+Math.round(v)+
          '%</b></div><div class="track short"><i class="fill cyan" style="width:'+v+
          '%"></i></div></div>';}).join('')+'</div><div class="fineprint" style="margin-top:8px">'+
      '脑区疲劳按状态浮动；不是影像或检测。</div>';return out;
  }
  function bodyDigestion(dg){
    var full=Number(dg.stomach_fullness_percent)||0, comfort=Number(dg.comfort_percent)||0;
    var irrit=pct(dg.bowel_irritation);
    return '<div class="metric-grid">'+meter('胃充盈',full,highBad(full,75,95))+
      meter('消化舒适',comfort,lowGood(comfort,55,35))+meter('便意刺激',irrit,highBad(irrit,50,75))+
      '</div><div class="fineprint" style="margin-top:8px">消化是软模拟，不是解剖或检查。</div>';
  }
  function bodyFitness(ft){
    if(ft.strength_percent==null)return '<p class="empty">暂无锻炼收益数据</p>';
    var out='<div class="metric-grid">'+meter('力量',ft.strength_percent,'cyan')+
      meter('耐力',ft.endurance_percent,'cyan')+'</div><div class="minigrid" style="margin-top:10px">'+
      mini('体脂',fmt(ft.body_fat_percent,1),'%')+mini('瘦体重',fmt(ft.lean_mass_kg,1),'kg')+
      mini('近7天',fmt(ft.weekly_exercise_minutes,0),'分钟')+'</div><div class="tagrow"><span class="tag">'+
      esc(ft.level||'—')+'</span><span class="tag">BMI '+esc(fmt(ft.bmi,1))+'</span></div>';
    return out;
  }
  function bodyNutrition(s){
    var n=s.nutrition||{},items=n.items||[],rs=n.reserves||[];
    var out='';
    if(items.length)out+='<ul class="datatable">'+items.slice(0,16).map(function(x){
      var pct=(x.percent!=null)?' <span class="flag">'+esc(x.percent)+'%</span>':'';
      return '<li><span>'+esc(x.name)+'</span><b>'+esc(x.value)+esc(x.unit||'')+pct+'</b></li>';}).join('')+'</ul>';
    else out+='<p class="empty">今天还没有营养记录</p>';
    if(rs.length){
      out+='<div class="minilabel">营养储备（软模拟）</div><div class="tagrow">'+rs.map(function(x){
        var warn=(x.state&&x.state!=='ok');return '<span class="tag">'+esc(x.name)+' '+esc(x.percent)+'%'+
          (warn?' · '+esc(x.state_label||''):'')+'</span>';}).join('')+'</div>';
      var low=rs.filter(function(x){return x.state==='low'||x.state==='depleted';});
      if(low.length)out+='<div class="fineprint">偏低：'+low.map(function(x){return esc(x.name);}).join('、')+'</div>';
    }
    if(n.feelings&&n.feelings.length)out+='<div class="warnlist">'+n.feelings.slice(0,4).map(function(w){
      return '<div>感觉：'+esc(w)+'</div>';}).join('')+'</div>';
    if(n.warnings&&n.warnings.length)out+='<div class="warnlist">'+n.warnings.map(function(w){
      return '<div>提醒：'+esc(w)+'</div>';}).join('')+'</div>';
    out+='<div class="tagrow"><span class="tag">糖负荷 '+
      esc(fmt(s.glycemic_load_today,1))+'</span><span class="tag">饱腹曲线 '+
      esc(fmt(s.satiety_decay_hours,1))+'h</span></div><div class="fineprint">'+
      esc(n.reference_note||'生活软模拟，非医疗/营养诊断')+'</div>';
    return out;
  }
  function bodyPlans(s){
    var ps=s.plans||[],sc=s.schedule_today||[];
    var out='<div class="minilabel">今天想做的</div>';
    out+=ps.length?'<ul class="dots">'+ps.slice(0,6).map(function(x){
      return '<li>'+esc(x)+'</li>';}).join('')+'</ul>':'<p class="empty">还没定计划</p>';
    if(sc.length)out+='<div class="minilabel">今日安排</div><div class="schedule">'+sc.slice(0,6).map(function(x){
      return '<div>'+esc(x.start||'')+' · '+esc(x.title||x.name||'')+'</div>';}).join('')+'</div>';
    return out;
  }
  function bodySleep(s){
    var sl=s.last_sleep||{},reg=s.sleep_regularity;
    var out='';
    if(sl.slept_minutes==null)out+='<p class="empty">还没有睡眠记录</p>';
    else{
      var hrs=Math.round(Number(sl.slept_minutes||0)/6)/10;
      out+='<div class="minigrid" style="margin-top:0">'+mini('昨夜睡了',fmt(hrs,1),'h')+
        mini('质量',Math.round(Number(sl.quality||0)*100),'%')+mini('熬夜',fmt(sl.overtime_minutes,0),'min')+
        '</div>';
    }
    if(reg!=null)out+=meter('作息规律度',Math.round(Number(reg)*100),lowGood(reg*100,50,30));
    else out+='<div class="tagrow"><span class="tag">作息规律度 —</span></div>';
    return out;
  }
  function bodyScenes(d){
    var sc=d.scenes||[];
    if(!sc.length)return '<p class="empty">世界还未展开</p>';
    var large=sc.filter(function(x){return x.tier==='large';});
    var small=sc.filter(function(x){return x.tier==='small';});
    var rooms=sc.filter(function(x){return x.tier==='room';});
    var cur=sc.filter(function(x){return x.current;})[0];
    var out='<div class="tagrow" style="margin-top:0">'+large.slice(0,5).map(function(x){
      return '<span class="tag'+(x.current?' now':'')+'">'+esc(x.name)+'</span>';}).join('')+
      '</div><div class="fineprint" style="margin-top:10px">'+sc.length+' 个地点 · '+
      small.length+' 小场景 · '+rooms.length+' 房间 · '+
      sc.reduce(function(a,x){return a+(Number(x.objects)||0);},0)+' 物件</div>';
    if(cur)out+='<div class="fineprint" style="margin-top:5px">此刻：'+
      esc((cur.path||[]).join(' › '))+'</div>';
    return out;
  }
  function bodyMetrics(d){
    var ms=((d.health||{}).metrics)||[];
    if(!ms.length)return '<p class="empty">还没有自定义健康指标</p>';
    return '<ul class="metrics-list">'+ms.slice(0,20).map(function(m){
      var fl=m.flag==='high'?'(偏高)':m.flag==='low'?'(偏低)':'';
      return '<li><span>'+esc(m.name||m.id)+'</span><span><b>'+
        esc(m.latest==null?'未记录':fmt(m.latest,1)+(m.unit||''))+'</b>'+
        (fl?' <span class="flag">'+fl+'</span>':'')+'</span></li>';}).join('')+'</ul>';
  }
  function bodyMedical(d){
    var med=d.medical||{},cs=med.cases||[],ins=med.insurance||{};
    var map={awaiting_plan:'待医生方案',plan_proposed:'待选检查',exams_chosen:'已选检查',
      exams_paid:'已缴费',results_ready:'有检查结果',treatment_planned:'治疗中',
      admitted:'住院中',closed:'已结束'};
    var out='';
    if(cs.length)out='<ul class="datatable">'+cs.slice(-4).reverse().map(function(c){
      var ex=c.exams||[],rr=Number(c.results_ready)||0;
      return '<li><span>'+esc(c.facility||'就诊')+'</span><b>'+esc(map[c.status]||c.status||'—')+
        ' · 检查 '+ex.length+' / 结果 '+rr+'</b></li>';}).join('')+'</ul>';
    else out='<p class="empty">暂无就诊记录</p>';
    if(ins.enabled)out+='<div class="tagrow"><span class="tag">医保 '+esc(ins.name||'已配置')+
      ' · 报销 '+Math.round(Number(ins.reimbursement_rate||0)*100)+'%</span><span class="tag">已用 '+
      fmt(ins.used,1)+' / '+fmt(ins.annual_cap,1)+'</span></div>';
    else out+='<div class="fineprint" style="margin-top:8px">医保未配置</div>';
    return out;
  }
  function bodyNotes(d){
    var ns=(d.recent_notes||[]).slice().reverse();
    if(!ns.length)return '<p class="empty">暂无小记</p>';
    return '<div class="notes-list">'+ns.map(function(x){
      var t=typeof x==='string'?x:(x&&x.text?x.text:JSON.stringify(x));
      return '<div class="note">'+esc(t)+'</div>';}).join('')+'</div>';
  }
  function renderCards(d){
    var s=d.status||{},vt=s.vitals||{},dg=s.digestion||{},ft=s.fitness||{};
    var out='';
    out+=panel('NEEDS','身体与需求',bodyNeeds(s),'span4');
    out+=panel('HORMONES','激素与效果',bodyHormones(s.hormones||[]),'span8');
    out+=panel('VITALS','生命体征',bodyVitals(d),'span4');
    out+=panel('MIND · EYES','眼疲劳与脑区',bodyMind(vt,s.cognition),'span4');
    out+=panel('GUT','消化',bodyDigestion(dg),'span4');
    out+=panel('FITNESS','锻炼收益',bodyFitness(ft),'span4');
    out+=panel('FOOD','今日营养',bodyNutrition(s),'span4');
    out+=panel('PLANS','今天与她',bodyPlans(s),'span4');
    out+=panel('WORLD','生活圈',bodyScenes(d),'span4');
    out+=panel('SLEEP','昨夜睡眠',bodySleep(s),'span4');
    out+=panel('METRICS','自定义健康指标',bodyMetrics(d),'span4');
    out+=panel('MEDICAL','医疗记录',bodyMedical(d),'span6');
    out+=panel('DIARY','最近小记',bodyNotes(d),'span6');
    return out;
  }
  var cv=document.getElementById('ecgCanvas'),ctx=null,dpr=1;
  var E={phase:0,last:0,bpm:70,rr:857,pr:160,qrs:90,qt:388,qtc:400,pAmp:.12,rAmp:.95,
    st:0,dpr:1,w:0,h:0};
  function sizeCanvas(){
    if(!cv)return;var r=cv.getBoundingClientRect();dpr=Math.min(2,window.devicePixelRatio||1);
    cv.width=Math.max(300,Math.round(r.width*dpr));cv.height=Math.max(120,Math.round(r.height*dpr));
    E.w=Math.max(300,Math.round(r.width));E.h=Math.max(120,Math.round(r.height));E.dpr=dpr;
    if(ctx)ctx.setTransform(dpr,0,0,dpr,0,0);
  }
  function setEcg(vt){
    var e=vt.ecg||{};E.bpm=Number(vt.heart_rate_bpm||e.rate_bpm||70)||70;
    E.rr=Number(e.rr_ms||60000/E.bpm)||857;E.pr=Number(e.pr_ms||160)||160;
    E.qrs=Number(e.qrs_ms||90)||90;E.qt=Number(e.qt_ms||388)||388;
    E.qtc=Number(e.qtc_ms||400)||400;E.pAmp=Number(e.p_amp_mv||.12)||.12;
    E.rAmp=Number(e.r_amp_mv||.95)||.95;E.st=Number(e.st_deviation_mv||0)||0;
    var rate=document.getElementById('ecgBpm');if(rate)rate.textContent=Math.round(E.bpm);
    var meta=document.getElementById('ecgMeta');
    if(meta)meta.innerHTML=[['RR',E.rr+' ms'],['PR',E.pr+' ms'],['QRS',E.qrs+' ms'],
      ['QT / QTc',E.qt+' / '+E.qtc+' ms'],['P / R',E.pAmp+' / '+E.rAmp+' mV'],
      ['ST',E.st+' mV'],['节律',(e.rhythm||'—').replace('_simulated','')],['来源','软模拟']]
      .map(function(x){return '<div>'+esc(x[0])+'<b>'+esc(x[1])+'</b></div>';}).join('');
  }
  function waveAt(ms){
    var rr=Math.max(300,E.rr),t=((ms%rr)+rr)%rr,pr=Math.max(60,E.pr),qrs=Math.max(30,E.qrs);
    var qt=Math.max(pr+qrs+10,E.qt),amp=E.rAmp,v=0;
    var pc=pr*.33,ps=Math.max(8,pr*.12);
    v+=.55*E.pAmp*Math.exp(-.5*Math.pow((t-pc)/ps,2));
    if(t>=pr&&t<pr+qrs){
      var u=(t-pr)/qrs;
      if(u<.22)v+=-.28*amp*(u/.22);
      else if(u<.46)v+=-.28*amp+((u-.22)/.24)*1.28*amp;
      else if(u<.68)v+=amp-((u-.46)/.22)*1.3*amp;
      else v+=-.30*amp+((u-.68)/.32)*.30*amp;
    }
    var t0=Math.max(pr+qrs+.04*rr,qt*.5);
    if(t>=t0&&t<=qt)v+=.22*amp*Math.sin(Math.PI*(t-t0)/(qt-t0));
    return v+E.st;
  }
  function drawEcg(){
    if(!ctx||!cv||E.w<2||E.h<2)return;
    var w=E.w,h=E.h,mid=h*.55,scale=h*.30;
    ctx.clearRect(0,0,w,h);
    var bg=ctx.createLinearGradient(0,0,0,h);bg.addColorStop(0,'#fbfff0');
    bg.addColorStop(1,'#f5fad7');ctx.fillStyle=bg;ctx.fillRect(0,0,w,h);
    ctx.strokeStyle='rgba(86,133,84,.1)';ctx.lineWidth=1;
    for(var x=0;x<w;x+=18){ctx.beginPath();ctx.moveTo(x+.5,0);ctx.lineTo(x+.5,h);ctx.stroke();}
    for(var y=0;y<h;y+=18){ctx.beginPath();ctx.moveTo(0,y+.5);ctx.lineTo(w,y+.5);ctx.stroke();}
    ctx.strokeStyle='rgba(69,120,85,.22)';ctx.setLineDash([4,7]);
    ctx.beginPath();ctx.moveTo(0,mid);ctx.lineTo(w,mid);ctx.stroke();ctx.setLineDash([]);
    var span=Math.max(2400,E.rr*7),step=Math.max(1.5,w/460);
    for(var k=0;k<2;k++){
      ctx.beginPath();
      for(var px=0;px<=w;px+=step){
        var tm=E.phase-(w-px)/w*span;
        var yv=mid-waveAt(tm)*scale;
        if(px===0)ctx.moveTo(px,yv);else ctx.lineTo(px,yv);
      }
      if(k===0){
        ctx.strokeStyle='rgba(220,95,101,.20)';ctx.lineWidth=4;
        ctx.save();ctx.shadowColor='rgba(210,78,89,.34)';ctx.shadowBlur=15;ctx.stroke();ctx.restore();
      }else{
        var g=ctx.createLinearGradient(0,0,w,0);g.addColorStop(0,'rgba(203,65,82,.16)');
        g.addColorStop(.55,'rgba(206,70,86,.68)');g.addColorStop(1,'#c24055');
        ctx.strokeStyle=g;ctx.lineWidth=2;ctx.lineJoin='round';ctx.stroke();
      }
    }
    var cur=mid-waveAt(E.phase)*scale;
    ctx.beginPath();ctx.arc(w-3,cur,4,0,Math.PI*2);ctx.fillStyle='#c23f55';ctx.fill();
    ctx.beginPath();ctx.arc(w-3,cur,9,0,Math.PI*2);ctx.strokeStyle='rgba(200,75,90,.3)';
    ctx.lineWidth=1.5;ctx.stroke();
  }
  function loop(ts){
    if(!E.last)E.last=ts;var dt=Math.min(80,Math.max(0,ts-E.last));E.last=ts;
    if(!document.hidden)E.phase+=dt;
    drawEcg();requestAnimationFrame(loop);
  }
  function tierName(t){return {city:'城市',large:'大区',small:'小场景',room:'房间'}[t]||'地点';}
  function expName(x){return {indoor:'室内',outdoor:'室外',semi_open:'半开放'}[x]||x||'—';}
  function floorText(x){return x.floor==null?'':(x.floor_label||(x.floor+'层'));}
  function sceneButton(k,counts){
    return '<button type="button" class="scene-node'+(k.current?' now':'')+'" data-scene="'+
      esc(k.id)+'"><span><b>'+esc(k.name)+'</b><em>'+esc(tierName(k.tier))+' · '+
      esc(k.kind||'地点')+(k.floor!=null?' · '+esc(floorText(k)):'')+'</em></span><i>'+
      (counts[k.id]||0)+' 子级</i></button>';
  }
  function objectDetail(s){
    var o=(s.objects||[]).filter(function(x){return x.id===exState.object;})[0];
    if(!o)return '<div class="obj-hint">点上面任一行，展开物件的详细、属性和容器内容。</div>';
    var out='<div class="obj-detail"><div class="chead"><div><div class="eyebrow">OBJECT DETAIL</div><h3>'+
      esc(o.name)+'</h3></div><span class="tag">'+esc(o.type||'object')+'</span></div><p>'+
      esc(o.detail||'（这个物件还没有详细描写）')+'</p><div class="kvline"><span>id</span><code>'+
      esc(o.id)+'</code>'+(o.capacity?'<span>容量</span><b>'+esc(o.capacity)+'</b>':'')+'</div>';
    var at=o.attrs||{};if(Object.keys(at).length)out+='<pre>'+esc(JSON.stringify(at,null,2))+'</pre>';
    if((o.contents||[]).length)out+='<ul class="contents">'+o.contents.map(function(c){
      return '<li>'+esc(c.name||c.id)+' × '+esc(c.qty)+' <span class="muted">'+esc(c.type||'')+
        '</span></li>';}).join('')+'</ul>';
    return out+'<div class="fineprint">再次点击该物品行可收起。</div></div>';
  }
  function objectsBlock(s){
    var os=s.objects||[];
    if(!os.length)return '<div class="subblock"><div class="navtitle">物品表</div>'+
      '<p class="empty">这里没有物件。</p></div>';
    var rows=os.map(function(o){
      return '<tr data-object="'+esc(o.id)+'" class="'+(exState.object===o.id?'selected':'')+
        '"><td><span class="objname">'+esc(o.name)+'</span><span class="objid">'+esc(o.id)+
        '</span></td><td><span class="tag">'+esc(o.type||'object')+'</span></td><td>'+
        esc(o.hint||'')+'</td></tr>';}).join('');
    return '<div class="subblock"><div class="navtitle">物品表 <span>'+os.length+
      '</span><em>点一行看详情</em></div><div class="table-wrap"><table class="objtable"><thead><tr>'+
      '<th>物品</th><th>类型</th><th>提示</th></tr></thead><tbody>'+rows+'</tbody></table></div>'+
      objectDetail(s)+'</div>';
  }
  function extrasBlock(s){
    var out='';
    if((s.services||[]).length)out+='<div class="subblock"><div class="navtitle">服务</div><div class="tagrow">'+
      s.services.map(function(x){return '<span class="tag">'+esc(x.name)+' · '+esc(x.price)+'</span>';}).join('')+
      '</div></div>';
    if((s.plants||[]).length)out+='<div class="subblock"><div class="navtitle">植物</div><div class="tagrow">'+
      s.plants.map(function(x){return '<span class="tag">'+esc(x.name)+' · 生长 '+esc(x.stage_percent)+
        '% · 水分 '+esc(x.water_percent)+'%</span>';}).join('')+'</div></div>';
    return out;
  }
  function renderExplorer(d){
    var det=d.scene_details||{},scenes=d.scenes||[],by={},counts={};
    scenes.forEach(function(x){by[x.id]=x;});
    scenes.forEach(function(x){if(x.parent_id)counts[x.parent_id]=(counts[x.parent_id]||0)+1;});
    var curScene=scenes.filter(function(x){return x.current;})[0];
    var city=scenes.filter(function(x){return x.tier==='city';})[0]||scenes[0];
    if(!exState.scene||!det[exState.scene]){exState.scene=city?city.id:'';exState.object='';}
    var s=det[exState.scene];
    if(!s){explorer.innerHTML='<p class="empty">世界还没有场景。</p>';return;}
    if(exState.object&&!(s.objects||[]).some(function(o){return o.id===exState.object;}))exState.object='';
    var crumbs=[],walk=exState.scene,guard={};
    while(walk&&by[walk]&&!guard[walk]){guard[walk]=1;crumbs.unshift(by[walk]);walk=by[walk].parent_id||'';}
    var crumbHtml=crumbs.map(function(x,i){return (i?'<span class="sep">›</span>':'')+
      '<button type="button" data-scene="'+esc(x.id)+'">'+esc(x.name)+'</button>';}).join('');
    var kids=scenes.filter(function(x){return x.parent_id===s.id;});
    var nav=kids.length?kids.map(function(x){return sceneButton(x,counts);}).join(''):
      '<p class="empty">这里没有更小的地点了，'+esc(s.name)+' 已经很里面。</p>';
    var meta='<span class="tag">'+esc(tierName(s.tier))+'</span><span class="tag">'+esc(s.kind||'—')+
      '</span>'+(s.floor!=null?'<span class="tag">'+esc(floorText(s))+'</span>':'')+
      '<span class="tag">'+esc(expName(s.exposure))+'</span>';
    var main='<div class="chead"><div><div class="eyebrow">SCENE</div><h3>'+esc(s.name)+
      '</h3></div></div><div class="tagrow" style="margin-top:0">'+meta+'</div><p class="scenehint">'+
      esc(s.hint||'（没有场景说明）')+'</p><div class="fineprint" style="margin-top:5px">'+
      esc((s.path||[]).join(' › '))+'</div>'+objectsBlock(s)+extrasBlock(s);
    explorer.innerHTML='<div class="chead"><div><div class="eyebrow">ATLAS · 可逐级点开</div>'+
      '<h2>场景与物品表</h2></div><div class="explorer-actions">'+
      (by[exState.scene]&&by[exState.scene].parent_id?'<button type="button" data-scene="'+
      esc(by[exState.scene].parent_id)+'">← 上一级</button>':'')+
      '<button type="button" data-scene="'+esc(city?city.id:'')+'">看全城</button>'+
      '<button type="button" data-scene="'+
      esc(curScene?curScene.id:'')+'">回到当前</button></div></div><div class="crumbs">'+crumbHtml+
      '</div><div class="explorer-grid"><div class="scene-nav"><div class="navtitle">下一层地点 <span>'+
      kids.length+'</span></div>'+nav+'</div><div class="scene-main">'+main+'</div></div>';
  }
  var feelingNames={smell:'闻见',sound:'听见',taste:'尝到',touch:'触到'};
  function renderFeelings(d){
    var f=d.feelings||{},s=d.sensory||{},senses=s.items||[];
    var out='<div><div class="eyebrow">FEELING · 此刻感觉</div><h2>此刻，她的感觉</h2>'+
      '<p class="feeling-summary">'+esc(f.summary||'状态平稳，没什么特别的感觉。')+'</p></div>';
    if(!senses.length)return out;
    return out+'<div class="sensory-col">'+senses.slice(0,5).map(function(x){
      var name=feelingNames[x.kind]||x.kind||'';
      return '<span class="sensory-chip"><b>'+esc(name)+'</b>'+
        (x.source?'<em>'+esc(x.source)+'</em> ':'')+esc(x.text)+'</span>';
    }).join('')+'</div>';
  }
  function renderMap(d){
    var m=d.map||{},pts=(m.points||[]).filter(function(p){return p.x!=null;}),edges=m.edges||[];
    var by={};pts.forEach(function(p){by[p.id]=p;});
    var lines=edges.map(function(e){var a=by[e.parent],b=by[e.child];
      if(!a||!b)return '';
      return '<line x1="'+a.x+'" y1="'+a.y+'" x2="'+b.x+'" y2="'+b.y+'"/>';}).join('');
    var dots=pts.map(function(p){
      var big=p.tier==='city'||p.tier==='large'||p.current;
      var r=p.current?2.4:big?1.5:0.9;
      var label=big?'<text x="'+p.x+'" y="'+(p.y-1.8)+'">'+esc(p.name)+'</text>':'';
      return '<g class="map-pin'+(p.current?' on':'')+'"><circle cx="'+p.x+'" cy="'+p.y+
        '" r="'+r+'"/>'+label+'</g>';}).join('');
    var near=pts.filter(function(p){return p.distance_m>0;})
      .sort(function(a,b){return a.distance_m-b.distance_m;}).slice(0,4);
    var cur=pts.filter(function(p){return p.current;})[0];
    var cap='<div class="map-caption"><strong>'+esc(cur?cur.name:'还没进入地点')+'</strong>';
    if(near.length)cap+='<small>近处：'+near.map(function(p){
      return esc(p.name)+' '+p.distance_m+'m';}).join(' · ')+'</small>';
    cap+='</div>';
    return '<div class="chead"><div><div class="eyebrow">MAP · 生活圈地图</div>'+
      '<h2>她的小地图</h2></div><span class="map-scale">1 单位 ≈ 20m</span></div>'+
      '<div class="map-wrap"><svg viewBox="0 0 100 54" role="img" aria-label="生活圈场景地图">'+
      '<g class="map-lines">'+lines+'</g>'+dots+'</svg></div>'+cap;
  }
  function economyBrief(t){
    var e=t.economy||{},a=e.assets||{},by=e.by_kind||{};
    if(e.money==null&&e.count==null)return '';
    var ks=Object.keys(by);
    var line='<b>资金</b> · 余额 ¥'+fmt(e.money,2)+' · '+fmt(e.window_days||30,0)+
      '天 收入 ¥'+fmt(e.income,2)+' / 支出 ¥'+fmt(e.expense,2)+' / 净 ¥'+fmt(e.net,2);
    if(ks.length)line+=' · 分类 '+ks.map(function(k){var v=by[k]||{};
      return esc(k)+' '+fmt(v.count,0)+'笔';}).join('、');
    line+=' · 物品 '+fmt(a.loose_item_count,0)+' 件 / 穿戴 '+fmt(a.worn_item_count,0)+' 件';
    return '<div style="font-size:12px;line-height:1.7;padding:4px 10px">'+line+'</div>';
  }
  function courseBrief(t){
    var c=t.courses||{},rows=c.courses||[];
    if(!c.available||!rows.length)return '';
    var html='<div style="font-size:12px;line-height:1.7;padding:4px 10px">';
    html+=rows.map(function(x){
      var e=Math.round((x.completion||0)*100),m=Math.round((x.weighted_mastery||0)*100);
      var n=x.next_class?((x.next_class.date||'')+' '+(x.next_class.start||'')+' '+
        (x.next_class.location_id||'')):'待定';
      var w=(x.weak_points||[]).map(function(z){return esc(z.title||z.id);}).join('、')||'无';
      return '<div><b>'+esc(x.name||x.id)+'</b> · 完课 '+e+'% · 掌握 '+m+'% · 弱项 '+w+
        ' · 下一节 '+esc(n)+' · 考试 '+(x.exam_count||0)+'</div>';
    }).join('');
    var sem=c.semester||{};
    if(sem.total_weeks){
      var wk=sem.current_week?('第 '+sem.current_week+'/'+sem.total_weeks+' 周')
        :(sem.phase==='before'?'学期未开始':(sem.phase==='after'?'学期已结束':'暂无排课'));
      html+='<div>学期：'+wk+' · '+(sem.credits_total||0)+' 学分</div>';
    }
    var sch=(c.scholarships||[]).map(function(s){return esc(s.name)+
      (s.claimed_this_period?'（已领）':s.eligible?'（可申领）':'（未达标）');}).join(' / ');
    if(sch)html+='<div>奖学金：'+sch+'</div>';
    return html+'</div>';
  }
  function renderTables(d){
    if(!tablesCard)return;
    var t=d.tables||{},w=t.weather||{},r=t.recipes||{},o=t.objects||{},s=t.shops||{};
    var e=t.economy||{};
    var cond=conditionBrief(t);
    var wtext=w.available?('天气 '+((w.text||'')+' '+(w.temp_c==null?'':w.temp_c+'°C')))
      :('天气 无（'+((w.temp_source)||'seasonal_model')+'）');
    var stat=wtext+' / 食谱 '+((r.count)||0)+' / 物件 '+((o.count)||0)+' / 商店 '+((s.count)||0)+
      ' / 资金 '+(e.money==null?'—':'¥'+fmt(e.money,2));
    tablesCard.innerHTML='';
    var det=document.createElement('details');
    det.open=tablesCard.getAttribute('data-open')==='1';
    det.addEventListener('toggle',function(){tablesCard.setAttribute('data-open',det.open?'1':'0');});
    var sm=document.createElement('summary');sm.textContent='观察表 · '+stat;det.appendChild(sm);
    var pre=document.createElement('pre');pre.style.whiteSpace='pre-wrap';
    var eco=economyBrief(t);if(eco){var ebox=document.createElement('div');ebox.innerHTML=eco;det.appendChild(ebox);}
    var brief=courseBrief(t);if(brief){var box=document.createElement('div');box.innerHTML=brief;det.appendChild(box);}
    if(cond){var cbox=document.createElement('div');cbox.innerHTML=cond;det.appendChild(cbox);}
    pre.style.maxHeight='320px';pre.style.overflow='auto';
    pre.textContent=JSON.stringify(t,null,2);det.appendChild(pre);tablesCard.appendChild(det);
  }
  function conditionBrief(t){
    var c=t.condition||{},ld=c.low_durability||[],dw=c.dirty_ware||[];
    if(!ld.length&&!dw.length)return '';
    var h='<div><b>耐久/脏污</b>：耐久偏低 '+ld.length+'，待洗 '+dw.length;
    if(ld.length)h+=' · 低耐久：'+ld.slice(0,4).map(function(x){
      return esc(x.name)+' '+Math.round(Number(x.durability||0)*100)+'%';}).join('，');
    if(dw.length)h+=' · 待洗：'+dw.slice(0,4).map(function(x){
      return esc(x.name)+'（'+esc(x.state_text||'')+'）';}).join('，');
    return h+'</div>';
  }
  var HIST_LABELS={energy:'精力',mood:'心情',satiety:'饱腹',hydration:'水分',stress:'压力',
    social_battery:'社交电量',bladder:'膀胱',bowel:'便意',health:'健康',dehydration:'脱水',
    digestive_comfort:'消化舒适',stomach_fullness:'胃充盈',eye_strain:'眼疲劳',
    sleep_quality:'睡眠质量',h_cortisol:'皮质醇',h_melatonin:'褪黑素',h_insulin:'胰岛素',
    h_ghrelin:'饥饿素',h_leptin:'瘦素',h_dopamine:'多巴胺',h_serotonin:'血清素',
    h_oxytocin:'催产素',h_noradrenaline:'去甲肾上腺素',h_adrenaline:'肾上腺素',
    h_endorphin:'内啡肽',brain_prefrontal:'前额叶',brain_limbic:'边缘系统',
    brain_reward:'奖赏回路',brain_memory:'记忆',brain_visual:'视觉',brain_language:'语言',
    env_freshness:'空气清新度',env_odor:'异味',env_co2_load:'CO₂负荷',env_temp_load:'温度偏离',
    env_core_temp_c:'核心体温',env_air_speed_mps:'风感m/s',env_ach_effective:'换气ACH',
    env_window_open:'窗开1/0',env_outdoor_temp_c:'室外温',env_outdoor_wind_kmh:'外风km/h'};
  var HIST_COLORS=['#d18b2c','#bd5f91','#3f8d68','#2e86b9','#c34c42','#8170b5',
    '#7c8b2c','#a25a3a','#288a86','#9b6c2d','#ab6b9a','#4b72b0','#6f9a3d','#a56c5d'];
  var HIST_GROUPS=[['core','综合'],['needs','需求'],['emotion','情绪'],['body','身体'],
    ['hormones','激素'],['brain','脑区'],['environment','环境'],['thermo','冷热风场']];
  var HIST_LEVELS=[['simple','精简'],['standard','标准'],['detail','详细']];
  var HIST_HOURS=[[6,'6 小时'],[12,'12 小时'],[24,'24 小时'],[48,'48 小时'],
    [72,'3 天'],[168,'7 天'],[336,'14 天']];
  function histSelect(id,items,cur){
    return '<select id="'+id+'" style="font:inherit;border:1px solid var(--line);'+
      'border-radius:8px;background:var(--cream);color:inherit;padding:2px 6px">'+
      items.map(function(x){return '<option value="'+esc(x[0])+'"'+
        (String(x[0])===String(cur)?' selected':'')+'>'+esc(x[1])+'</option>';}).join('')+
      '</select>';
  }
  function renderHistory(h){
    h=h||{};var rows=h.samples||[];var fields=h.fields&&h.fields.length?h.fields:
      ['energy','mood','stress','satiety','hydration','social_battery'];
    var hh=Math.round(Number(h.hours)||histState.hours);
    var head='<div class="chead"><div><div class="eyebrow">METRICS · HISTORY</div>'+
      '<h2>核心参数历史</h2></div><div class="fineprint">最近 '+hh+'h · '+
      rows.length+' 点'+(h.raw_count&&h.raw_count!==rows.length?' / 原始 '+h.raw_count:'')+
      ' · 可观测≤'+Math.round((Number(h.max_hours)||336)/24)+'天（10分钟/点）</div></div>';
    var controls='<div class="tagrow" style="align-items:center;gap:14px">'+
      '<label>时间范围 '+histSelect('histHours',HIST_HOURS,hh)+'</label>'+
      '<label>参数类型 '+histSelect('histGroup',HIST_GROUPS,h.group||histState.group)+'</label>'+
      '<label>复杂档位 '+histSelect('histLevel',HIST_LEVELS,h.level||histState.level)+'</label>'+
      '</div>';
    if(rows.length<2)return head+controls+'<p class="empty">还没有足够的历史样本；'+
      '每10分钟记一次，等下一次 needs 结算后再看。</p>';
    var names=fields.map(function(k,i){return [k,HIST_LABELS[k]||k,
      HIST_COLORS[i%HIST_COLORS.length]];});
    var w=1000,hgt=240,pad=8,n=rows.length;
    function x(i){return pad+(w-2*pad)*i/(n-1);}
    function y(v){return hgt-pad-(hgt-2*pad)*clamp(v,0,1);}
    var svg='<svg viewBox="0 0 '+w+' '+hgt+'" role="img" aria-label="核心参数历史曲线" '+
      'style="width:100%;height:240px;display:block">'+
      '<line x1="0" y1="'+pad+'" x2="'+w+'" y2="'+pad+'" stroke="#d8dedb"/>'+
      '<line x1="0" y1="'+(hgt/2)+'" x2="'+w+'" y2="'+(hgt/2)+'" stroke="#d8dedb"/>'+
      '<line x1="0" y1="'+(hgt-pad)+'" x2="'+w+'" y2="'+(hgt-pad)+'" stroke="#d8dedb"/>';
    names.forEach(function(k){
      var pts=[];
      for(var i=0;i<n;i++){var v=rows[i][k[0]];
        if(v!=null&&isFinite(Number(v)))pts.push(x(i).toFixed(1)+','+y(v).toFixed(1));}
      if(pts.length>1)svg+='<polyline fill="none" stroke="'+k[2]+'" stroke-width="2.4" '+
        'stroke-linejoin="round" stroke-linecap="round" points="'+pts.join(' ')+'"/>';
    });
    svg+='</svg>';
    var last=rows[n-1];
    var legend=names.map(function(k){return '<span style="display:inline-flex;gap:4px;'+
      'align-items:center;margin-right:12px"><i style="display:inline-block;width:10px;'+
      'height:10px;border-radius:50%;background:'+k[2]+'"></i>'+esc(k[1])+' '+
      fmt(last[k[0]],2)+'</span>';}).join('');
    var span='从 '+new Date(rows[0].ts*1000).toLocaleString('zh-CN',{hour12:false})+
      ' 到 '+new Date(last.ts*1000).toLocaleTimeString('zh-CN',{hour12:false});
    return head+controls+svg+'<div class="tagrow">'+legend+'</div><div class="fineprint">'+
      span+'；0–1 软模拟量（睡眠质量/激素/脑区亦同），不是体检结果。</div>';
  }
  function renderRuntime(rt){
    var el=document.getElementById('runtimebar');if(!el)return;
    if(!rt||rt.state==='unknown'){el.innerHTML='<div class="fineprint">运行状态：暂时读不到 MaiBot 日志（未知）。</div>';return;}
    var q=rt.qq||{},a=rt.alerts||[];
    var qs=q.state==='online'?'QQ 心跳正常':q.state==='stale'?'QQ 心跳超时':q.state==='offline'?'QQ 离线':'QQ 未知';
    var tone=a.length?'#b45309':'#15803d';
    var html='<div style="display:flex;gap:14px;align-items:center;flex-wrap:wrap">'+
      '<b style="color:'+tone+'">● 运行状态'+(a.length?' · '+esc(a.length)+' 个告警':' · 正常')+'</b>'+
      '<span>'+esc(qs)+(q.age_seconds!=null?' · '+Math.round(Number(q.age_seconds))+'秒前':'')+'</span>'+
      '<span>近'+esc(rt.window_minutes||30)+'分钟 warning '+esc(rt.warnings||0)+' / error '+esc(rt.errors||0)+'</span>'+
      ((rt.balance||{}).error?'<span style="color:#b91c1c">● 模型 API 余额不足</span>':'')+'</div>';
    for(var i=0;i<a.length;i++){var x=a[i]||{},c=x.severity==='critical'?'#b91c1c':'#b45309';
      html+='<div style="margin-top:6px;color:'+c+'"><b>'+esc(x.title)+'</b> · '+esc(x.detail)+'</div>';}
    el.innerHTML=html;
  }
  function render(d){
    hero.className='hero';hero.innerHTML=renderHero(d);nowline.innerHTML=renderNow(d);
    renderRuntime(d.runtime);
    feelingsCard.innerHTML=renderFeelings(d);
    mapCard.innerHTML=renderMap(d);
    heartCard.innerHTML=renderHeart(d);cards.innerHTML=renderCards(d);setEcg((d.status||{}).vitals||{});
    if(histState.data==null)histState.data=d.metrics_history||{};
    historyCard.innerHTML=renderHistory(histState.data);
    lastData=d;renderTables(d);renderExplorer(d);
  }
  async function load(){
    if(busy)return;busy=true;
    try{
      var r=await fetch('/api/observer/snapshot',{cache:'no-store'});
      if(!r.ok)throw Error('HTTP '+r.status);
      var d=await r.json();render(d);
      updatedEl.textContent='更新于 '+new Date().toLocaleTimeString('zh-CN',{hour12:false});
      updatedEl.classList.remove('offline');
    }catch(e){
      updatedEl.textContent='连接中断 · 保留上次数据';updatedEl.classList.add('offline');
    }
    busy=false;
  }
  async function loadHistory(){
    if(histState.busy)return;
    histState.busy=true;
    try{
      var q='?hours='+histState.hours+'&group='+encodeURIComponent(histState.group)+
        '&level='+encodeURIComponent(histState.level);
      var opt={cache:'no-store'};
      if(typeof token!=='undefined'&&token)opt.headers={'Authorization':'Bearer '+token};
      var r=await fetch('/api/observer/metrics-history'+q,opt);
      if(!r.ok)throw Error('HTTP '+r.status);
      histState.data=await r.json();
      if(historyCard)historyCard.innerHTML=renderHistory(histState.data);
    }catch(e){}
    histState.busy=false;
  }
  if(historyCard)historyCard.addEventListener('change',function(ev){
    var el=ev.target;if(!el||!el.id)return;
    if(el.id==='histHours')histState.hours=Number(el.value)||24;
    else if(el.id==='histGroup')histState.group=el.value;
    else if(el.id==='histLevel')histState.level=el.value;
    else return;
    loadHistory();
  });
  if(explorer){explorer.addEventListener('click',function(ev){
    var b=ev.target.closest?ev.target.closest('[data-scene]'):null;
    if(b){exState.scene=b.getAttribute('data-scene');exState.object='';
      if(lastData)renderExplorer(lastData);return;}
    var o=ev.target.closest?ev.target.closest('[data-object]'):null;
    if(o){var oid=o.getAttribute('data-object');exState.object=(exState.object===oid?'':oid);
      if(lastData)renderExplorer(lastData);}
  });}
  ctx=cv?cv.getContext('2d'):null;sizeCanvas();
  window.addEventListener('resize',sizeCanvas);
  requestAnimationFrame(loop);load();setInterval(load,4000);setInterval(loadHistory,30000);
})();
</script></body></html>
"""

def admin_dashboard_html() -> str:
    """管理层状态观测台：复用观察窗样式，但必须用管理密钥读 /api/snapshot。"""
    from maimai_daily.persona_fit_ui import persona_fit_panel, persona_fit_script
    html = OBSERVER_HTML
    html = html.replace("<title>麦麦 · 生活观测窗</title>", "<title>麦麦生活圈 · 管理层观测台</title>")
    html = html.replace("<b>麦麦<span>生活观测窗</span></b>",
                        "<b>麦麦生活圈<span>管理层观测台</span></b>")
    html = html.replace("<small>MAIMAI · LIVE OBSERVATORY</small>",
                        "<small>MAIMAI DAILY · ADMIN OBSERVATORY</small>")
    html = html.replace('<span class="live"><i></i>LIVE</span>',
                        '<span class="live"><i></i>ADMIN</span>')
    html = html.replace('<a class="backlink" href="/">← 碳酸月球</a>',
                        '<a class="backlink" href="https://tsyq.jinzuan.work/">← 碳酸月球</a>')
    html = html.replace("只读观察层 · 不收录、不写入 · 数值每 4 秒自动更新（不刷新整页） ·",
                        "管理层观测台 · 需要管理密钥 · 只读 · 数值每 4 秒自动更新（不刷新整页） ·")
    marker = "  var busy=false;\n"
    gate = ("  var token=sessionStorage.getItem('lifeAdminToken')||'';\n"
            "  if(!token){token=prompt('请输入管理密钥')||'';"
            "if(token)sessionStorage.setItem('lifeAdminToken',token);}\n")
    assert marker in html
    html = html.replace(marker, gate + marker, 1)
    old = ("    if(busy)return;busy=true;\n    try{\n"
           "      var r=await fetch('/api/observer/snapshot',{cache:'no-store'});\n")
    new = ("    if(busy||!token)return;busy=true;\n    try{\n"
           "      var r=await fetch('/api/snapshot',{cache:'no-store',"
           "headers:{'Authorization':'Bearer '+token}});\n")
    assert old in html
    html = html.replace(old, new, 1)
    html = html.replace("      if(!r.ok)throw Error('HTTP '+r.status);",
                        "      if(!r.ok){if(r.status===401)sessionStorage.removeItem('lifeAdminToken');"
                        "throw Error('HTTP '+r.status);}", 1)
    html = html.replace("</main>", persona_fit_panel() + "</main>", 1)
    html = html.replace("</body></html>", persona_fit_script() + "</body></html>", 1)
    return html


ADMIN_DASHBOARD_HTML = admin_dashboard_html()
