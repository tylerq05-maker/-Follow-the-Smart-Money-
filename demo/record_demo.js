// Narrated demo of the Follow the Smart Money? site: captions, highlight boxes, arrows, cursor.
// PREVIEW=1 -> one screenshot per scene; otherwise CDP screencast frames -> mp4.
const { chromium } = require('playwright');
const fs = require('fs');
const PREVIEW = !!process.env.PREVIEW;
const ONLY = process.env.ONLY ? process.env.ONLY.split(',').map(Number) : null;
const BASE = 'http://localhost:8765/index.html';
const OUT = '/tmp/claude-0/video';

const OVERLAY = `
(() => {
  if (document.getElementById('ov-root')) return;
  const css = document.createElement('style');
  css.textContent = \`
  #ov-root{position:fixed;inset:0;pointer-events:none;z-index:2147483000;font-family:Inter,ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif}
  #ov-dim{position:fixed;border-radius:12px;box-shadow:0 0 0 4000px rgba(4,6,10,.0);transition:all .7s cubic-bezier(.2,.8,.2,1);opacity:0}
  #ov-dim.on{opacity:1;box-shadow:0 0 0 4000px rgba(4,6,10,.55)}
  #ov-box{position:fixed;border:3px solid #e2b34a;border-radius:12px;box-shadow:0 0 0 1px rgba(0,0,0,.5),0 0 28px rgba(226,179,74,.55),inset 0 0 18px rgba(226,179,74,.12);transition:all .7s cubic-bezier(.2,.8,.2,1);opacity:0}
  #ov-box.on{opacity:1;animation:ovpulse 2.2s ease-in-out infinite .8s}
  @keyframes ovpulse{0%,100%{box-shadow:0 0 0 1px rgba(0,0,0,.5),0 0 22px rgba(226,179,74,.45)}50%{box-shadow:0 0 0 1px rgba(0,0,0,.5),0 0 40px rgba(226,179,74,.85)}}
  #ov-svg{position:fixed;inset:0;width:100vw;height:100vh;overflow:visible}
  #ov-svg path.ln{fill:none;stroke:#e2b34a;stroke-width:6;stroke-linecap:round;filter:drop-shadow(0 2px 6px rgba(0,0,0,.7))}
  #ov-svg path.hd{fill:#e2b34a;filter:drop-shadow(0 2px 6px rgba(0,0,0,.7))}
  #ov-label{position:fixed;background:#e2b34a;color:#14110a;font-weight:800;font-size:25px;letter-spacing:.01em;padding:10px 18px;border-radius:10px;box-shadow:0 10px 30px rgba(0,0,0,.6);opacity:0;transform:scale(.85);transition:opacity .35s,transform .35s;white-space:nowrap}
  #ov-label.on{opacity:1;transform:scale(1)}
  #ov-cap{position:fixed;left:50%;width:min(1380px,86vw);transform:translate(-50%,24px);opacity:0;transition:opacity .45s,transform .45s;background:linear-gradient(180deg,rgba(17,20,27,.97),rgba(11,13,18,.97));border:1px solid rgba(226,179,74,.45);border-left:8px solid #e2b34a;border-radius:16px;padding:22px 34px 26px;box-shadow:0 24px 70px rgba(0,0,0,.75)}
  #ov-cap.on{opacity:1;transform:translate(-50%,0)}
  #ov-cap .k{font-size:17px;font-weight:800;letter-spacing:.16em;color:#e2b34a;text-transform:uppercase;margin-bottom:8px;display:flex;justify-content:space-between}
  #ov-cap .k span:last-child{color:#8b93a3;letter-spacing:.08em}
  #ov-cap .t{font-size:33px;line-height:1.34;color:#f3f5f8;font-weight:500}
  #ov-cap .t b{color:#ffd77a;font-weight:700}
  #ov-card{position:fixed;inset:0;display:flex;align-items:center;justify-content:center;opacity:0;transition:opacity .6s;background:radial-gradient(1200px 700px at 30% 20%,rgba(226,179,74,.14),transparent 60%),radial-gradient(900px 600px at 80% 90%,rgba(66,133,180,.12),transparent 60%),#07090d}
  #ov-card.on{opacity:1}
  #ov-card .w{max-width:1400px;padding:0 80px}
  #ov-card .eb{font-size:22px;font-weight:800;letter-spacing:.22em;color:#e2b34a;text-transform:uppercase;margin-bottom:22px}
  #ov-card h1{font-size:84px;line-height:1.05;color:#fff;margin:0 0 26px;font-weight:800;letter-spacing:-.02em}
  #ov-card h1 em{font-style:normal;color:#e2b34a}
  #ov-card p{font-size:36px;line-height:1.4;color:#c9cfda;margin:0}
  #ov-card ol{margin:30px 0 0;padding:0;list-style:none;counter-reset:s}
  #ov-card li{font-size:36px;color:#e9edf3;margin:0 0 20px;display:flex;gap:24px;align-items:baseline;opacity:0;transform:translateY(14px);transition:all .5s}
  #ov-card li.on{opacity:1;transform:none}
  #ov-card li:before{counter-increment:s;content:counter(s);min-width:58px;height:58px;border-radius:50%;background:#e2b34a;color:#14110a;font-weight:800;font-size:30px;display:inline-flex;align-items:center;justify-content:center;flex:none}
  #ov-card .ft{margin-top:44px;font-size:24px;color:#8b93a3}
  #ov-cur{position:fixed;width:30px;height:30px;left:-60px;top:-60px;transition:left .9s cubic-bezier(.4,0,.2,1),top .9s cubic-bezier(.4,0,.2,1);z-index:3}
  #ov-cur svg{filter:drop-shadow(0 3px 5px rgba(0,0,0,.7))}
  #ov-rip{position:fixed;width:16px;height:16px;border-radius:50%;border:3px solid #e2b34a;opacity:0}
  #ov-rip.go{animation:rip .6s ease-out}
  @keyframes rip{0%{opacity:1;transform:translate(-50%,-50%) scale(.5)}100%{opacity:0;transform:translate(-50%,-50%) scale(4)}}
  #ov-prog{position:fixed;left:0;bottom:0;height:5px;background:#e2b34a;transition:width .6s}
  \`;
  document.head.appendChild(css);
  const r = document.createElement('div'); r.id = 'ov-root';
  r.innerHTML = '<div id="ov-dim"></div><div id="ov-box"></div><svg id="ov-svg"></svg><div id="ov-label"></div><div id="ov-cap"><div class="k"><span></span><span></span></div><div class="t"></div></div><div id="ov-card"></div><div id="ov-rip"></div><div id="ov-cur"><svg width="30" height="34" viewBox="0 0 30 34"><path d="M2 2 L2 28 L9 21 L14 32 L19 30 L14 19 L24 19 Z" fill="#fff" stroke="#111" stroke-width="2" stroke-linejoin="round"/></svg></div><div id="ov-prog"></div>';
  document.body.appendChild(r);
  const $ = id => document.getElementById(id);
  const norm = s => (s||'').replace(/\\s+/g,' ').trim().toLowerCase();
  window.__find = (text, up = 0, nth = 0) => {
    const q = norm(text); let hits = [];
    for (const e of document.querySelectorAll('body *')) {
      if (e.closest('#ov-root') || e.tagName === 'SCRIPT' || e.tagName === 'STYLE') continue;
      if (!norm(e.textContent).includes(q)) continue;
      if ([...e.children].some(c => norm(c.textContent).includes(q))) continue;
      const rc = e.getBoundingClientRect(); if (rc.width && rc.height) hits.push(e);
    }
    let el = hits[nth] || null;
    for (let i = 0; i < up && el; i++) el = el.parentElement;
    return el;
  };
  window.__rectDoc = (text, up, nth, minH) => { let e = __find(text, up, nth); while (e && minH && e.getBoundingClientRect().height < minH) e = e.parentElement; if (!e) return null; const r = e.getBoundingClientRect(); return {x:r.left, y:r.top + scrollY, w:r.width, h:r.height}; };
  window.__scrollTo = (y, ms = 1100) => new Promise(res => {
    const y0 = scrollY, max = document.documentElement.scrollHeight - innerHeight; y = Math.max(0, Math.min(max, y));
    const t0 = performance.now();
    const step = t => { const k = Math.min(1, (t - t0) / ms); const e = k < .5 ? 4*k*k*k : 1 - Math.pow(-2*k + 2, 3) / 2; scrollTo(0, y0 + (y - y0) * e); k < 1 ? requestAnimationFrame(step) : res(); };
    requestAnimationFrame(step);
  });
  window.__clear = () => { for (const id of ['ov-box','ov-dim','ov-label','ov-cap']) $(id).classList.remove('on'); $('ov-svg').innerHTML=''; };
  window.__box = (r, pad = 10, dim = true) => {
    const s = {left:(r.x-pad)+'px', top:(r.y-scrollY-pad)+'px', width:(r.w+2*pad)+'px', height:(r.h+2*pad)+'px'};
    Object.assign($('ov-box').style, s); Object.assign($('ov-dim').style, s);
    $('ov-box').classList.add('on'); if (dim) $('ov-dim').classList.add('on'); else $('ov-dim').classList.remove('on');
  };
  window.__arrow = (r, label, side, pad = 10) => {
    // r in doc coords; arrow from a label placed to one side, curving into the box edge
    const bx = r.x - pad, by = r.y - scrollY - pad, bw = r.w + 2*pad, bh = r.h + 2*pad;
    const L = $('ov-label'); L.textContent = label; L.style.left = '-9999px'; L.classList.add('on');
    const lw = L.offsetWidth, lh = L.offsetHeight, W = innerWidth, H = innerHeight;
    let tx, ty, lx, ly;
    if (side === 'right') { tx = bx + bw + 8; ty = by + bh/2; lx = Math.min(W - lw - 30, tx + 170); ly = ty - 150; }
    else if (side === 'left') { tx = bx - 8; ty = by + bh/2; lx = Math.max(250, tx - 170 - lw); ly = ty - 150; }
    else if (side === 'below') { tx = bx + bw*0.5; ty = by + bh + 8; lx = Math.max(250, Math.min(W - lw - 30, tx + 120)); ly = ty + 130; }
    else { tx = bx + bw*0.5; ty = by - 8; lx = Math.max(250, Math.min(W - lw - 30, tx + 120)); ly = ty - 130 - lh; }
    ly = Math.max(20, Math.min(H - lh - 20, ly));
    L.style.left = lx + 'px'; L.style.top = ly + 'px';
    const sx = lx + (side === 'left' ? lw : side === 'right' ? 0 : lw * 0.15), sy = ly + (side === 'below' ? 0 : side === 'above' ? lh : lh/2);
    const cx = (sx + tx)/2 + (side==='left'||side==='right' ? 0 : -60), cy = (sy + ty)/2 + (side==='left'||side==='right' ? -60 : 0);
    const ang = Math.atan2(ty - cy, tx - cx), a1 = ang + 2.6, a2 = ang - 2.6, hl = 26;
    const hd = 'M'+tx+' '+ty+' L'+(tx+hl*Math.cos(a1))+' '+(ty+hl*Math.sin(a1))+' L'+(tx+hl*Math.cos(a2))+' '+(ty+hl*Math.sin(a2))+' Z';
    const ex = tx - 14*Math.cos(ang), ey = ty - 14*Math.sin(ang);
    $('ov-svg').innerHTML = '<path class="ln" d="M'+sx+' '+sy+' Q'+cx+' '+cy+' '+ex+' '+ey+'"/><path class="hd" d="'+hd+'" style="opacity:0"/>';
    const p = $('ov-svg').querySelector('.ln'), len = p.getTotalLength();
    p.style.strokeDasharray = len; p.style.strokeDashoffset = len; p.getBoundingClientRect();
    p.style.transition = 'stroke-dashoffset .7s ease-out'; p.style.strokeDashoffset = 0;
    setTimeout(() => { const h = $('ov-svg').querySelector('.hd'); if (h) { h.style.transition='opacity .2s'; h.style.opacity = 1; } }, 650);
    return {top: Math.min(by, ly), bottom: Math.max(by + bh, ly + lh)};
  };
  window.__cap = (kicker, step, html, where) => {
    const c = $('ov-cap'); c.querySelector('.k span').textContent = kicker; c.querySelector('.k span:last-child').textContent = step;
    c.querySelector('.t').innerHTML = html;
    c.style.top = c.style.bottom = 'auto';
    if (where === 'top') c.style.top = '28px'; else c.style.bottom = '34px';
    c.classList.add('on');
  };
  window.__card = (html) => { const c = $('ov-card'); if (html === null) { c.classList.remove('on'); return; } c.innerHTML = '<div class="w">'+html+'</div>'; c.classList.add('on'); };
  window.__cardItems = (i) => { const li = document.querySelectorAll('#ov-card li'); if (li[i]) li[i].classList.add('on'); };
  window.__cursor = (x, y) => { const c = $('ov-cur'); c.style.left = x + 'px'; c.style.top = y + 'px'; };
  window.__click = (x, y) => { const r = $('ov-rip'); r.style.left = x+'px'; r.style.top = y+'px'; r.classList.remove('go'); r.getBoundingClientRect(); r.classList.add('go'); };
  window.__prog = (f) => { $('ov-prog').style.width = (f*100)+'%'; };
})();
`;

