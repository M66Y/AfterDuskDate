(() => {
  const $ = (selector) => document.querySelector(selector);
  const $$ = (selector) => document.querySelectorAll(selector);
  const motion = matchMedia('(prefers-reduced-motion: reduce)');
  let pageCleanup = [];

  function on(target, event, handler, opts) {
    target.addEventListener(event, handler, opts);
    pageCleanup.push(() => target.removeEventListener(event, handler, opts));
  }

  function fetchWithTimeout(url, opts = {}, timeoutMs = 8000) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    const abortOnCleanup = () => controller.abort();
    pageCleanup.push(abortOnCleanup);
    return fetch(url, { ...opts, signal: controller.signal }).finally(() => {
      clearTimeout(timer);
      const idx = pageCleanup.indexOf(abortOnCleanup);
      if (idx >= 0) pageCleanup.splice(idx, 1);
    });
  }

  function cleanup() {
    pageCleanup.forEach((fn) => fn());
    pageCleanup = [];
    document.querySelector('.back-top')?.remove();
    document.querySelector('#home-progress')?.remove();
    document.querySelector('.archive-preview')?.remove();
    document.querySelector('.gallery-lightbox')?.remove();
  }

  // One-time global listeners
  if (!window.__twilightGlobalBound) {
    window.__twilightGlobalBound = true;

    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') {
        $('#links')?.classList.remove('open');
        $('#menu')?.setAttribute('aria-expanded', 'false');
      }
    });

    document.addEventListener('click', (e) => {
      if (e.target.closest('a[aria-disabled="true"]')) {
        e.preventDefault();
        e.stopPropagation();
      }
    }, true);

    // Subtle click starlight ripple anywhere on page
    document.addEventListener('pointerdown', (e) => {
      if (motion.matches || e.button !== 0) return;
      const hero = $('.hero');
      if (hero && hero.contains(e.target) && !e.target.closest('a, button')) return;
      const ring = document.createElement('span');
      ring.className = 'click-ripple';
      ring.style.left = e.clientX + 'px';
      ring.style.top = e.clientY + 'px';
      document.body.append(ring);
      setTimeout(() => ring.remove(), 680);
    });
  }

  function initSite() {
    cleanup();

    // Theme toggle
    const theme = $('#theme');
    const stampMode = $('.stamp-mode');
    function syncTheme() {
      const dusk = document.body.classList.contains('dusk');
      if (theme) {
        theme.textContent = dusk ? '☀ 黄昏之时' : '☾ 星空';
        theme.setAttribute('aria-pressed', String(dusk));
      }
      if (stampMode) {
        stampMode.textContent = dusk ? 'カタワレ時 · 黄昏之时' : 'TIAMAT · 彗星之夜';
      }
    }
    syncTheme();
    if (theme) {
      on(theme, 'click', () => {
        document.body.classList.toggle('dusk');
        try {
          localStorage.setItem('theme', document.body.classList.contains('dusk') ? 'dusk' : 'star');
        } catch { }
        syncTheme();
      });
    }

    // Mobile nav menu
    const menu = $('#menu'), links = $('#links');
    const closeMenu = () => {
      links?.classList.remove('open');
      menu?.setAttribute('aria-expanded', 'false');
    };
    if (menu) {
      on(menu, 'click', () => {
        const open = links?.classList.toggle('open');
        menu.setAttribute('aria-expanded', String(Boolean(open)));
      });
    }
    links?.querySelectorAll('a').forEach((a) => on(a, 'click', closeMenu));
    // Close mobile menu when clicking outside .nav
    on(document, 'click', (e) => {
      if (links?.classList.contains('open') && !e.target.closest('.nav')) {
        closeMenu();
      }
    });

    // Reveal on scroll
    const reveals = $$('.reveal');
    if ('IntersectionObserver' in window && !motion.matches) {
      const observer = new IntersectionObserver((entries) => {
        entries.forEach((e) => {
          if (e.isIntersecting) {
            e.target.classList.add('visible');
            observer.unobserve(e.target);
          }
        });
      }, { threshold: 0.12 });
      reveals.forEach((el) => observer.observe(el));
      pageCleanup.push(() => observer.disconnect());
    } else {
      reveals.forEach((el) => el.classList.add('visible'));
    }

    // Navbar scrolled state
    const nav = $('.nav');
    if (nav) {
      const onNavScroll = () => nav.classList.toggle('scrolled', scrollY > 40);
      on(window, 'scroll', onNavScroll, { passive: true });
      onNavScroll();
    }

    // Hero mouse parallax
    const hero = $('.hero'), sky = $('.sky'), stars = $('.stars');
    if (hero && sky && stars && matchMedia('(pointer:fine)').matches) {
      const heroTitle = hero.querySelector('h1');
      on(hero, 'mousemove', (e) => {
        if (motion.matches) return;
        const x = e.clientX / innerWidth - 0.5;
        const y = e.clientY / innerHeight - 0.5;
        sky.style.transform = `translate(${x * 12}px,${y * 12}px)`;
        stars.style.transform = `translate(${x * 25}px,${y * 25}px)`;
        if (heroTitle) {
          heroTitle.style.transform = `translate(${(x * -10).toFixed(1)}px,${(y * -6).toFixed(1)}px)`;
        }
      });
      on(hero, 'mouseleave', () => {
        sky.style.transform = '';
        stars.style.transform = '';
        if (heroTitle) heroTitle.style.transform = '';
      });
    }

    // Archive category filters + live keyword search + desktop hover miniature cover preview
    const filterButtons = $$('[data-filter]'), items = $$('.archive-item'), yearSections = $$('.timeline-year');
    const searchInput = $('#archive-search');
    let activeCategory = '全部';

    function applyArchiveFilter(animate = false) {
      const q = (searchInput?.value || '').trim().toLowerCase();
      let count = 0;
      items.forEach((item) => {
        const matchCat = activeCategory === '全部' || item.dataset.category === activeCategory;
        const matchQuery = !q || (item.dataset.search || item.textContent || '').toLowerCase().includes(q);
        const show = matchCat && matchQuery;
        item.hidden = !show;
        if (show) {
          count++;
          if (animate && !motion.matches) {
            item.animate(
              [{ opacity: 0, transform: 'translateY(8px)' }, { opacity: 1, transform: 'translateY(0)' }],
              { duration: 260, easing: 'cubic-bezier(.22,1,.36,1)' }
            );
          }
        }
      });
      yearSections.forEach((sec) => {
        const visibleItems = sec.querySelectorAll('.archive-item:not([hidden])');
        sec.hidden = visibleItems.length === 0;
        const badge = sec.querySelector('.timeline-year-count');
        if (badge) badge.textContent = visibleItems.length + ' 篇';
      });
      const timelineBox = $('.timeline-archive');
      if (timelineBox && items.length > 0) timelineBox.hidden = count === 0;
      const status = $('#filter-status');
      if (status) {
        if (!count) status.textContent = q ? '没有找到匹配「' + q + '」的笔记' : '这个分类暂时没有笔记';
        else if (activeCategory === '全部' && !q) status.textContent = '';
        else status.textContent = (q ? '搜索 · ' : activeCategory + ' · ') + '共 ' + count + ' 篇笔记';
      }
    }

    filterButtons.forEach((button) => {
      on(button, 'click', () => {
        filterButtons.forEach((b) => b.setAttribute('aria-pressed', String(b === button)));
        activeCategory = button.dataset.filter || '全部';
        applyArchiveFilter(true);
      });
    });
    if (searchInput) {
      on(searchInput, 'input', () => applyArchiveFilter(false));
    }

    // Desktop hover miniature cover preview on /archive
    if (items.length && matchMedia('(hover: hover) and (pointer: fine)').matches && innerWidth >= 900) {
      const preview = document.createElement('div');
      preview.className = 'archive-preview';
      preview.setAttribute('aria-hidden', 'true');
      const img = document.createElement('img');
      img.alt = '';
      preview.append(img);
      document.body.append(preview);
      items.forEach((item) => {
        const cover = item.dataset.cover;
        if (!cover) return;
        on(item, 'pointerenter', () => {
          img.src = cover;
          preview.classList.add('is-visible');
        });
        on(item, 'pointermove', (e) => {
          if (motion.matches) return;
          const x = Math.min(innerWidth - 250, e.clientX + 28);
          const y = Math.max(88, Math.min(innerHeight - 170, e.clientY - 72));
          preview.style.transform = `translate3d(${x}px, ${y}px, 0) rotate(2deg)`;
        });
        on(item, 'pointerleave', () => {
          preview.classList.remove('is-visible');
        });
      });
    }

    // Reading font size toggle (smooth transition via CSS)
    const prose = $('#prose'), sizes = $$('[data-size]');
    sizes.forEach((button) => {
      on(button, 'click', () => {
        prose?.classList.toggle('large', button.dataset.size === 'large');
        sizes.forEach((b) => b.setAttribute('aria-pressed', String(b === button)));
      });
    });

    // Copy link button feedback
    const copyLink = $('#copy-link');
    let copyTimer;
    pageCleanup.push(() => clearTimeout(copyTimer));
    if (copyLink) {
      on(copyLink, 'click', async () => {
        try {
          await navigator.clipboard.writeText(location.href);
          copyLink.textContent = '✓ 已复制';
          copyLink.classList.add('copied');
          const status = $('#copy-status');
          if (status) status.textContent = '链接已复制';
          clearTimeout(copyTimer);
          copyTimer = setTimeout(() => {
            copyLink.textContent = '复制链接';
            copyLink.classList.remove('copied');
            if (status) status.textContent = '';
          }, 2000);
        } catch {
          const status = $('#copy-status');
          if (status) status.textContent = '复制失败，请从地址栏复制';
        }
      });
    }

    // Reading progress bar with 100% golden glow completion
    const progress = $('#progress');
    if (progress) {
      const updateProgress = () => {
        const total = document.documentElement.scrollHeight - innerHeight;
        const value = total > 0 ? Math.round(Math.min(100, Math.max(0, scrollY / total * 100))) : 100;
        progress.style.width = value + '%';
        progress.setAttribute('aria-valuenow', String(value));
        progress.classList.toggle('complete', value >= 100);
      };
      updateProgress();
      on(window, 'scroll', updateProgress, { passive: true });
      on(window, 'resize', updateProgress);
    }

    // Real shared comments via RK3566 /api/comments (SQLite), with localStorage fallback for local dev
    const form = $('#guest-form');
    const list = $('#guest-list');
    let guestBtnTimer;
    pageCleanup.push(() => clearTimeout(guestBtnTimer));
    let lastSubmitAt = 0;
    if (form && list) {
      const pagePath = location.pathname.replace(/\/$/, '') || '/';
      const storageKey = `${form.dataset.storageKey || 'twilight-comments'}:${pagePath}`;
      const blockedWords = (form.dataset.blockedWords || '')
        .split(',')
        .map((w) => w.trim().toLowerCase())
        .filter(Boolean);
      const cooldownMs = Math.max(0, Number(form.dataset.cooldown || 5)) * 1000;
      const hasBlockedWord = (text) => {
        const lower = text.toLowerCase();
        return blockedWords.some((word) => word && lower.includes(word));
      };
      const loadLocal = () => {
        try { return JSON.parse(localStorage.getItem(storageKey) || '[]'); } catch { return []; }
      };
      const saveLocal = (entries) => {
        try { localStorage.setItem(storageKey, JSON.stringify(entries.slice(0, 50))); } catch { }
      };
      const renderEntry = (entry, isNew = false) => {
        const item = document.createElement('li');
        const author = document.createElement('strong');
        author.textContent = entry.name;
        const time = document.createElement('time');
        time.textContent = entry.label;
        time.dateTime = entry.iso;
        const body = document.createElement('p');
        body.textContent = entry.message;
        item.append(author, time, body);
        if (isNew) item.classList.add('guest-new');
        return item;
      };
      const flashBtn = () => {
        const submitBtn = form.querySelector('button[type="submit"]');
        if (!submitBtn) return;
        const orig = submitBtn.dataset.origLabel || submitBtn.textContent;
        submitBtn.dataset.origLabel = orig;
        submitBtn.textContent = '✓ 已系上红绳';
        submitBtn.classList.add('submitted');
        clearTimeout(guestBtnTimer);
        guestBtnTimer = setTimeout(() => {
          submitBtn.textContent = orig;
          submitBtn.classList.remove('submitted');
        }, 2200);
      };

      // Load comments from RK3566 API first, fallback to localStorage if offline/local dev
      fetchWithTimeout(`/api/comments?page=${encodeURIComponent(pagePath)}`, { cache: 'no-store' })
        .then((r) => (r.ok ? r.json() : Promise.reject(new Error('no api'))))
        .then((data) => {
          if (data?.ok && Array.isArray(data.items)) {
            list.replaceChildren(...data.items.map((entry) => renderEntry(entry, false)));
          }
        })
        .catch(() => {
          list.replaceChildren(...loadLocal().map((entry) => renderEntry(entry, false)));
        });

      on(form, 'submit', async (event) => {
        event.preventDefault();
        const status = $('#guest-status');
        const name = $('#guest-name').value.trim();
        const message = $('#guest-text').value.trim();
        const website = $('#guest-website')?.value || '';
        if (!name || !message) {
          if (status) status.textContent = '请填写名字和留言内容（不能全是空格）。';
          return;
        }

        const waitMs = cooldownMs - (Date.now() - lastSubmitAt);
        if (lastSubmitAt && waitMs > 0) {
          if (status) status.textContent = `发送太快啦，请等 ${Math.ceil(waitMs / 1000)} 秒后再试。`;
          return;
        }
        if (hasBlockedWord(name) || hasBlockedWord(message)) {
          if (status) status.textContent = '内容包含暂不支持的词汇，修改后再系上红绳吧。';
          return;
        }

        try {
          const resp = await fetch('/api/comments', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ page: pagePath, name, message, website }),
          });
          if (resp.status === 404 || resp.status >= 502) {
            throw new Error('api unavailable');
          }
          const data = await resp.json();
          if (!resp.ok || !data?.ok) {
            if (data?.error === 'blocked') {
              if (status) status.textContent = '内容包含暂不支持的词汇，修改后再系上红绳吧。';
            } else if (data?.error === 'cooldown') {
              if (status) status.textContent = `发送太快啦，请等 ${data.wait || 5} 秒后再试。`;
            } else {
              if (status) status.textContent = '留言发送失败，请稍后再试。';
            }
            return;
          }
          lastSubmitAt = Date.now();
          list.prepend(renderEntry(data.item, true));
          form.reset();
          if (status) status.textContent = '已系上红绳，所有访客现在都能看到你的留言。';
          flashBtn();
          return;
        } catch {
          // Fall through to localStorage when backend is unreachable (e.g. local dev)
        }

        lastSubmitAt = Date.now();
        const now = new Date();
        const pad = (n) => String(n).padStart(2, '0');
        const entry = {
          name,
          message,
          iso: now.toISOString(),
          label: `${now.getFullYear()}.${pad(now.getMonth() + 1)}.${pad(now.getDate())} ${pad(now.getHours())}:${pad(now.getMinutes())}`,
        };
        const entries = [entry, ...loadLocal()];
        saveLocal(entries);
        list.prepend(renderEntry(entry, true));
        form.reset();
        if (status) status.textContent = '已保存在本地浏览器（当前未连接留言服务）。';
        flashBtn();
      });
    }

    // Homepage notes filter
    const homeFilters = $$('[data-home-filter]');
    const homeCards = $$('#notes .card[data-home-category]');
    if (homeCards.length || homeFilters.length) {
      const notesGrid = $('#notes .grid');
      let homeEmpty = $('#notes .home-empty');
      if (!homeEmpty && notesGrid) {
        homeEmpty = document.createElement('p');
        homeEmpty.className = 'home-empty';
        homeEmpty.textContent = '这里暂时还没有精选笔记，去归档看看吧。';
        notesGrid.after(homeEmpty);
      }
      if (homeEmpty) homeEmpty.hidden = homeCards.length > 0;
      homeFilters.forEach((button) => {
        on(button, 'click', () => {
          homeFilters.forEach((other) => other.setAttribute('aria-pressed', String(other === button)));
          homeCards.forEach((card) => {
            const matches = button.dataset.homeFilter === '全部' || card.dataset.homeCategory === button.dataset.homeFilter;
            card.style.display = matches ? '' : 'none';
            if (matches && !motion.matches) {
              card.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 240, easing: 'ease-out' });
            }
          });
          if (homeEmpty) homeEmpty.hidden = [...homeCards].some((card) => card.style.display !== 'none');
        });
      });
    }

    // Photo wall carousel with category filter, auto-play, pause on hover & click-to-lightbox
    const gallery = $('.gallery-wall');
    if (gallery) {
      const slides = [...gallery.querySelectorAll('.gallery-slide')];
      const thumbs = [...gallery.querySelectorAll('.gallery-thumb')];
      const prevBtn = gallery.querySelector('.gallery-prev');
      const nextBtn = gallery.querySelector('.gallery-next');
      const emptyEl = gallery.querySelector('.gallery-empty');
      const thumbsWrap = gallery.querySelector('.gallery-thumbs');
      const gFilters = [...document.querySelectorAll('[data-gallery-filter]')];
      let visibleIndices = slides.map((_, i) => i);
      let currentPos = 0;
      let timer = 0;

      const showPos = (pos) => {
        if (!visibleIndices.length) {
          slides.forEach((s) => s.classList.remove('is-active'));
          thumbs.forEach((t) => { t.classList.remove('is-active'); t.setAttribute('aria-selected', 'false'); });
          return;
        }
        currentPos = (pos + visibleIndices.length) % visibleIndices.length;
        const activeIdx = visibleIndices[currentPos];
        slides.forEach((s, i) => s.classList.toggle('is-active', i === activeIdx));
        thumbs.forEach((t, i) => {
          const active = i === activeIdx;
          t.classList.toggle('is-active', active);
          t.setAttribute('aria-selected', String(active));
        });
      };
      const stopAuto = () => { if (timer) { clearInterval(timer); timer = 0; } };
      const startAuto = () => {
        stopAuto();
        if (motion.matches || visibleIndices.length <= 1) return;
        timer = setInterval(() => showPos(currentPos + 1), 3000);
      };
      const applyGalleryCategory = (cat) => {
        visibleIndices = [];
        slides.forEach((s, i) => {
          const match = cat === '全部' || s.dataset.category === cat;
          if (match) visibleIndices.push(i);
        });
        thumbs.forEach((t, i) => {
          t.hidden = !visibleIndices.includes(i);
        });
        const isEmpty = visibleIndices.length === 0;
        if (emptyEl) emptyEl.hidden = !isEmpty;
        if (prevBtn) prevBtn.hidden = visibleIndices.length <= 1;
        if (nextBtn) nextBtn.hidden = visibleIndices.length <= 1;
        if (thumbsWrap) thumbsWrap.hidden = isEmpty;
        showPos(0);
        startAuto();
      };

      gFilters.forEach((btn) => {
        on(btn, 'click', () => {
          gFilters.forEach((other) => other.setAttribute('aria-pressed', String(other === btn)));
          applyGalleryCategory(btn.dataset.galleryFilter || '全部');
        });
      });

      if (prevBtn) on(prevBtn, 'click', () => { showPos(currentPos - 1); startAuto(); });
      if (nextBtn) on(nextBtn, 'click', () => { showPos(currentPos + 1); startAuto(); });
      thumbs.forEach((t, i) => {
        on(t, 'click', () => {
          const pos = visibleIndices.indexOf(i);
          if (pos >= 0) { showPos(pos); startAuto(); }
        });
      });
      let lightboxOpen = false;
      let prevOverflow = '';
      let lastTrigger = null;
      on(gallery, 'pointerenter', stopAuto);
      on(gallery, 'pointerleave', () => {
        if (!lightboxOpen) startAuto();
      });

      // Lightbox on clicking active slide (scroll lock, keyboard arrows, focus restore)
      const restoreBodyScroll = () => {
        if (lightboxOpen) {
          document.body.style.overflow = prevOverflow;
          lightboxOpen = false;
        }
      };
      const readSlideMedia = (slideEl) => {
        const img = slideEl?.querySelector('img');
        const src = img?.currentSrc || img?.src || '';
        const cap = slideEl?.querySelector('strong')?.textContent || img?.alt || '';
        return { src, cap };
      };
      const updateLightboxContent = (box) => {
        if (!box || !visibleIndices.length) return;
        const slideEl = slides[visibleIndices[currentPos]];
        const { src, cap } = readSlideMedia(slideEl);
        const imgEl = box.querySelector('img');
        const capEl = box.querySelector('p');
        if (imgEl && src) { imgEl.src = src; imgEl.alt = cap; }
        if (capEl) capEl.textContent = cap;
        box.setAttribute('aria-label', cap || '图片预览');
      };
      const closeLightbox = () => {
        const box = document.querySelector('.gallery-lightbox');
        if (!box) { restoreBodyScroll(); return; }
        restoreBodyScroll();
        box.classList.remove('is-open');
        setTimeout(() => box.remove(), 220);
        lastTrigger?.focus?.();
        lastTrigger = null;
        startAuto();
      };
      const openLightbox = (triggerSlide) => {
        const { src, cap } = readSlideMedia(triggerSlide);
        if (!src) return;
        document.querySelector('.gallery-lightbox')?.remove();
        lastTrigger = triggerSlide;
        if (!lightboxOpen) {
          prevOverflow = document.body.style.overflow;
          document.body.style.overflow = 'hidden';
          lightboxOpen = true;
        }
        const box = document.createElement('div');
        box.className = 'gallery-lightbox';
        box.setAttribute('role', 'dialog');
        box.setAttribute('aria-modal', 'true');
        box.setAttribute('aria-label', cap || '图片预览');
        const img = document.createElement('img');
        img.src = src;
        img.alt = cap;
        const capEl = document.createElement('p');
        capEl.textContent = cap;
        const close = document.createElement('button');
        close.type = 'button';
        close.className = 'lightbox-close';
        close.textContent = '×';
        close.setAttribute('aria-label', '关闭预览');
        box.append(close, img, capEl);
        box.addEventListener('click', (e) => {
          if (e.target === box || e.target === close) closeLightbox();
        });
        document.body.append(box);
        requestAnimationFrame(() => {
          box.classList.add('is-open');
          close.focus();
        });
        stopAuto();
      };
      slides.forEach((s) => {
        on(s, 'click', () => openLightbox(s));
      });

      on(document, 'keydown', (e) => {
        if (!lightboxOpen) return;
        const box = document.querySelector('.gallery-lightbox');
        if (!box) return;
        if (e.key === 'Escape') {
          e.preventDefault();
          closeLightbox();
        } else if (e.key === 'ArrowLeft' && visibleIndices.length > 1) {
          e.preventDefault();
          showPos(currentPos - 1);
          updateLightboxContent(box);
        } else if (e.key === 'ArrowRight' && visibleIndices.length > 1) {
          e.preventDefault();
          showPos(currentPos + 1);
          updateLightboxContent(box);
        }
      });
      pageCleanup.push(() => {
        stopAuto();
        restoreBodyScroll();
      });
      applyGalleryCategory('全部');
    }

    // Scrollspy for homepage nav
    const spyLinks = [...document.querySelectorAll('.links a[href^="#"]')];
    if (spyLinks.length && 'IntersectionObserver' in window) {
      const sections = spyLinks.map((a) => document.getElementById(a.hash.slice(1))).filter(Boolean);
      const observer = new IntersectionObserver((entries) => {
        const visible = entries
          .filter((entry) => entry.isIntersecting)
          .sort((a, b) => a.boundingClientRect.top - b.boundingClientRect.top);
        if (!visible.length) return;
        spyLinks.forEach((a) => {
          if (a.hash === '#' + visible[0].target.id) a.setAttribute('aria-current', 'page');
          else a.removeAttribute('aria-current');
        });
      }, { rootMargin: '-20% 0px -70% 0px' });
      sections.forEach((section) => observer.observe(section));
      pageCleanup.push(() => observer.disconnect());
    }

    // Back to top button
    const backBtn = document.createElement('button');
    backBtn.type = 'button';
    backBtn.className = 'back-top';
    backBtn.textContent = '回到顶部 ↑';
    backBtn.setAttribute('aria-label', '回到顶部');
    document.body.append(backBtn);
    const updateBack = () => backBtn.classList.toggle('is-visible', window.scrollY > window.innerHeight);
    on(window, 'scroll', updateBack, { passive: true });
    on(window, 'resize', updateBack);
    updateBack();
    on(backBtn, 'click', () => {
      window.scrollTo({ top: 0, behavior: motion.matches ? 'auto' : 'smooth' });
    });

    // Live Chengdu weather (Open-Meteo, no API key) + random rotation pools for NOW panel
    const nowPanel = $('[data-now-config]');
    if (nowPanel) {
      let cfg;
      try { cfg = JSON.parse(nowPanel.dataset.nowConfig || '{}'); } catch { }
      const pick = (arr, fallback) =>
        Array.isArray(arr) && arr.length ? arr[Math.floor(Math.random() * arr.length)] : fallback;

      const setField = (key, text) => {
        const el = nowPanel.querySelector(`[data-now-field="${key}"]`);
        if (el && text) el.textContent = text;
      };
      const setTrack = (raw, artistOverride = '', isLive = false) => {
        const text = String(raw || '').trim();
        const parts = text.split('·');
        const title = artistOverride ? text : (parts[0] || text).trim();
        const artist = artistOverride || parts.slice(1).join('·').trim() || '歌单精选';
        setField('listening', title);
        setField('listening-artist', artist);
        const badge = nowPanel.querySelector('[data-now-field="player-badge"]');
        const playerCard = nowPanel.querySelector('.now-player-card');
        if (badge) {
          badge.hidden = !isLive;
          badge.textContent = isLive ? 'LIVE 正在播放' : '';
          badge.classList.toggle('is-live', isLive);
        }
        playerCard?.classList.toggle('is-playing', isLive);
      };

      const fallbackSong = pick(cfg?.listeningPool, cfg?.listening);
      setTrack(fallbackSong, '', false);
      setField('reading', pick(cfg?.readingPool, cfg?.reading));
      setField('status', pick(cfg?.statusPool, cfg?.status));

      // Poll RK3566 /api/now-playing (Navidrome) gracefully; fallback stays on listeningPool
      fetchWithTimeout('/api/now-playing')
        .then((r) => (r.ok ? r.json() : Promise.reject(new Error('no api'))))
        .then((data) => {
          if (data?.playing && data?.title) {
            setTrack(data.title, data.artist || 'Navidrome', true);
          }
          if (data?.url) {
            const link = nowPanel.querySelector('.now-player-link');
            if (link) link.href = data.url;
          }
        })
        .catch(() => {});

      const w = cfg?.weather;
      if (w?.latitude != null && w?.longitude != null) {
        const cacheKey = `twilight-weather:${w.city || 'city'}`;
        const weatherText = (code) => {
          if (code === 0) return '晴';
          if (code <= 3) return code === 1 ? '晴间多云' : code === 2 ? '多云' : '阴';
          if (code === 45 || code === 48) return '雾';
          if (code >= 51 && code <= 57) return '细雨';
          if (code >= 61 && code <= 67) return '雨';
          if (code >= 71 && code <= 77) return '雪';
          if (code >= 80 && code <= 82) return '阵雨';
          if (code >= 95) return '雷雨';
          return '多云';
        };
        const applyWeather = (text) => setField('sky', text);

        // Use 15-min session cache so page transitions stay instant
        let cached = null;
        try {
          const raw = sessionStorage.getItem(cacheKey);
          if (raw) {
            const obj = JSON.parse(raw);
            if (Date.now() - obj.ts < 15 * 60 * 1000) cached = obj.text;
          }
        } catch { }

        if (cached) {
          applyWeather(cached);
        } else {
          const url = `https://api.open-meteo.com/v1/forecast?latitude=${w.latitude}&longitude=${w.longitude}&current=temperature_2m,weather_code&daily=sunset&timezone=Asia%2FShanghai&forecast_days=1`;
          fetchWithTimeout(url)
            .then((r) => (r.ok ? r.json() : Promise.reject(new Error('weather failed'))))
            .then((data) => {
              const temp = Math.round(data?.current?.temperature_2m);
              const desc = weatherText(data?.current?.weather_code);
              const sunsetRaw = data?.daily?.sunset?.[0] || '';
              const sunsetTime = sunsetRaw.includes('T') ? sunsetRaw.split('T')[1].slice(0, 5) : '';
              const text = `${w.city || ''} · ${desc}${Number.isFinite(temp) ? ` ${temp}°C` : ''}${sunsetTime ? ` · 日落 ${sunsetTime}` : ''}`;
              applyWeather(text);
              try { sessionStorage.setItem(cacheKey, JSON.stringify({ ts: Date.now(), text })); } catch { }
            })
            .catch(() => {
              if (w.fallback) applyWeather(w.fallback);
            });
        }
      }
    }

    // Homepage scroll-linked choreography & starlight ribbon
    const atmosphereMain = $('.home-main');
    if (atmosphereMain && hero) {
      let atmosphereFrame = 0;
      const scrollHeads = [...atmosphereMain.querySelectorAll('.section-head')];
      const scrollBio = atmosphereMain.querySelector('.bio');
      const scrollProfile = atmosphereMain.querySelector('.profile');
      const scrollNowCards = [...atmosphereMain.querySelectorAll('.now-card')];
      const scrollSteps = [...atmosphereMain.querySelectorAll('#journey .step')];

      const homeRibbon = document.createElement('div');
      homeRibbon.id = 'home-progress';
      homeRibbon.setAttribute('aria-hidden', 'true');
      document.body.append(homeRibbon);

      function paintAtmosphere() {
        atmosphereFrame = 0;
        const y = Math.max(0, window.scrollY);
        const total = Math.max(document.documentElement.scrollHeight - window.innerHeight, 1);
        homeRibbon.style.width = Math.min(100, (y / total) * 100).toFixed(2) + '%';

        if (motion.matches) {
          ['--mist-a', '--mist-b'].forEach((k) => atmosphereMain.style.removeProperty(k));
          ['--hero-y', '--sky-y', '--stars-y', '--hero-opacity', '--hero-scale', '--hero-blur'].forEach((k) => hero.style.removeProperty(k));
          scrollHeads.forEach((h) => {
            h.style.removeProperty('--head-y');
            h.querySelector('.kicker')?.style.removeProperty('--kicker-ls');
            h.querySelector('.kicker')?.style.removeProperty('--kicker-x');
            h.querySelector('h2')?.style.removeProperty('--title-x');
            h.querySelector('h2')?.style.removeProperty('--title-s');
            h.querySelector('p')?.style.removeProperty('--sub-x');
            h.querySelector('p')?.style.removeProperty('--sub-y');
          });
          scrollBio?.style.removeProperty('--bio-y');
          scrollBio?.querySelector('h3')?.style.removeProperty('--bio-hx');
          scrollBio?.querySelector('p')?.style.removeProperty('--bio-px');
          scrollProfile?.style.removeProperty('--profile-y');
          scrollNowCards.forEach((c) => { c.style.removeProperty('--card-y'); c.querySelector('p')?.style.removeProperty('--card-py'); });
          scrollSteps.forEach((c) => { c.style.removeProperty('--step-y'); c.querySelector('h3')?.style.removeProperty('--step-hx'); });
          return;
        }
        const vh = window.innerHeight || 1;
        const t = Math.min(y / Math.max(hero.offsetHeight, 1), 1);
        atmosphereMain.style.setProperty('--mist-a', Math.min(y * 0.04, 150).toFixed(1) + 'px');
        atmosphereMain.style.setProperty('--mist-b', -Math.min(y * 0.025, 110).toFixed(1) + 'px');
        hero.style.setProperty('--hero-y', (-t * 68).toFixed(1) + 'px');
        hero.style.setProperty('--hero-scale', (1 - t * 0.08).toFixed(3));
        hero.style.setProperty('--sky-y', (t * 36).toFixed(1) + 'px');
        hero.style.setProperty('--stars-y', (t * 18).toFixed(1) + 'px');
        hero.style.setProperty('--hero-opacity', Math.max(0, 1 - t * 0.85).toFixed(3));

        for (let i = 0; i < scrollHeads.length; i++) {
          const head = scrollHeads[i];
          const r = head.getBoundingClientRect();
          const p = Math.max(-1, Math.min(1, (r.top + r.height * 0.5 - vh * 0.5) / (vh * 0.72)));
          const focus = 1 - Math.abs(p);
          const dir = i % 2 === 0 ? 1 : -1;
          head.style.setProperty('--head-y', (p * 34).toFixed(1) + 'px');
          const kicker = head.querySelector('.kicker');
          if (kicker) {
            kicker.style.setProperty('--kicker-x', (-p * 18 * dir).toFixed(1) + 'px');
          }
          const h2 = head.querySelector('h2');
          if (h2) {
            h2.style.setProperty('--title-x', (p * 30 * dir).toFixed(1) + 'px');
            h2.style.setProperty('--title-s', (0.96 + focus * 0.06).toFixed(3));
          }
          const sub = head.querySelector('p');
          if (sub) {
            sub.style.setProperty('--sub-x', (-p * 24 * dir).toFixed(1) + 'px');
            sub.style.setProperty('--sub-y', (-p * 12).toFixed(1) + 'px');
          }
        }
        if (scrollBio && scrollProfile) {
          const r = scrollBio.getBoundingClientRect();
          const p = Math.max(-1, Math.min(1, (r.top + r.height * 0.5 - vh * 0.5) / (vh * 0.78)));
          scrollBio.style.setProperty('--bio-y', (p * 42).toFixed(1) + 'px');
          scrollBio.querySelector('h3')?.style.setProperty('--bio-hx', (p * -22).toFixed(1) + 'px');
          scrollBio.querySelector('p')?.style.setProperty('--bio-px', (p * 18).toFixed(1) + 'px');
          scrollProfile.style.setProperty('--profile-y', (-p * 28).toFixed(1) + 'px');
        }
        scrollSteps.forEach((step, i) => {
          const r = step.getBoundingClientRect();
          const p = Math.max(-1, Math.min(1, (r.top + r.height * 0.5 - vh * 0.5) / (vh * 0.85)));
          step.style.setProperty('--step-y', (p * (i - 1) * 20).toFixed(1) + 'px');
          step.querySelector('h3')?.style.setProperty('--step-hx', (p * (i % 2 === 0 ? 14 : -14)).toFixed(1) + 'px');
        });
        scrollNowCards.forEach((card, i) => {
          const r = card.getBoundingClientRect();
          const p = Math.max(-1, Math.min(1, (r.top + r.height * 0.5 - vh * 0.5) / (vh * 0.85)));
          // Gentle, orderly wave-like drift instead of chaotic opposing jumps
          card.style.setProperty('--card-y', (p * (12 + i * 4)).toFixed(1) + 'px');
          card.querySelector('p')?.style.setProperty('--card-py', (p * 5).toFixed(1) + 'px');
        });
      }
      function scheduleAtmosphere() {
        if (!atmosphereFrame) atmosphereFrame = requestAnimationFrame(paintAtmosphere);
      }
      on(window, 'scroll', scheduleAtmosphere, { passive: true });
      on(window, 'resize', scheduleAtmosphere);
      on(motion, 'change', scheduleAtmosphere);
      pageCleanup.push(() => { if (atmosphereFrame) cancelAnimationFrame(atmosphereFrame); });
      scheduleAtmosphere();
    }

    // Journey glowing timeline draw-in
    const journeyLine = $('#journey .journey');
    if (journeyLine) {
      if (motion.matches || !('IntersectionObserver' in window)) {
        journeyLine.classList.add('lit');
      } else {
        const lineObserver = new IntersectionObserver((entries) => {
          if (entries.some((entry) => entry.isIntersecting)) {
            journeyLine.classList.add('lit');
            lineObserver.disconnect();
          }
        }, { threshold: 0.2 });
        lineObserver.observe(journeyLine);
        pageCleanup.push(() => lineObserver.disconnect());
      }
    }

    // Spotlight & subtle 3D tilt + magnetic primary buttons
    if (matchMedia('(hover: hover) and (pointer: fine)').matches) {
      document.querySelectorAll('#notes .card, .now-card').forEach((card) => {
        if (card.querySelector('.spotlight')) return;
        const layer = document.createElement('span');
        layer.className = 'spotlight';
        layer.setAttribute('aria-hidden', 'true');
        card.append(layer);
        let frame = 0, x = 0, y = 0, rx = 0, ry = 0;
        on(card, 'pointermove', (event) => {
          if (motion.matches) return;
          const rect = card.getBoundingClientRect();
          x = event.clientX - rect.left;
          y = event.clientY - rect.top;
          rx = ((y / rect.height) - 0.5) * -6;
          ry = ((x / rect.width) - 0.5) * 6;
          if (!frame) {
            frame = requestAnimationFrame(() => {
              card.style.setProperty('--spot-x', x + 'px');
              card.style.setProperty('--spot-y', y + 'px');
              card.style.setProperty('--spot', '.15');
              card.style.setProperty('--tilt-x', rx.toFixed(2) + 'deg');
              card.style.setProperty('--tilt-y', ry.toFixed(2) + 'deg');
              frame = 0;
            });
          }
        });
        on(card, 'pointerleave', () => {
          if (frame) cancelAnimationFrame(frame);
          frame = 0;
          card.style.removeProperty('--spot');
          card.style.removeProperty('--tilt-x');
          card.style.removeProperty('--tilt-y');
        });
      });

      document.querySelectorAll('.btn.primary').forEach((btn) => {
        on(btn, 'pointermove', (e) => {
          if (motion.matches) return;
          const r = btn.getBoundingClientRect();
          const dx = (e.clientX - (r.left + r.width / 2)) * 0.16;
          const dy = (e.clientY - (r.top + r.height / 2)) * 0.22;
          btn.style.transform = `translate(${dx.toFixed(1)}px, ${dy.toFixed(1)}px)`;
        });
        on(btn, 'pointerleave', () => { btn.style.transform = ''; });
      });
    }
  }

  // Persistent background music (かたわれ時 / 黄昏之时) — bound once across View Transitions
  function initBgm() {
    if (window.__twilightBgmBound) return;
    const audio = $('#bgm-audio');
    const toggle = $('#bgm-toggle');
    if (!audio || !toggle) return;
    window.__twilightBgmBound = true;

    const KEY = 'twilight-bgm';
    audio.volume = 0.36;

    const syncUI = () => {
      const playing = !audio.paused && !audio.ended;
      toggle.classList.toggle('is-playing', playing);
      toggle.setAttribute('aria-pressed', String(playing));
      toggle.setAttribute('aria-label', playing ? '暂停背景音乐：かたわれ時 (黄昏之时)' : '播放背景音乐：かたわれ時 (黄昏之时)');
    };

    const isUserPaused = () => {
      try { return localStorage.getItem(KEY) === 'paused'; } catch { return false; }
    };
    const setUserPaused = (paused) => {
      try { localStorage.setItem(KEY, paused ? 'paused' : 'playing'); } catch { }
    };

    audio.addEventListener('play', syncUI);
    audio.addEventListener('pause', syncUI);

    let armed = false;
    const disarm = () => {
      if (!armed) return;
      armed = false;
      document.removeEventListener('pointerdown', resumeOnInteract, true);
      document.removeEventListener('keydown', resumeOnInteract, true);
    };
    const IGNORED_KEYS = new Set(['Tab', 'Shift', 'Control', 'Alt', 'Meta', 'Escape', 'ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight']);
    const resumeOnInteract = (e) => {
      if (e.type === 'keydown' && IGNORED_KEYS.has(e.key)) {
        return;
      }
      if (e.target?.closest?.('#bgm-toggle')) {
        disarm();
        return;
      }
      if (e.target?.closest?.('a[target="_blank"], a[href^="https://music."], a[href^="http://music."]')) {
        return;
      }
      disarm();
      if (isUserPaused() || !audio.paused) return;
      audio.play().catch(() => { });
    };
    const arm = () => {
      if (armed || isUserPaused()) return;
      armed = true;
      document.addEventListener('pointerdown', resumeOnInteract, true);
      document.addEventListener('keydown', resumeOnInteract, true);
    };

    toggle.addEventListener('click', () => {
      disarm();
      if (audio.paused) {
        setUserPaused(false);
        audio.play().catch(() => { });
      } else {
        setUserPaused(true);
        audio.pause();
      }
    });

    syncUI();
    if (!isUserPaused()) {
      audio.play().catch(arm);
    }
  }

  let bootstrapped = false;
  let lastBootUrl = '';
  let lastBootAt = 0;
  const runBootstrap = () => {
    const now = Date.now();
    if (lastBootUrl === location.href && now - lastBootAt < 250) return;
    lastBootUrl = location.href;
    lastBootAt = now;
    bootstrapped = true;
    initBgm();
    initSite();
  };
  document.addEventListener('astro:page-load', runBootstrap);
  if (document.readyState !== 'loading') {
    setTimeout(() => { if (!bootstrapped) runBootstrap(); }, 0);
  }
})();
