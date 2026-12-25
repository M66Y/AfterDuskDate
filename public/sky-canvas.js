(() => {
  let cleanups = [];
  function runCleanup() {
    cleanups.forEach((fn) => fn());
    cleanups = [];
  }

  function initHeroSky() {
    const canvas = document.querySelector('.sky-canvas');
    const main = document.querySelector('.home-main');
    const threads = document.querySelectorAll('.musubi-thread path');
    const motion = matchMedia('(prefers-reduced-motion: reduce)');

    if (main && threads.length) {
      const corePaths = [...main.querySelectorAll('.musubi-thread path.thread-core')];
      const beads = [...main.querySelectorAll('.musubi-thread circle.thread-bead')];
      const lengths = corePaths.map((el) => el.getTotalLength());
      let currentP = 0, targetP = 0, threadRaf = 0, dead = false;

      const calcTarget = () => {
        const r = main.getBoundingClientRect();
        // Start early as main enters and keep weaving all the way down into footer
        return motion.matches
          ? 1
          : Math.max(0, Math.min(1, (innerHeight * 0.94 - r.top) / Math.max(r.height, 1)));
      };

      const renderThread = (p) => {
        threads.forEach((path) => { path.style.strokeDashoffset = String(1 - p); });
        beads.forEach((bead, i) => {
          const path = corePaths[i];
          const len = lengths[i];
          if (!path || !len) return;
          const pt = path.getPointAtLength(len * p);
          bead.setAttribute('cx', pt.x.toFixed(1));
          bead.setAttribute('cy', pt.y.toFixed(1));
          bead.style.opacity = (p > 0.01 && p < 0.995 && !motion.matches) ? '1' : '0';
        });
      };

      const stepThread = () => {
        threadRaf = 0;
        if (dead) return;
        targetP = calcTarget();
        const diff = targetP - currentP;
        if (motion.matches || Math.abs(diff) < 0.0012) {
          currentP = targetP;
          renderThread(currentP);
          return;
        }
        // Silky inertia lerp so fast wheel scrolls visibly weave the red thread
        currentP += diff * 0.11;
        renderThread(currentP);
        threadRaf = requestAnimationFrame(stepThread);
      };

      const onThreadScroll = () => {
        if (!threadRaf) threadRaf = requestAnimationFrame(stepThread);
      };

      currentP = calcTarget();
      renderThread(currentP);
      window.addEventListener('scroll', onThreadScroll, { passive: true });
      window.addEventListener('resize', onThreadScroll, { passive: true });
      cleanups.push(() => {
        dead = true;
        cancelAnimationFrame(threadRaf);
        window.removeEventListener('scroll', onThreadScroll);
        window.removeEventListener('resize', onThreadScroll);
      });
    }

    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    const hero = canvas.parentElement;

    let w = 1, h = 1, dpr = 1, raf = 0, last = 0, visible = true, dead = false;
    let mx = 0, my = 0, px = 0, py = 0, seed = 7321;
    const rnd = () => { seed = (seed * 1664525 + 1013904223) >>> 0; return seed / 4294967296; };

    const stars = Array.from({ length: 92 }, () => ({
      x: rnd(), y: rnd() * 0.74, r: 0.45 + rnd() * 1.25, depth: rnd(), phase: rnd() * Math.PI * 2, warm: rnd() > 0.74,
    }));
    const meteors = [], sparks = [], ripples = [];
    let nextMeteorAt = 1200, lastTrailX = -999, lastTrailY = -999;

    function spawnMeteor() {
      const startX = w * (0.28 + Math.random() * 0.65);
      const startY = h * (0.04 + Math.random() * 0.28);
      const speed = 260 + Math.random() * 180;
      const angle = Math.PI * (0.76 + Math.random() * 0.1);
      meteors.push({
        x: startX, y: startY, vx: Math.cos(angle) * speed, vy: Math.sin(angle) * speed,
        len: 95 + Math.random() * 90, life: 0, maxLife: 1.05 + Math.random() * 0.55, warm: Math.random() > 0.55,
      });
    }
    function spawnTrail(x, y) {
      const dx = x - lastTrailX, dy = y - lastTrailY;
      if (dx * dx + dy * dy < 64) return;
      lastTrailX = x; lastTrailY = y;
      const dusk = document.body.classList.contains('dusk');
      sparks.push({
        x, y, vx: (Math.random() - 0.5) * 16 - dx * 0.04, vy: (Math.random() - 0.5) * 16 - 8 - dy * 0.04,
        r: 0.8 + Math.random() * 1.6, life: 0, maxLife: 0.75 + Math.random() * 0.55,
        color: Math.random() > 0.45 ? (dusk ? '#ffd6be' : '#d6f4ff') : '#f0b8ff',
      });
      if (sparks.length > 90) sparks.shift();
    }
    function spawnBurst(x, y) {
      ripples.push({ x, y, r: 4, maxR: 78 + Math.random() * 34, life: 0, maxLife: 0.9 });
      for (let i = 0; i < 14; i++) {
        const a = (Math.PI * 2 * i) / 14 + (Math.random() - 0.5) * 0.25;
        const spd = 28 + Math.random() * 64;
        sparks.push({
          x, y, vx: Math.cos(a) * spd, vy: Math.sin(a) * spd, r: 1 + Math.random() * 1.7,
          life: 0, maxLife: 0.65 + Math.random() * 0.55,
          color: i % 3 === 0 ? '#ffe0ae' : i % 3 === 1 ? '#b8eaff' : '#f2b8ff',
        });
      }
    }

    function draw(t = 0, dt = 0.016) {
      const dusk = document.body.classList.contains('dusk');
      const cool = dusk ? '#e7ddff' : '#dff4ff';
      const warm = dusk ? '#ffd4b8' : '#ffe4b8';
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, w, h);

      for (const s of stars) {
        const driftY = motion.matches ? 0 : Math.sin(t * 0.0004 + s.phase) * 3.5 * s.depth;
        const x = s.x * w + px * s.depth * 18;
        const y = s.y * h + py * s.depth * 12 + driftY;
        const twinkle = motion.matches ? 0.72 : 0.38 + 0.62 * Math.sin(t * 0.0017 + s.phase);
        const color = s.warm ? warm : cool;
        ctx.globalAlpha = (0.16 + s.depth * 0.46) * twinkle;
        ctx.fillStyle = color;
        ctx.beginPath();
        ctx.arc(x, y, s.r, 0, Math.PI * 2);
        ctx.fill();
        if (s.depth > 0.84) {
          const len = 3.5 + s.r * 2.8 * twinkle;
          ctx.strokeStyle = color;
          ctx.lineWidth = 0.7;
          ctx.globalAlpha = 0.42 * twinkle;
          ctx.beginPath();
          ctx.moveTo(x - len, y); ctx.lineTo(x + len, y);
          ctx.moveTo(x, y - len); ctx.lineTo(x, y + len);
          ctx.stroke();
        }
      }
      if (motion.matches) { ctx.globalAlpha = 1; return; }

      if (t >= nextMeteorAt) { spawnMeteor(); nextMeteorAt = t + 2600 + Math.random() * 4200; }
      for (let i = meteors.length - 1; i >= 0; i--) {
        const m = meteors[i]; m.life += dt;
        if (m.life >= m.maxLife) { meteors.splice(i, 1); continue; }
        m.x += m.vx * dt; m.y += m.vy * dt;
        const k = m.life / m.maxLife;
        const norm = Math.hypot(m.vx, m.vy) || 1;
        const tx = m.x - (m.vx / norm) * m.len, ty = m.y - (m.vy / norm) * m.len;
        const col = m.warm ? '#ffd3e8' : '#b8ecff';
        const g = ctx.createLinearGradient(tx, ty, m.x, m.y);
        g.addColorStop(0, 'transparent'); g.addColorStop(0.75, col); g.addColorStop(1, '#fff');
        ctx.globalAlpha = Math.sin(k * Math.PI) * 0.88;
        ctx.strokeStyle = g; ctx.lineWidth = 1.6; ctx.lineCap = 'round';
        ctx.beginPath(); ctx.moveTo(tx, ty); ctx.lineTo(m.x, m.y); ctx.stroke();
        const flare = ctx.createRadialGradient(m.x, m.y, 0, m.x, m.y, 10);
        flare.addColorStop(0, '#fff'); flare.addColorStop(0.35, col); flare.addColorStop(1, 'transparent');
        ctx.fillStyle = flare; ctx.beginPath(); ctx.arc(m.x, m.y, 10, 0, Math.PI * 2); ctx.fill();
      }
      for (let i = ripples.length - 1; i >= 0; i--) {
        const rp = ripples[i]; rp.life += dt;
        if (rp.life >= rp.maxLife) { ripples.splice(i, 1); continue; }
        const k = rp.life / rp.maxLife;
        const radius = rp.r + (rp.maxR - rp.r) * (1 - Math.pow(1 - k, 3));
        ctx.globalAlpha = (1 - k) * 0.45;
        ctx.strokeStyle = dusk ? '#ffd9c2' : '#d2f2ff';
        ctx.lineWidth = 1.2 * (1 - k) + 0.4;
        ctx.beginPath(); ctx.arc(rp.x, rp.y, radius, 0, Math.PI * 2); ctx.stroke();
      }
      for (let i = sparks.length - 1; i >= 0; i--) {
        const sp = sparks[i]; sp.life += dt;
        if (sp.life >= sp.maxLife) { sparks.splice(i, 1); continue; }
        sp.x += sp.vx * dt; sp.y += sp.vy * dt; sp.vx *= 0.96; sp.vy *= 0.96;
        const k = 1 - sp.life / sp.maxLife;
        ctx.globalAlpha = k * 0.85; ctx.fillStyle = sp.color;
        ctx.beginPath(); ctx.arc(sp.x, sp.y, sp.r * (0.4 + k * 0.6), 0, Math.PI * 2); ctx.fill();
      }
      ctx.globalAlpha = 1;
    }

    function resize() {
      w = hero.clientWidth || 1; h = hero.clientHeight || 1;
      dpr = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr);
      draw(last || 0, 0.016);
    }
    function tick(t) {
      raf = 0;
      if (dead || !visible || document.hidden || motion.matches) return;
      const dt = last ? Math.min((t - last) / 1000, 0.05) : 0.016;
      px += (mx - px) * 0.065; py += (my - py) * 0.065;
      draw(t, dt); last = t;
      raf = requestAnimationFrame(tick);
    }
    function start() {
      cancelAnimationFrame(raf); raf = 0; last = 0;
      if (dead) return;
      if (motion.matches) { mx = my = px = py = 0; draw(0, 0.016); }
      else if (visible && !document.hidden) raf = requestAnimationFrame(tick);
    }

    const onMove = (e) => {
      if (motion.matches) return;
      const r = hero.getBoundingClientRect();
      const x = e.clientX - r.left, y = e.clientY - r.top;
      mx = (x / r.width - 0.5) * 2; my = (y / r.height - 0.5) * 2;
      if (e.pointerType !== 'touch') spawnTrail(x, y);
    };
    const onDown = (e) => {
      if (motion.matches || e.target.closest('a, button')) return;
      const r = hero.getBoundingClientRect();
      spawnBurst(e.clientX - r.left, e.clientY - r.top);
    };
    const onLeave = () => { mx = 0; my = 0; };
    hero.addEventListener('pointermove', onMove);
    hero.addEventListener('pointerdown', onDown);
    hero.addEventListener('pointerleave', onLeave);
    window.addEventListener('resize', resize, { passive: true });
    const ro = 'ResizeObserver' in window ? new ResizeObserver(resize) : null;
    ro?.observe(hero);
    const io = 'IntersectionObserver' in window ? new IntersectionObserver((es) => { visible = es[0].isIntersecting; start(); }) : null;
    io?.observe(hero);
    const themeMo = 'MutationObserver' in window
      ? new MutationObserver(() => {
          if (motion.matches) draw(last || 0, 0.016);
        })
      : null;
    themeMo?.observe(document.body, { attributes: true, attributeFilter: ['class'] });
    cleanups.push(() => {
      dead = true; cancelAnimationFrame(raf);
      hero.removeEventListener('pointermove', onMove);
      hero.removeEventListener('pointerdown', onDown);
      hero.removeEventListener('pointerleave', onLeave);
      window.removeEventListener('resize', resize);
      ro?.disconnect(); io?.disconnect(); themeMo?.disconnect();
    });
    resize(); start();
  }

  function initAmbientCanvas() {
    const main = document.querySelector('.home-main, .home-like-main');
    if (!main) return;
    const motion = matchMedia('(prefers-reduced-motion: reduce)');
    if (motion.matches) return;
    main.querySelector('.ambient-canvas')?.remove();
    const canvas = document.createElement('canvas');
    canvas.className = 'ambient-canvas';
    canvas.setAttribute('aria-hidden', 'true');
    main.prepend(canvas);
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    let w = 1, h = 1, dpr = 1, raf = 0, last = 0, active = true, dead = false;
    let cursorX = -9999, cursorY = -9999;
    const isInner = main.classList.contains('home-like-main');
    const count = innerWidth < 720 ? 22 : 38;
    const motes = Array.from({ length: count }, (_, i) => ({
      x: Math.random(), y: Math.random(),
      vx: (Math.random() - 0.5) * 0.008, vy: -0.006 - Math.random() * 0.012,
      r: i % 5 === 0 ? 4 + Math.random() * 5 : 1 + Math.random() * 1.8,
      bokeh: i % 5 === 0, phase: Math.random() * Math.PI * 2, hue: i % 3,
    }));

    function colorFor(hue, dusk) {
      if (isInner) {
        if (hue === 0) return dusk ? '#f7b8c6' : '#f28290';
        if (hue === 1) return dusk ? '#c8d6ff' : '#9ee2ff';
        return dusk ? '#f0c4e8' : '#d2baff';
      }
      if (hue === 0) return dusk ? '#ffd9b3' : '#ffe3b3';
      if (hue === 1) return dusk ? '#d8d2ff' : '#a8e4ff';
      return dusk ? '#ffb8c8' : '#f2bdd8';
    }
    function resize() {
      w = main.clientWidth || 1;
      // Viewport-sized backing store (prevents huge 3500px+ GPU textures that lag scrolling)
      h = Math.min(window.innerHeight || 900, main.clientHeight || 900);
      dpr = Math.min(window.devicePixelRatio || 1, 1.25);
      canvas.width = Math.round(w * dpr);
      canvas.height = Math.round(h * dpr);
      canvas.style.width = w + 'px';
      canvas.style.height = h + 'px';
    }
    function frame(t) {
      raf = 0;
      if (dead || !active || document.hidden || motion.matches) return;
      // Cap ambient background at ~30fps so scroll & glass blur stay silky 60/120fps
      if (last && t - last < 30) {
        raf = requestAnimationFrame(frame);
        return;
      }
      const dt = last ? Math.min((t - last) / 1000, 0.05) : 0.033;
      last = t;
      const dusk = document.body.classList.contains('dusk');
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, w, h);
      const pts = [];
      for (const m of motes) {
        m.x += m.vx * dt; m.y += m.vy * dt;
        if (m.y < -0.03) { m.y = 1.03; m.x = Math.random(); }
        if (m.x < -0.03) m.x = 1.03;
        if (m.x > 1.03) m.x = -0.03;
        let px = m.x * w, py = m.y * h;
        const dx = px - cursorX, dy = py - cursorY, dist = Math.hypot(dx, dy);
        if (dist < 160 && dist > 1) { const push = (1 - dist / 160) * 18; px += (dx / dist) * push; py += (dy / dist) * push; }
        const twinkle = 0.55 + 0.45 * Math.sin(t * 0.0015 + m.phase);
        const col = colorFor(m.hue, dusk);
        if (m.bokeh) {
          const g = ctx.createRadialGradient(px, py, 0, px, py, m.r * 3.2);
          g.addColorStop(0, col); g.addColorStop(1, 'transparent');
          ctx.globalAlpha = 0.14 * twinkle; ctx.fillStyle = g;
          ctx.beginPath(); ctx.arc(px, py, m.r * 3.2, 0, Math.PI * 2); ctx.fill();
        } else {
          ctx.globalAlpha = 0.42 * twinkle; ctx.fillStyle = col;
          ctx.beginPath(); ctx.arc(px, py, m.r, 0, Math.PI * 2); ctx.fill();
          pts.push({ x: px, y: py, col });
        }
      }
      ctx.lineWidth = 0.65;
      for (let i = 0; i < pts.length; i++) {
        const a = pts[i];
        for (let j = i + 1; j < pts.length; j++) {
          const b = pts[j], d = Math.hypot(a.x - b.x, a.y - b.y);
          if (d < 155) { ctx.globalAlpha = (1 - d / 155) * 0.16; ctx.strokeStyle = a.col; ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke(); }
        }
        const dc = Math.hypot(a.x - cursorX, a.y - cursorY);
        if (dc < 170) { ctx.globalAlpha = (1 - dc / 170) * 0.28; ctx.strokeStyle = dusk ? '#ffd6be' : '#d6f4ff'; ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(cursorX, cursorY); ctx.stroke(); }
      }
      ctx.globalAlpha = 1;
      raf = requestAnimationFrame(frame);
    }
    const onMove = (e) => {
      const r = canvas.getBoundingClientRect();
      cursorX = e.clientX - r.left;
      cursorY = e.clientY - r.top;
    };
    const onLeave = () => { cursorX = -9999; cursorY = -9999; };
    main.addEventListener('pointermove', onMove, { passive: true });
    main.addEventListener('pointerleave', onLeave, { passive: true });
    window.addEventListener('resize', resize, { passive: true });
    const ro = 'ResizeObserver' in window ? new ResizeObserver(resize) : null;
    ro?.observe(main);
    const io = 'IntersectionObserver' in window
      ? new IntersectionObserver((es) => {
          active = es[0].isIntersecting;
          if (active && !raf && !dead) { last = 0; raf = requestAnimationFrame(frame); }
        })
      : null;
    io?.observe(main);
    cleanups.push(() => {
      dead = true; cancelAnimationFrame(raf);
      main.removeEventListener('pointermove', onMove);
      main.removeEventListener('pointerleave', onLeave);
      window.removeEventListener('resize', resize);
      ro?.disconnect();
      io?.disconnect();
    });
    resize();
    raf = requestAnimationFrame(frame);
  }

  function initAll() {
    runCleanup();
    initHeroSky();
    initAmbientCanvas();
  }

  let bootstrapped = false;
  let lastBootUrl = '';
  let lastBootAt = 0;
  const runAll = () => {
    const now = Date.now();
    if (lastBootUrl === location.href && now - lastBootAt < 250) return;
    lastBootUrl = location.href;
    lastBootAt = now;
    bootstrapped = true;
    initAll();
  };
  document.addEventListener('astro:page-load', runAll);
  if (document.readyState !== 'loading') {
    setTimeout(() => { if (!bootstrapped) runAll(); }, 0);
  }
})();