// ----------------------------------------------------------------- scenes
const T = (k, s) => ({ kicker: k, step: s });
const scenes = [
  { card: `<div class="eb">Research platform · demo walkthrough</div><h1>Follow the <em>Smart Money?</em></h1><p>Does copying corporate insiders, hedge funds, members of Congress or the online crowd actually beat the market?</p><div class="ft">Real SEC, Congress, Reddit and Wikipedia data · tested on look-ahead-free terms</div>`, hold: 7 },
  { nav: 'Executive Overview', y: 0, target: ['Does following the smart money generate alpha?', 0], side: 'below', label: 'The research question',
    ...T('What we built', '1 / 6'), text: 'A research website that tests one question: <b>if you copy what “smart money” does, do you beat the market?</b> Every number on it is computed from real public data.' },
  { target: ['Insider trades analysed', 1], side: 'below', label: '2.16 million real trades',
    ...T('What we built', '1 / 6'), text: 'It is built on <b>2.16 million insider trades</b> from official SEC filings (2009–2026), plus hedge-fund 13F reports, House trades from Congress, Reddit posts and Wikipedia page views.' },
  { card: `<div class="eb">2 / 6 · The problem</div><h1>Everyone sells the tip.<br><em>Nobody tests it fairly.</em></h1><p>“The CEO is buying — so should you.” “Copy Buffett’s fund.” “Congress beats the market.” Apps and newsletters sell these ideas to millions of investors. We built a tool that puts them through a fair test.</p>`, hold: 9 },
  { scrollText: ['The bottom line', 0], offset: 40, target: ['Ideas tested', 2], side: 'below', label: '30 ideas tested · 0 survive', pad: 12,
    ...T('The answer up front', '2 / 6'), text: 'The bottom line: <b>30 copy-the-smart-money ideas tested — none beats similar stocks</b> once you account for trading costs and for the luck of testing so many ideas.', capAt: 'bottom' },
  { card: `<div class="eb">3 / 6 · How it works</div><h1>Four steps for every signal</h1><ol><li>Collect official data: SEC Form 4 &amp; 13F, House trade reports, Reddit, Wikipedia</li><li>Turn it into signals — e.g. “3 executives bought in the same week”</li><li>Date each signal on the day the public could first see it</li><li>Compare with similar stocks, subtract costs, correct for luck</li></ol>`, hold: 11, items: 4 },
  { nav: 'Methodology & Validation', scrollText: ['Disclosure timing', 0], offset: 40, target: ['Trade date', 2], side: 'below', label: 'The look-ahead firewall', pad: 8,
    ...T('How it works · step 3', '3 / 6'), text: '<b>No peeking at the future.</b> A trade isn’t public until it is filed. Each signal is dated on its public filing date, and we only “buy” at the <b>next trading day’s close</b>.' },
  { target: ['Accepted after the 4pm close', 1], side: 'left', label: 'Why it matters',
    ...T('How it works · step 3', '3 / 6'), text: '<b>79% of insider filings arrive after the 4pm close.</b> Buying at that day’s close would trade on news that didn’t exist yet — a fake +1.24% head start we refuse to count.' },
  { scrollText: ['Transaction quality funnel', 0], offset: 40, target: ['Open-market purchases (code P)', 1, 0, 300], side: 'right', label: 'Only real decisions count', pad: 8,
    ...T('How it works · step 2', '3 / 6'), text: 'Not every filing is a signal. <b>Stock given as pay, option exercises, gifts, tax withholding and pre-scheduled 10b5-1 trades are filtered out</b> — only open-market buying and selling remain.', capAt: 'bottom' },
  { nav: 'Insider Activity', scrollText: ['Signal scoreboard', 0], offset: 40, target: ['Signal scoreboard', 1], side: 'right', label: '12 insider signals', pad: 6, boxSection: true, clip: 470,
    ...T('Source 1 · corporate insiders', '3 / 6'), text: 'Insiders: each signal — cluster buying, CEO purchases, $1M+ buys, big CEO/CFO sales — with its average return in the <b>60 trading days after it became public</b>.', capAt: 'bottom' },
  { nav: 'Institutional Holdings', scrollText: ["The disclosure lag is the strategy", 0], offset: 40, target: ["The disclosure lag is the strategy", 1], side: 'right', label: 'Up to 45 days late', pad: 6, boxSection: true,
    ...T('Source 2 · hedge funds (13F)', '3 / 6'), text: 'Hedge funds report holdings <b>up to 45 days after the quarter ends</b>. We never pretend to know when a fund traded — only when its report went public. The lag is the strategy’s biggest cost.', capAt: 'top' },
  { nav: 'Congress', y: 0, target: ['42,346', 1], side: 'below', label: '42,346 House trades',
    ...T('Source 3 · members of Congress', '3 / 6'), text: 'Congress: <b>42,346 stock trades</b> from STOCK Act reports, dated on the filing date. 2,471 scanned paper filings were skipped — and counted, not hidden.' },
  { nav: 'Crowd Attention', scrollText: ['Reddit · per-ticker mentions', 0], offset: 40, target: ['Coverage and rules', 1], side: 'left', label: '192,247 Reddit mentions', pad: 8,
    ...T('Source 4 · the online crowd', '3 / 6'), text: 'Reddit: 192,247 stock mentions (2012–2020). “$TSLA” counts; tickers that are ordinary words — <b>IT, ALL, CAT</b> — only count if the company’s name is in the same post.' },
  { card: `<div class="eb">4 / 6 · How AI was used</div><h1>AI reads the mood.<br><em>Code does the math.</em></h1><p>A machine-learning text model reads posts and judges bullish vs bearish. A chatbot answers questions from the result files. <b style="color:#ffd77a">No result number ever comes from AI</b> — every statistic is computed by ordinary, repeatable code.</p>`, hold: 9 },
  { scrollText: ['Crowd sentiment model', 0], offset: 30, target: ['How it was tested.', 1], side: 'below', label: 'Graded on posts it never saw', pad: 6,
    ...T('How AI was used', '4 / 6'), text: 'The model learned from <b>4,626 posts that their own authors tagged Bullish or Bearish</b>, then was graded only on the newest posts — ones it had never seen.' },
  { target: ['Trained model', 1, 0], side: 'below', label: '70.9% accurate', pad: 4,
    ...T('How AI was used', '4 / 6'), text: 'It beats both simple baselines — always guessing “bullish” and a slang word list — on the fair score that weighs bullish and bearish posts equally (0.65 vs 0.41 and 0.57).' },
  { scrollText: ['Where it goes wrong', 0], offset: 60, target: ['Where it goes wrong', 1], side: 'right', label: 'Honest about mistakes', pad: 6, clip: 360,
    ...T('How AI was used', '4 / 6'), text: 'We also show where it fails: <b>sarcasm</b> like “$MSTR we loves our great leaders” (tagged bearish) fools it. Weaknesses are shown, not hidden.' },
  { nav: 'Who Moves First?', y: 0, target: ['Around insider cluster buying', 3], side: 'right', label: '−22% before they buy', pad: 4,
    ...T('Who moves first?', '5 / 6'), text: 'Who moves first? Insiders cluster-buy <b>after a 22% slide</b>; the crowd’s attention spikes <b>after</b> prices move. Attention follows prices — it doesn’t predict them.', capAt: 'bottom' },
  { card: `<div class="eb">The fair test</div><h1>Compare like with like.<br><em>Then correct for luck.</em></h1><p>Insiders buy small, beaten-down stocks. Those behave differently anyway. So each stock is compared with ~14 stocks of the same <b style="color:#ffd77a">size, value and momentum</b> — and the bar is raised for testing 30 ideas at once.</p>`, hold: 10 },
  { nav: 'Performance Scoreboard', y: 0, target: ['Benchmark bias check', 1], side: 'below', label: 'Benchmark is fair', pad: 6,
    ...T('How we know it’s valid', '5 / 6'), text: 'First we tested the benchmark itself: <b>20,000 random stock-months average −0.08%</b> against their peers (t = −0.48). Essentially zero — exactly what a fair comparison should give.' },
  { target: ['CEO / CFO discretionary sale >= $1M', 2, 0], side: 'below', label: '−0.78% → only −0.22%', pad: 4, scrollEl: true,
    ...T('The fair test in action', '5 / 6'), text: 'Example: big CEO/CFO sales look bearish against the S&P 500 (<b>−0.78%</b>, t = −2.26). Against similar stocks it shrinks to <b>−0.22%</b> (t = −1.18). The kind of stock explained it, not the sale.', capAt: 'top' },
  { scrollY: 0, target: ['Weak: likely luck', 0], side: 'right', label: 'Best result: “likely luck”', pad: 6,
    ...T('The verdict', '5 / 6'), text: 'After the luck correction across 30 ideas, the very best result is <b>“weak: likely luck”</b>. Zero ideas show a robust edge after trading costs. That is the research finding.' },
  { card: `<div class="eb">5 / 6 · How we know it’s valid</div><h1>Six independent checks</h1><ol><li>Our data matches re-read SEC filings on 99.88% of fields</li><li>Known real cases come out right (Dimon, Berkshire, GameStop)</li><li>Placebo: same stocks on random dates</li><li>Checked again on later, unseen years (2019+)</li><li>Vanished companies tested best- and worst-case</li><li>87 automated tests</li></ol>`, hold: 13, items: 6 },
  { nav: 'Methodology & Validation', scrollText: ['Independent re-parse of original filings', 0], offset: 40, target: ['Field agreement', 1], side: 'below', label: '99.88% agreement', pad: 6,
    ...T('How we know it’s valid', '5 / 6'), text: 'Independent check: re-reading a random sample of original SEC filings from scratch <b>agrees with our database on 99.88% of 816 fields</b>.' },
  { scrollText: ['Automated tests', 0], offset: 30, target: ['Automated tests', 1], side: 'right', label: 'All passing', pad: 6, boxSection: true, clip: 470,
    ...T('How we know it’s valid', '5 / 6'), text: '<b>87 automated tests</b> check the code on every change — including real cases such as Jamie Dimon’s $26.6M JPMorgan purchase in 2016 and Berkshire Hathaway’s Apple stake.', capAt: 'bottom' },
  { scrollText: ['Identity verification & survivorship', 0], offset: 30, target: ['Identity verification & survivorship', 1], side: 'right', label: 'Best & worst case', pad: 6, boxSection: true, clip: 520,
    ...T('How we know it’s valid', '5 / 6'), text: '<b>Survivorship:</b> a third of insider buys are in companies that later vanished (bought out or bankrupt). Results are rerun assuming the best and worst outcomes for them.', capAt: 'bottom' },
  { scrollText: ['Known limitations', 0], offset: 30, target: ['Known limitations', 1], side: 'right', label: 'Limits stated openly', pad: 6, boxSection: true, clip: 360,
    ...T('How we know it’s valid', '5 / 6'), text: 'And we state our limits openly: Reddit ends in 2020, the Senate site blocked us, 13F reports hide when funds traded, and some small samples are too small to judge.', capAt: 'bottom' },
  { hash: '#/radar/GME', y: 0, target: ['Three groups · current read', 1], side: 'below', label: 'Any company, one page', pad: 6, boxSection: true, clip: 300,
    ...T('Try it yourself', '6 / 6'), text: 'Look up any company — here, <b>GameStop</b> — to see what insiders, hedge funds and the crowd are doing side by side, with every signal’s history.' },
  { card: `<div class="eb">6 / 6 · Why it matters</div><h1>Most “smart money” tips<br><em>fail a fair test.</em></h1><p>Millions of people act on these tips. Copying insiders, hedge funds or Congress doesn’t beat similar stocks, and online buzz follows prices rather than leading them. The lasting value is the method: date information when it became public, compare fairly, and correct for luck.</p><div class="ft">Follow the Smart Money? · code: github.com/tylerq05-maker/-Follow-the-Smart-Money-</div>`, hold: 12 },
];

