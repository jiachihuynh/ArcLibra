/* Injected into every chapter. Layout comes from the user stylesheet; this file
   only handles paging, positions and input. Hash forms understood by go():
   #@0.42 (fraction)  #@end  #@find=<k>:<query>  #anchor */
(function () {
  if (window.top !== window || !/^(arc:|http:\/\/b\d+\.arc\.invalid\/)/.test(location.href)) return;
  let root = document.documentElement;                    // still null here in WebView2
  const edge = window.chrome && window.chrome.webview;      // WebView2 on Windows, else WebKitGTK
  const post = m => (edge || window.webkit.messageHandlers.arc).postMessage(JSON.stringify(m));
  const cssVar = n => getComputedStyle(root).getPropertyValue(n).trim();
  let paged = true, page = 0, frac = 0, ready = false, touched = false, wanted = '';

  const body = () => document.body;
  const pages = () => Math.max(1, Math.ceil((body().scrollWidth - 8) / innerWidth));
  const maxScroll = () => Math.max(0, root.scrollHeight - innerHeight);

  function show(p) {
    page = Math.min(Math.max(0, p), pages() - 1);
    body().style.setProperty('transform', page ? `translateX(${-page * innerWidth}px)` : 'none', 'important');
    root.scrollLeft = root.scrollTop = 0;
  }
  function setFrac(f) {
    if (paged) show(Math.floor(f * pages() + 1e-4));
    else scrollTo(0, f * root.scrollHeight);
  }
  function report() {
    let end;
    if (paged) { const n = pages(); frac = page / n; end = (page + 1) / n; }
    else { const h = Math.max(1, root.scrollHeight); frac = scrollY / h; end = Math.min(1, (scrollY + innerHeight) / h); }
    post({ type: 'pos', host: location.host.split('.')[0], path: location.pathname, frac, end, page: page + 1, pages: paged ? pages() : 0 });
  }
  function reveal(rect) {
    if (paged) show(Math.floor((rect.left + 1 + page * innerWidth) / innerWidth));
    else scrollTo(0, Math.max(0, rect.top + scrollY - innerHeight * 0.12));
  }
  /* Empty anchors sit at the end of the previous page when a heading starts a new
     one, so aim at the first visible content at or after the anchor. */
  function rectOf(el) {
    const w = document.createTreeWalker(body(), NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT);
    w.currentNode = el;
    for (let n = el, i = 0; n && i < 40; n = w.nextNode(), i++) {
      let r;
      if (n.nodeType === 3 && n.data.trim()) { const g = document.createRange(); g.selectNodeContents(n); r = g.getClientRects()[0]; }
      else if (/^(img|svg|hr)$/i.test(n.nodeName)) r = n.getBoundingClientRect();
      if (r && r.height) return r;
    }
    return el.getClientRects()[0] || el.getBoundingClientRect();
  }
  function find(k, query) {
    const walker = document.createTreeWalker(body(), NodeFilter.SHOW_TEXT,
      n => /^(SCRIPT|STYLE)$/i.test(n.parentNode.nodeName) ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT);
    const nodes = [], starts = []; let text = '';
    while (walker.nextNode()) { nodes.push(walker.currentNode); starts.push(text.length); text += walker.currentNode.data; }
    const low = c => { const l = c.toLowerCase(); return l.length === c.length ? l : c; };
    const strip = c => c === 'đ' || c === 'Đ' ? 'd' : low(c.normalize('NFD')[0]);
    const q = Array.from(query.normalize('NFC'), low).join('');
    const plain = Array.from(q, strip).join('') === q;
    const hay = text.replace(/[^\x00-\x7f]/g, plain ? strip : low).replace(/[A-Z]/g, c => c.toLowerCase());
    let at = -1;
    for (let i = 0; i <= k; i++) { const n = hay.indexOf(q, at + (at < 0 ? 1 : q.length)); if (n < 0) break; at = n; }
    if (at < 0) return false;
    const locate = o => { let i = starts.length - 1; while (i && starts[i] > o) i--; return [nodes[i], o - starts[i]]; };
    const r = document.createRange(), [a, ao] = locate(at), [b, bo] = locate(at + q.length - 1);
    r.setStart(a, ao); r.setEnd(b, bo + 1);
    reveal(r.getBoundingClientRect());
    const s = getSelection(); s.removeAllRanges(); s.addRange(r);
    return true;
  }
  function go(hash) { wanted = hash; aim(hash); report(); }
  function aim(hash) {
    const h = hash.replace(/^#/, '');
    if (!h) setFrac(0);
    else if (h === '@end') paged ? show(1e9) : scrollTo(0, maxScroll());
    else if (h.startsWith('@find=')) {
      const m = /^@find=(\d+):(.*)$/.exec(h);
      if (!find(+m[1], decodeURIComponent(m[2]))) setFrac(0);
    } else if (h[0] === '@') setFrac(parseFloat(h.slice(1)) || 0);
    else {
      let id = h; try { id = decodeURIComponent(h); } catch (e) { }
      const el = document.getElementById(id) || document.getElementsByName(id)[0];
      if (el) reveal(rectOf(el)); else setFrac(0);
    }
  }
  /* Late fonts, styles and images change the layout after the first paint. */
  let extent = 0, watch = 0;
  const measure = () => paged ? body().scrollWidth : root.scrollHeight;
  function settle() {
    const now = measure(), moved = Math.abs(now - extent) >= 2;
    if (!touched && /^#[^@]|^#@find/.test(wanted)) {   // text can reflow without changing the total
      const before = paged ? page : scrollY;
      aim(wanted);
      if (moved || before !== (paged ? page : scrollY)) { extent = now; report(); }
      return;
    }
    if (!moved) return;
    extent = now;
    if (touched) { setFrac(frac); report(); } else go(wanted);
  }
  function settleFor(ms) {
    clearInterval(watch);
    const until = Date.now() + ms;
    watch = setInterval(() => { settle(); if (Date.now() > until) clearInterval(watch); }, 120);
  }
  function relayout() {           // same place after a font, theme or size change
    const keep = frac;
    paged = cssVar('--arc-paged') !== '0';
    if (!paged) body().style.setProperty('transform', 'none', 'important');
    if (!touched) go(wanted); else { setFrac(keep); report(); }
    extent = measure(); settleFor(800);
  }
  function turn(dir) {
    touched = true;
    if (paged) {
      const p = page + dir;
      if (p < 0 || p >= pages()) return post({ type: dir > 0 ? 'next' : 'prev' });
      show(p);
    } else {
      if (dir > 0 ? scrollY >= maxScroll() - 2 : scrollY <= 1) return post({ type: dir > 0 ? 'next' : 'prev' });
      scrollBy({ top: dir * innerHeight * 0.9 });
    }
    report();
  }
  function line(dir) {
    if (paged) return turn(dir);
    touched = true;
    if (dir > 0 ? scrollY >= maxScroll() - 2 : scrollY <= 1) return turn(dir);
    scrollBy({ top: dir * 60 });
  }

  window.arc = { css(text) { document.querySelector('style[data-arc]').textContent = text; relayout(); },
    go: h => { touched = false; go(h); }, turn, line, relayout,
    snippet() {
      const r = document.caretRangeFromPoint(paged ? parseFloat(getComputedStyle(body()).paddingLeft) + 4 : innerWidth / 2, 70);
      if (!r) return '';
      return (r.startContainer.textContent || '').slice(r.startOffset).trim().replace(/\s+/g, ' ').slice(0, 90);
    } };

  function start() {
    if (ready || !body()) return;
    root = document.documentElement;
    ready = true;
    paged = cssVar('--arc-paged') !== '0';
    go(location.hash);
    extent = measure();
    const reveal = () => {
      if (root.classList.contains('arc-ready')) return;
      settle();
      root.classList.add('arc-ready');
      settleFor(2000);
    };
    // Embedded fonts reflow the page: wait briefly so the text does not jump.
    if (document.fonts.status === 'loading') { document.fonts.ready.then(reveal); setTimeout(reveal, 200); }
    else reveal();
  }
  document.addEventListener('DOMContentLoaded', start);
  addEventListener('load', () => { start(); settle(); settleFor(1500); });
  document.fonts.addEventListener('loadingdone', () => { if (ready) settle(); });
  addEventListener('hashchange', () => { touched = false; go(location.hash); });
  let resizing; addEventListener('resize', () => { clearTimeout(resizing); resizing = setTimeout(relayout, 60); });
  let scrolling; addEventListener('scroll', () => {
    if (paged) { root.scrollLeft = root.scrollTop = 0; return; }
    clearTimeout(scrolling); scrolling = setTimeout(report, 80);
  });

  addEventListener('mousedown', () => { touched = true; });
  if (edge) addEventListener('keydown', e => {   // WebView2 keeps the keyboard: hand shortcuts to the window
    if (e.ctrlKey && /^[ac]$/i.test(e.key) || /^(Control|Shift|Alt|Meta)$/.test(e.key)) return;
    e.preventDefault();
    post({ type: 'key', key: e.key, ctrl: e.ctrlKey, alt: e.altKey, shift: e.shiftKey });
  }, true);
  let acc = 0, lastWheel = 0, lastTurn = 0;
  addEventListener('wheel', e => {
    if (e.ctrlKey) { e.preventDefault(); post({ type: 'zoom', dir: e.deltaY < 0 ? 1 : -1 }); return; }
    const now = Date.now(), d = e.deltaY || e.deltaX, dir = d > 0 ? 1 : -1;
    if (now - lastWheel > 250 || Math.sign(acc) !== dir) acc = 0;
    lastWheel = now; touched = true;
    if (paged) {
      e.preventDefault(); acc += d;
      if (Math.abs(acc) >= 40 && now - lastTurn > 140) { acc = 0; lastTurn = now; turn(dir); }
    } else if (dir > 0 ? scrollY >= maxScroll() - 2 : scrollY <= 1) {
      acc += d;                    // deliberate overscroll moves to the next chapter
      if (Math.abs(acc) > 360 && now - lastTurn > 500) { acc = 0; lastTurn = now; post({ type: dir > 0 ? 'next' : 'prev' }); }
    }
  }, { passive: false });
  addEventListener('click', e => {
    if (e.target.closest && e.target.closest('a[href]')) {
      try { history.replaceState(null, '', '#@' + frac.toFixed(5)); } catch (err) { }   // so Back returns here
      return;
    }
    if (!paged || e.button || String(getSelection())) return;
    if (e.clientX < innerWidth * 0.22) turn(-1); else if (e.clientX > innerWidth * 0.78) turn(1);
  });
})();
