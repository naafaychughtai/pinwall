// Pinwall layout engine, ported from pinwall/engine.py and pinwall/settings.py.
// Pure functions only (no browser APIs), so it can be tested in Node.
//
// Pins look like {id, img, ratio, first_seen, last_shown?, prev_shown?, shown_seed?}
// where ratio = image height / width.

export const DEFAULTS = {
  username: "",
  boardUrl: "",
  boardName: "",
  photos: 18,           // roughly how many photos appear
  rounded: true,
  background: "#0f0f10",
  checkMinutes: 30,     // how often to look for new pins
  shuffleHours: 3,      // how often the layout rearranges (0 = never)
  paused: false,
  screen: null,         // {width, height, bottom} in real pixels, filled in by the popup
};

// Small seeded random generator so a given seed always gives the same arrangement.
export function rng(seed) {
  let a = (Math.floor(seed) % 4294967296) >>> 0 || 1;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const clamp = (v, lo, hi) => Math.min(Math.max(v, lo), hi);
export const pinRatio = (p) => clamp(p.ratio || 1.4, 0.3, 4.0);

export function columnsFor(photos, w, h) {
  const perCol = 3.0 * Math.sqrt(clamp(h / w / 0.625, 0.6, 2.2));
  return Math.trunc(clamp(Math.round((photos + 1) / perCol), 3, 8));
}

// Friendly settings + screen -> the engine's layout numbers.
export function engineConfig(s) {
  const scr = s.screen || { width: 1920, height: 1080, bottom: 0 };
  const w = scr.width, h = scr.height;
  const scale = Math.min(w, h) / 1200;   // everything was tuned on a 1920x1200 screen
  const photos = Math.trunc(clamp(s.photos, 6, 40));
  const cols = columnsFor(photos, w, h);
  const shuffle = Math.trunc(s.shuffleHours ?? 3);
  const bottom = scr.bottom || 0;
  return {
    width: w,
    height: h,
    scale,
    columns: cols,
    heroColumn: Math.floor((cols - 2) / 2),
    gutter: Math.max(6, Math.round(14 * scale)),
    cornerRadius: s.rounded !== false ? Math.max(6, Math.round(18 * scale)) : 0,
    background: s.background || "#0f0f10",
    leftMargin: 0,
    rightMargin: 0,
    topMargin: 0,
    // leave a little breathing room above the shelf
    bottomMargin: bottom ? bottom + Math.round(16 * scale) : 0,
    minPhotos: Math.max(cols + 1, photos - 2),
    maxPhotos: photos + 2,
    poolSize: 60,
    maxCrop: 0.15,
    reshuffle: shuffle > 0,
    reshuffleHours: shuffle || 3,
    newPinHours: 48,
  };
}

export function geometry(cfg) {
  const { width: W, height: H, gutter: g, columns: cols } = cfg;
  const colW = Math.floor((W - cfg.leftMargin - cfg.rightMargin - g * (cols + 1)) / cols);
  const colX = Array.from({ length: cols }, (_, i) => cfg.leftMargin + g + i * (colW + g));
  const T = H - cfg.topMargin - cfg.bottomMargin - 2 * g;
  const hc = clamp(cfg.heroColumn ?? Math.floor((cols - 2) / 2), 0, cols - 2);
  return { colW, colX, T, y0: cfg.topMargin + g, hc };
}

// Heights the big tile may take for a pin of this shape.
export function heroRange(cfg, ratio) {
  const { colW, T } = geometry(cfg);
  const natural = (colW * 2 + cfg.gutter) * ratio;
  const mc = cfg.maxCrop;
  return [Math.max(0.3 * T, natural * (1 - mc)), Math.min(0.7 * T, natural / (1 - mc))];
}

export function shuffleSeed(cfg, state, now) {
  const salt = state.shuffleSalt || 0;
  if (!cfg.reshuffle) return salt;
  return Math.floor(now / (cfg.reshuffleHours * 3600)) * 1000 + salt;
}

export function periodStart(cfg, now) {
  if (!cfg.reshuffle) return 0;
  const period = cfg.reshuffleHours * 3600;
  return Math.floor(now / period) * period;
}

export function pickAndWeigh(cfg, pins, refTime, rand, baseline, seed) {
  const newCut = Math.max(refTime - cfg.newPinHours * 3600, (baseline || 0) + 1);
  const period = Math.max(cfg.reshuffleHours || 3, 1) * 3600;
  const weight = (p) => {
    if (p.first_seen >= newCut) return 10.0;
    // being shown in *this* arrangement doesn't count, or a refresh would reshuffle it
    const last = p.shown_seed === seed ? p.prev_shown : p.last_shown;
    if (last == null) return 4.0;
    return 0.5 + Math.min(Math.max(refTime - last, 0) / (period * 4), 3.0);
  };
  const fitsHero = (p) => {
    const [a, b] = heroRange(cfg, pinRatio(p));
    return a <= b;
  };
  const newest = pins[0];
  let hero;
  if (pins.length === 1 || (newest.first_seen >= newCut && fitsHero(newest))) {
    hero = newest;
  } else {
    const cands = pins.filter(fitsHero);
    const pool = cands.length ? cands : pins;
    let best = -1;
    for (const p of pool) {
      const k = rand() ** (1 / weight(p));
      if (k > best) { best = k; hero = p; }
    }
  }
  const others = pins.filter((p) => p !== hero);
  return { hero, others, weights: others.map(weight) };
}

// Search for pins + column assignment where every column ends exactly at the bottom edge
// and no photo is cropped more than maxCrop (15%), so text and subjects stay in frame.
export function planLayout(cfg, hero, others, weights, seed, trials = 3000) {
  const g = cfg.gutter, cols = cfg.columns;
  const { colW, T, hc } = geometry(cfg);
  const mc = cfg.maxCrop;
  const lo = 1 - mc, hi = 1 / (1 - mc);
  const minN = cfg.minPhotos, maxN = cfg.maxPhotos;

  let [hLo, hHi] = heroRange(cfg, pinRatio(hero));
  if (hLo > hHi) hLo = hHi = clamp((hLo + hHi) / 2, 0.3 * T, 0.7 * T);
  const nat = others.map((p) => colW * pinRatio(p));
  const rand = rng(seed);
  let best = { cost: Infinity, plan: null };

  for (let t = 0; t < trials; t++) {
    const hh = Math.trunc(hLo + rand() * (hHi - hLo));
    const targets = Array(cols).fill(T);
    targets[hc] = targets[hc + 1] = T - hh - g;
    const keys = others.map((_, i) => [rand() ** (1 / weights[i]), i]);
    keys.sort((a, b) => b[0] - a[0]);
    const sums = Array(cols).fill(0);
    const tiles = Array.from({ length: cols }, () => []);
    let placed = 1;
    for (const [, i] of keys) {
      const h = nat[i];
      let pick = -1, pickGain = 0;
      for (let c = 0; c < cols; c++) {
        const n = tiles[c].length;
        const kNew = (targets[c] - g * n) / (sums[c] + h);
        if (kNew < lo) continue;
        const cur = n ? Math.abs(Math.log((targets[c] - g * (n - 1)) / sums[c])) : Infinity;
        const gain = cur - Math.abs(Math.log(kNew));
        if (gain > pickGain) { pick = c; pickGain = gain; }
      }
      if (pick >= 0) { tiles[pick].push(i); sums[pick] += h; placed++; }
    }
    let cost = 0;
    for (let c = 0; c < cols; c++) {
      const n = tiles[c].length;
      if (!n) { cost += 1000; continue; }
      const k = (targets[c] - g * (n - 1)) / sums[c];
      cost += 100 * Math.log(k) ** 2;
      if (k < lo || k > hi) cost += 10000 + 3000 * Math.abs(Math.log(k));
    }
    if (placed < minN) cost += 15 * (minN - placed);
    else if (placed > maxN) cost += 15 * (placed - maxN);
    const used = new Set(tiles.flat());
    others.forEach((_, i) => { if (!used.has(i)) cost += 0.6 * weights[i]; });
    if (cost < best.cost) best = { cost, plan: { hh, tiles: tiles.map((c) => [...c]) } };
  }
  return {
    heroH: best.plan.hh,
    columns: best.plan.tiles.map((idxs) => idxs.map((i) => others[i].id)),
  };
}

export function buildPool(state, cfg) {
  const pool = (state.pins || []).filter((p) => !p.gone && p.ratio);
  const keep = pool.slice(0, cfg.poolSize);
  keep.sort((a, b) => b.first_seen - a.first_seen || a.order - b.order);
  return keep;
}

export function planKey(cfg) {
  return JSON.stringify(["width", "height", "columns", "gutter", "bottomMargin",
    "minPhotos", "maxPhotos", "maxCrop"].map((k) => cfg[k]));
}

export function makePlan(cfg, state, pool, seed, now) {
  const ref = periodStart(cfg, now) || now;
  const { hero, others, weights } = pickAndWeigh(cfg, pool, ref, rng(seed + 7), state.baseline, seed);
  const { heroH, columns } = planLayout(cfg, hero, others, weights, seed);
  return {
    seed, key: planKey(cfg), pool: pool.map((p) => p.id).sort(),
    hero: hero.id, heroH: Math.trunc(heroH), columns,
  };
}

// The saved arrangement if it still applies, otherwise a fresh one.
export function currentPlan(cfg, state, pool, seed, now) {
  const plan = state.plan;
  const ids = pool.map((p) => p.id).sort().join(",");
  if (plan && plan.seed === seed && plan.key === planKey(cfg) && plan.pool.join(",") === ids) {
    return plan;
  }
  state.plan = pool.length ? makePlan(cfg, state, pool, seed, now) : null;
  return state.plan;
}

function columnTargets(cfg, heroH) {
  const { T, hc } = geometry(cfg);
  const targets = Array(cfg.columns).fill(T);
  targets[hc] = targets[hc + 1] = T - heroH - cfg.gutter;
  return targets;
}

// Plan -> pixel rectangles [{id, x, y, w, h}], hero first.
export function planTiles(cfg, plan, byId) {
  const g = cfg.gutter;
  const { colW, colX, y0, hc } = geometry(cfg);
  const tiles = [{ id: plan.hero, x: colX[hc], y: y0, w: colW * 2 + g, h: plan.heroH }];
  const targets = columnTargets(cfg, plan.heroH);
  plan.columns.forEach((ids, c) => {
    if (!ids.length) return;
    const avail = targets[c] - g * (ids.length - 1);
    const nat = ids.map((i) => colW * pinRatio(byId[i]));
    const k = avail / nat.reduce((a, b) => a + b, 0);
    const hs = nat.map((n) => Math.round(n * k));
    hs[hs.length - 1] += avail - hs.reduce((a, b) => a + b, 0);   // land exactly on the edge
    let y = y0 + (c === hc || c === hc + 1 ? plan.heroH + g : 0);
    ids.forEach((i, j) => {
      tiles.push({ id: i, x: colX[c], y, w: colW, h: hs[j] });
      y += hs[j] + g;
    });
  });
  return tiles;
}

// Merge a fresh board listing into saved state. `complete` = we saw the whole board,
// so anything missing was removed from it.
export function mergePins(state, fetched, complete, now) {
  const old = new Map((state.pins || []).map((p) => [p.id, p]));
  const first = !(state.pins && state.pins.length);
  if (first) state.baseline = now;
  const seen = new Set();
  const merged = fetched.map((f, order) => {
    seen.add(f.id);
    const p = old.get(f.id) || { id: f.id, first_seen: first ? now - order : now };
    return { ...p, img: f.img, order, gone: false };
  });
  for (const p of old.values()) {
    if (!seen.has(p.id)) merged.push({ ...p, gone: complete ? true : p.gone, order: 1e6 });
  }
  // forget removed pins after a while so storage doesn't grow forever
  state.pins = merged.filter((p) => !p.gone || merged.length < 300);
  return state;
}

export function markShown(state, plan, now) {
  const shown = new Set([plan.hero, ...plan.columns.flat()]);
  for (const p of state.pins) {
    if (!shown.has(p.id)) continue;
    if (p.shown_seed !== plan.seed) {
      p.prev_shown = p.last_shown;
      p.shown_seed = plan.seed;
    }
    p.last_shown = now;
  }
}