const sleep = ms => new Promise(r => setTimeout(r, ms));
const readSecs = s => Math.max(6.5, s.replace(/<[^>]+>/g, '').length / 15 + 2.5);

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1920, height: 1080 }, deviceScaleFactor: 1 });
  await page.goto(BASE + '#/'); await page.waitForTimeout(2500);
  await page.addStyleTag({ content: 'html{scroll-behavior:auto!important} ::-webkit-scrollbar{display:none}' });
  await page.evaluate(OVERLAY);
  let client, frames = [];
  if (!PREVIEW) {
    fs.rmSync(OUT + '/frames', { recursive: true, force: true }); fs.mkdirSync(OUT + '/frames');
    client = await page.context().newCDPSession(page);
    client.on('Page.screencastFrame', f => {
      const fn = `${OUT}/frames/${String(frames.length).padStart(6, '0')}.jpg`;
      fs.writeFileSync(fn, Buffer.from(f.data, 'base64')); frames.push({ fn, ts: f.metadata.timestamp });
      client.send('Page.screencastFrameAck', { sessionId: f.sessionId }).catch(() => {});
    });
    await client.send('Page.startScreencast', { format: 'jpeg', quality: 94, maxWidth: 1920, maxHeight: 1080, everyNthFrame: 1 });
    await page.evaluate(() => __card('<div></div>'));
    await sleep(400);
  }
  for (let i = 0; i < scenes.length; i++) {
    const s = scenes[i];
    if (ONLY && !ONLY.includes(i)) continue;
    await page.evaluate(f => __prog(f), i / (scenes.length - 1));
    if (s.card) {
      await page.evaluate(() => __clear());
      await page.evaluate(h => __card(h), s.card);
      if (PREVIEW) { for (let k = 0; k < (s.items || 0); k++) await page.evaluate(k => __cardItems(k), k); await sleep(700); await page.screenshot({ path: `${OUT}/p${String(i).padStart(2,'0')}.png` }); continue; }
      await sleep(900);
      for (let k = 0; k < (s.items || 0); k++) { await page.evaluate(k => __cardItems(k), k); await sleep(1500); }
      await sleep((s.hold - 0.9 - 1.5 * (s.items || 0)) * 1000);
      continue;
    }
    await page.evaluate(() => __clear());
    // navigation
    if (s.nav) {
      const cur = await page.evaluate(() => location.hash);
      const pos = await page.evaluate(t => { const a = [...document.querySelectorAll('a')].find(a => a.textContent.trim().startsWith(t)); const r = a.getBoundingClientRect(); return { x: r.left + 40, y: r.top + r.height / 2, href: a.getAttribute('href') }; }, s.nav);
      const cardOn = await page.evaluate(() => document.getElementById('ov-card').classList.contains('on'));
      if (cardOn) { await page.evaluate(() => __card(null)); await sleep(PREVIEW ? 50 : 500); }
      if (!pos.href || !cur.endsWith(pos.href.replace(/^#/, ''))) {
        await page.evaluate(p => __cursor(p.x, p.y), pos); await sleep(PREVIEW ? 50 : 1000);
        await page.evaluate(p => __click(p.x, p.y), pos);
        await page.evaluate(t => [...document.querySelectorAll('a')].find(a => a.textContent.trim().startsWith(t)).click(), s.nav);
        await sleep(PREVIEW ? 1500 : 1400);
        await page.evaluate(() => window.scrollTo(0, 0));
        await page.evaluate(() => __cursor(-60, -60));
      }
    } else if (s.hash) {
      await page.evaluate(() => __card(null)); await sleep(PREVIEW ? 50 : 500);
      await page.evaluate(h => { location.hash = h; }, s.hash); await sleep(2200); await page.evaluate(() => window.scrollTo(0, 0));
    } else {
      const cardOn = await page.evaluate(() => document.getElementById('ov-card').classList.contains('on'));
      if (cardOn) { await page.evaluate(() => __card(null)); await sleep(PREVIEW ? 50 : 600); }
    }
    // scrolling
    let y = null;
    if (s.scrollText) { const r = await page.evaluate(a => __rectDoc(...a), s.scrollText); if (!r) throw new Error('scroll target missing: ' + s.scrollText); y = r.y - (s.offset || 40); }
    else if (s.scrollY !== undefined) y = s.scrollY;
    else if (s.y !== undefined) y = s.y;
    else if (s.scrollEl) { const r = await page.evaluate(a => __rectDoc(...a), s.target); y = r.y - 330; }
    if (y !== null) await page.evaluate(([y, ms]) => __scrollTo(y, ms), [y, PREVIEW ? 1 : 1300]);
    await sleep(PREVIEW ? 300 : 500);
    // highlight
    let r = await page.evaluate(a => __rectDoc(...a), s.target);
    if (!r) throw new Error(`scene ${i}: target missing ${s.target}`);
    if (s.clip) r.h = Math.min(r.h, s.clip);
    const vis = await page.evaluate(() => ({ sy: scrollY, H: innerHeight }));
    r.h = Math.min(r.h, vis.sy + vis.H - r.y - 20);
    await page.evaluate(([r, p]) => __box(r, p), [r, s.pad ?? 10]);
    await sleep(PREVIEW ? 750 : 750);
    const ext = await page.evaluate(([r, l, sd, p]) => __arrow(r, l, sd, p), [r, s.label, s.side, s.pad ?? 10]);
    await sleep(PREVIEW ? 800 : 700);
    const where = s.capAt || (ext.bottom > 1080 - 260 ? 'top' : 'bottom');
    await page.evaluate(([k, st, t, w]) => __cap(k, st, t, w), [s.kicker, s.step, s.text, where]);
    if (PREVIEW) { await sleep(600); await page.screenshot({ path: `${OUT}/p${String(i).padStart(2,'0')}.png` }); continue; }
    await sleep(readSecs(s.text) * 1000);
  }
  if (!PREVIEW) {
    await sleep(1500);
    await client.send('Page.stopScreencast');
    await sleep(300);
    let list = '';
    for (let k = 0; k < frames.length; k++) {
      const d = k + 1 < frames.length ? frames[k + 1].ts - frames[k].ts : 2;
      list += `file '${frames[k].fn}'\nduration ${Math.max(0.001, d).toFixed(4)}\n`;
    }
    list += `file '${frames[frames.length - 1].fn}'\n`;
    fs.writeFileSync(OUT + '/frames.txt', list);
    console.log('frames', frames.length, 'seconds', (frames[frames.length - 1].ts - frames[0].ts).toFixed(1));
  }
  await browser.close();
})().catch(e => { console.error(e); process.exit(1); });
