/**
 * Liquid Glass UI — No-Dispersion Optical Refraction Engine (Plan A)
 * 固定光學規格：scale 52 / 色散 0% / 倒角 36px（上限短邊 42%）/ 霧化 1.5px / 飽和 1.6
 * 僅在 Chromium 啟用 backdrop-filter:url(#id)，Safari / Firefox / iOS 自動退回 CSS 柔霧。
 */
export function attachOpticalGlass(options = {}) {
  const cfg = {
    selector: '[data-og]',
    scale: 52,
    bezel: 36,
    bezelMaxRatio: 0.42,
    blur: 1.5,
    saturate: 1.6,
    power: 2,
    debounceMs: 80,
    ...options,
  };

  const ua = navigator.userAgent;
  const supported =
    /(Chrome|Chromium)\//.test(ua) &&
    !/Firefox|FxiOS|CriOS/.test(ua) &&
    window.CSS &&
    CSS.supports('backdrop-filter', 'url(#a) blur(1px)');

  if (!supported) {
    document.documentElement.classList.add('lg-no-refract');
    return { supported: false, refresh: () => {} };
  }

  const NS = 'http://www.w3.org/2000/svg';
  let svg = document.getElementById('lg-og-defs');
  if (!svg) {
    svg = document.createElementNS(NS, 'svg');
    svg.id = 'lg-og-defs';
    svg.setAttribute('width', '0');
    svg.setAttribute('height', '0');
    svg.setAttribute('aria-hidden', 'true');
    svg.style.cssText = 'position:absolute;pointer-events:none';
    svg.appendChild(document.createElementNS(NS, 'defs'));
    document.body.prepend(svg);
  }
  const defs = svg.querySelector('defs');
  const cache = new Map();
  let uid = 0;

  const svgEl = (tag, attrs) => {
    const el = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, String(v));
    if (tag !== 'filter') el.setAttribute('color-interpolation-filters', 'sRGB');
    return el;
  };

  const buildDisplacementMap = (w, h, r, bezel, power) => {
    const canvas = document.createElement('canvas');
    canvas.width = w;
    canvas.height = h;
    const ctx = canvas.getContext('2d');
    const img = ctx.createImageData(w, h);
    const d = img.data;
    const hw = w / 2;
    const hh = h / 2;
    let i = 0;
    for (let y = 0; y < h; y++) {
      for (let x = 0; x < w; x++, i += 4) {
        const dx = x + 0.5 - hw;
        const dy = y + 0.5 - hh;
        const qx = Math.abs(dx) - (hw - r);
        const qy = Math.abs(dy) - (hh - r);
        const ax = Math.max(qx, 0);
        const ay = Math.max(qy, 0);
        const len = Math.hypot(ax, ay);
        const depth = r - len - Math.min(Math.max(qx, qy), 0);
        let nx = 0;
        let ny = 0;
        if (len > 0) {
          nx = (ax / len) * Math.sign(dx);
          ny = (ay / len) * Math.sign(dy);
        } else if (qx > qy) {
          nx = Math.sign(dx);
        } else {
          ny = Math.sign(dy);
        }
        let vx = 0;
        let vy = 0;
        if (depth < bezel) {
          const t = 1 - Math.max(depth, 0) / bezel;
          const m = Math.pow(t, power);
          vx = -nx * m;
          vy = -ny * m;
        }
        d[i] = 128 + 127 * vx;
        d[i + 1] = 128 + 127 * vy;
        d[i + 2] = 128;
        d[i + 3] = 255;
      }
    }
    ctx.putImageData(img, 0, 0);
    return canvas.toDataURL('image/png');
  };

  const getFilterId = (w, h, r, bezel, blur, scale) => {
    const key = `${w}|${h}|${Math.round(r)}|${Math.round(bezel)}|${blur}|${scale}`;
    if (cache.has(key)) return cache.get(key);
    const id = `lg-og-${++uid}`;
    const filter = svgEl('filter', {
      id, x: 0, y: 0, width: w, height: h,
      filterUnits: 'userSpaceOnUse',
      primitiveUnits: 'userSpaceOnUse',
      'color-interpolation-filters': 'sRGB',
    });
    const img = svgEl('feImage', { x: 0, y: 0, width: w, height: h, preserveAspectRatio: 'none', result: 'map' });
    img.setAttribute('href', buildDisplacementMap(w, h, r, bezel, cfg.power));
    filter.appendChild(img);
    filter.appendChild(svgEl('feGaussianBlur', { in: 'SourceGraphic', stdDeviation: blur, result: 'sb' }));
    filter.appendChild(svgEl('feDisplacementMap', {
      in: 'sb', in2: 'map', scale,
      xChannelSelector: 'R', yChannelSelector: 'G',
    }));
    defs.appendChild(filter);
    cache.set(key, id);
    return id;
  };

  const applyNode = (node) => {
    const w = Math.round(node.offsetWidth);
    const h = Math.round(node.offsetHeight);
    if (w < 16 || h < 16) return;
    if (node._lgOw === w && node._lgOh === h) return;
    node._lgOw = w;
    node._lgOh = h;
    const cs = getComputedStyle(node);
    const r = Math.min(parseFloat(cs.borderTopLeftRadius) || 0, w / 2, h / 2);
    const rawBezel = Number(node.dataset.bezel) || cfg.bezel;
    const bezel = Math.min(rawBezel, Math.min(w, h) * cfg.bezelMaxRatio);
    const blur = node.dataset.blur !== undefined ? Number(node.dataset.blur) : cfg.blur;
    const scale = Number(node.dataset.scale) || cfg.scale;
    const fid = getFilterId(w, h, r, bezel, blur, scale);
    const val = `url(#${fid}) saturate(${cfg.saturate})`;
    node.style.backdropFilter = val;
    node.style.webkitBackdropFilter = val;
  };

  const timers = new WeakMap();
  const ro = new ResizeObserver((entries) => {
    for (const entry of entries) {
      const el = entry.target;
      clearTimeout(timers.get(el));
      timers.set(el, setTimeout(() => applyNode(el), cfg.debounceMs));
    }
  });

  const observeAll = () => {
    document.querySelectorAll(cfg.selector).forEach((el) => {
      if (!el._lgOgObserved) {
        el._lgOgObserved = true;
        ro.observe(el);
      }
      applyNode(el);
    });
  };

  observeAll();
  return { supported: true, refresh: observeAll, applyNode };
}
