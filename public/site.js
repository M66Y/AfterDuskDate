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

    // Theme toggle (every fresh visit defaults to 'dusk' / 黄昏之时; manual switch lives only in memory for current tab)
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
        const mode = document.body.classList.contains('dusk') ? 'dusk' : 'star';
        window.__twilightTheme = mode;
        try {
          sessionStorage.setItem('twilight-theme', mode);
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

    // Privacy-safe page hit tracking for public pages (skips /stats, /owner and 404)
    trackPageHit();

    // Public Observatory (/stats/), Private Owner Console (/owner/), Private Briefing (/news/)
    if ($('#stats-root')) {
      initStatsPage();
    }
    if ($('#owner-root')) {
      initOwnerPage();
    }
    if ($('#news-root')) {
      initNewsPage();
    }
  }

  function trackPageHit() {
    const rawPath = location.pathname.replace(/\/$/, '') || '/';
    let pagePath = rawPath;
    try { pagePath = decodeURIComponent(rawPath); } catch { }
    const isPublic = pagePath === '/' || pagePath === '/archive' || pagePath.startsWith('/notes/');
    if (!isPublic) return;
    if (document.title.includes('404')) return;
    const now = Date.now();
    const prev = window.__twilightLastHit;
    if (prev && prev.page === pagePath && now - prev.ts < 15000) return;
    window.__twilightLastHit = { page: pagePath, ts: now };
    fetch('/api/hit', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ page: pagePath }),
      keepalive: true,
    }).catch(() => { });
  }

  function fmtCount(n) {
    const num = Number(n);
    return Number.isFinite(num) ? num.toLocaleString('zh-CN') : '--';
  }

  function renderStatsSvgChart(container, series, gradId = 'stats-pv-area') {
    if (!container) return;
    if (!Array.isArray(series) || !series.length) {
      const p = document.createElement('p');
      p.className = 'stats-empty';
      p.textContent = '暂无访问趋势数据';
      container.replaceChildren(p);
      return;
    }
    const NS = 'http://www.w3.org/2000/svg';
    const svgEl = (tag, attrs = {}) => {
      const node = document.createElementNS(NS, tag);
      Object.entries(attrs).forEach(([k, v]) => node.setAttribute(k, String(v)));
      return node;
    };
    const W = 560, H = 220;
    const padL = 38, padR = 18, padT = 18, padB = 34;
    const innerW = W - padL - padR;
    const innerH = H - padT - padB;
    const maxVal = Math.max(4, ...series.map((d) => Math.max(Number(d.pv) || 0, Number(d.uv) || 0)));
    const ceilMax = Math.ceil(maxVal / 4) * 4;
    const xAt = (i) => (series.length === 1 ? padL + innerW / 2 : padL + (i / (series.length - 1)) * innerW);
    const yAt = (v) => padT + innerH - (Math.max(0, Number(v) || 0) / ceilMax) * innerH;

    const svg = svgEl('svg', {
      class: 'stats-svg',
      viewBox: `0 0 ${W} ${H}`,
      role: 'img',
      'aria-label': `近 ${series.length} 天 PV 与 UV 趋势折线图`,
    });

    const defs = svgEl('defs');
    const grad = svgEl('linearGradient', { id: gradId, x1: '0', y1: '0', x2: '0', y2: '1' });
    grad.append(
      svgEl('stop', { offset: '0%', 'stop-color': '#c83e54', 'stop-opacity': '0.24' }),
      svgEl('stop', { offset: '100%', 'stop-color': '#c83e54', 'stop-opacity': '0.01' })
    );
    defs.append(grad);
    svg.append(defs);

    for (let step = 0; step <= 4; step++) {
      const val = Math.round((ceilMax * step) / 4);
      const y = yAt(val);
      svg.append(svgEl('line', {
        x1: padL, y1: y.toFixed(1), x2: W - padR, y2: y.toFixed(1),
        stroke: 'rgba(32, 40, 64, 0.11)', 'stroke-width': '1',
        'stroke-dasharray': step === 0 ? '' : '3 3',
      }));
      const label = svgEl('text', {
        x: padL - 8, y: (y + 4).toFixed(1),
        'text-anchor': 'end', fill: '#6b748d', 'font-size': '11',
      });
      label.textContent = String(val);
      svg.append(label);
    }

    const pvPts = series.map((d, i) => [xAt(i), yAt(d.pv)]);
    const uvPts = series.map((d, i) => [xAt(i), yAt(d.uv)]);
    const lineD = (pts) => pts.map((p, i) => `${i === 0 ? 'M' : 'L'}${p[0].toFixed(1)} ${p[1].toFixed(1)}`).join(' ');
    const areaD = `${lineD(pvPts)} L${pvPts[pvPts.length - 1][0].toFixed(1)} ${(padT + innerH).toFixed(1)} L${pvPts[0][0].toFixed(1)} ${(padT + innerH).toFixed(1)} Z`;

    svg.append(svgEl('path', { d: areaD, fill: `url(#${gradId})` }));
    svg.append(svgEl('path', {
      d: lineD(pvPts), fill: 'none', stroke: '#c83e54', 'stroke-width': '2.3',
      'stroke-linecap': 'round', 'stroke-linejoin': 'round',
    }));
    svg.append(svgEl('path', {
      d: lineD(uvPts), fill: 'none', stroke: '#3d6fb6', 'stroke-width': '2',
      'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'stroke-dasharray': '5 3',
    }));

    const labelStep = series.length > 12 ? 5 : 1;
    const dotRadius = series.length > 12 ? '2.8' : '4';

    series.forEach((d, i) => {
      const [px, py] = pvPts[i];
      const [ux, uy] = uvPts[i];
      const dotPv = svgEl('circle', { cx: px.toFixed(1), cy: py.toFixed(1), r: dotRadius, fill: '#c83e54', stroke: '#fff', 'stroke-width': '1.4' });
      const titlePv = svgEl('title');
      titlePv.textContent = `${d.day} · PV ${d.pv} / UV ${d.uv}`;
      dotPv.append(titlePv);
      svg.append(dotPv);

      const dotUv = svgEl('circle', { cx: ux.toFixed(1), cy: uy.toFixed(1), r: series.length > 12 ? '2.4' : '3.5', fill: '#3d6fb6', stroke: '#fff', 'stroke-width': '1.2' });
      const titleUv = svgEl('title');
      titleUv.textContent = `${d.day} · UV ${d.uv}`;
      dotUv.append(titleUv);
      svg.append(dotUv);

      if (i % labelStep === 0 || i === series.length - 1) {
        const xLbl = svgEl('text', {
          x: px.toFixed(1), y: (H - 10).toFixed(1),
          'text-anchor': 'middle', fill: '#545e78', 'font-size': '10.5',
        });
        xLbl.textContent = d.label || d.day.slice(5);
        svg.append(xLbl);
      }
    });

    container.replaceChildren(svg);
  }

  function renderStatsTrackList(listEl, tracks, emptyText = '暂时还没有播放排行数据') {
    if (!listEl) return;
    if (!Array.isArray(tracks) || !tracks.length) {
      const li = document.createElement('li');
      li.className = 'stats-empty';
      li.textContent = emptyText;
      listEl.replaceChildren(li);
      return;
    }
    const nodes = tracks.map((t, idx) => {
      const li = document.createElement('li');
      li.className = 'stats-track-item';
      const rank = document.createElement('span');
      rank.className = 'stats-rank';
      rank.textContent = String(idx + 1);
      const meta = document.createElement('div');
      meta.className = 'stats-track-meta';
      const title = document.createElement('span');
      title.className = 'stats-track-title';
      title.textContent = t.title || '未知曲目';
      const artist = document.createElement('span');
      artist.className = 'stats-track-artist';
      artist.textContent = t.artist || '未知歌手';
      meta.append(title, artist);
      const badge = document.createElement('span');
      badge.className = 'stats-play-badge';
      badge.textContent = `${fmtCount(t.play_count)} 次`;
      li.append(rank, meta, badge);
      return li;
    });
    listEl.replaceChildren(...nodes);
  }

  function initStatsPage() {
    const setText = (sel, text) => {
      const el = $(sel);
      if (el) el.textContent = String(text);
    };

    const loadPublicStats = async () => {
      try {
        const resp = await fetchWithTimeout('/api/stats', { cache: 'no-store' });
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
        const data = await resp.json();
        if (!data?.ok) throw new Error('invalid payload');

        setText('#stats-updated', `最近更新：${data.updated_at || '--'}`);
        const main = data.main || {};
        setText('#kpi-pv', fmtCount(main.total_pv));
        setText(
          '#kpi-pv-sub',
          `今日 ${fmtCount(main.today_pv)} PV · ${fmtCount(main.today_uv)} UV（累计 ${fmtCount(main.total_uv)} UV）`
        );
        setText('#kpi-comments', fmtCount(main.total_comments));

        const music = data.music || {};
        if (music.available) {
          setText('#kpi-music-plays', `${fmtCount(music.total_plays)} 次播放`);
          setText(
            '#kpi-music-sub',
            `曲目 ${fmtCount(music.songs)} · 专辑 ${fmtCount(music.albums)} · 艺人 ${fmtCount(music.artists)}`
          );
        } else {
          setText('#kpi-music-plays', '等待采集');
          setText('#kpi-music-sub', 'Navidrome 统计尚未生成快照');
        }
        setText(
          '#stats-music-7d',
          `近 7 天音乐站页面访问 ${fmtCount(music.music_hits_7d)} · 音频播放流 ${fmtCount(music.stream_hits_7d)}`
        );

        const sys = data.system || {};
        if (sys.available) {
          setText('#kpi-uptime', sys.uptime_str || '--');
          setText('#kpi-services-sub', `核心服务 ${sys.core_services_ok} / ${sys.core_services_total} 在线`);
        } else {
          setText('#kpi-uptime', '等待采集');
          setText('#kpi-services-sub', '定时采集器尚未运行');
        }

        renderStatsSvgChart($('#stats-chart'), main.series_7d || [], 'stats-pv-area-7d');
        renderStatsTrackList($('#stats-top-tracks'), music.top_tracks || []);
      } catch {
        setText('#stats-updated', '暂未连接到 RK3566 观测接口（本地预览模式）');
        renderStatsSvgChart($('#stats-chart'), [], 'stats-pv-area-7d');
        renderStatsTrackList($('#stats-top-tracks'), [], '未连接线上统计接口');
      }
    };

    const refreshBtn = $('#stats-refresh');
    if (refreshBtn) on(refreshBtn, 'click', loadPublicStats);
    loadPublicStats();
  }

  function initOwnerPage() {
    const TOKEN_KEY = 'twilight-stats-token';
    const gate = $('#owner-gate');
    const app = $('#owner-app');
    const loginForm = $('#owner-login-form');
    const tokenInput = $('#owner-token-input');
    const loginBtn = $('#owner-login-btn');
    const authStatus = $('#owner-auth-status');
    const commentMsg = $('#owner-comment-msg');
    const filterInput = $('#owner-visit-filter');

    let latestData = null;
    let activeTab = 'main';

    const setText = (sel, text) => {
      const el = $(sel);
      if (el) el.textContent = String(text);
    };
    const setBar = (sel, pct) => {
      const el = $(sel);
      if (el) el.style.width = `${Math.max(0, Math.min(100, Number(pct) || 0)).toFixed(1)}%`;
    };
    const setStatus = (el, msg, kind = '') => {
      if (!el) return;
      el.textContent = msg;
      el.classList.toggle('is-error', kind === 'error');
      el.classList.toggle('is-ok', kind === 'ok');
    };
    const getToken = () => {
      try { return sessionStorage.getItem(TOKEN_KEY) || ''; } catch { return ''; }
    };
    const setToken = (tok) => {
      try {
        if (tok) sessionStorage.setItem(TOKEN_KEY, tok);
        else sessionStorage.removeItem(TOKEN_KEY);
      } catch { }
    };

    const makeIpGeoCell = (geo, isp) => {
      const td = document.createElement('td');
      const wrap = document.createElement('div');
      wrap.className = 'owner-geo-cell';
      const g = document.createElement('span');
      g.textContent = geo || '未知地区';
      wrap.append(g);
      if (isp) {
        const s = document.createElement('span');
        s.className = 'owner-isp';
        s.textContent = isp;
        wrap.append(s);
      }
      td.append(wrap);
      return td;
    };

    const renderVisitTables = () => {
      if (!latestData) return;
      const q = (filterInput?.value || '').trim().toLowerCase();
      const matchQuery = (parts) => !q || parts.join(' ').toLowerCase().includes(q);

      const mainVisits = (latestData.recent_visits || []).filter((v) =>
        matchQuery([v.label, v.ip, v.geo, v.isp, v.page, v.device])
      );
      setText('#tab-count-main', String(mainVisits.length));
      const mainBody = $('#owner-visits-main');
      if (mainBody) {
        if (!mainVisits.length) {
          const tr = document.createElement('tr');
          const td = document.createElement('td');
          td.colSpan = 5;
          td.className = 'stats-empty';
          td.textContent = q ? '没有匹配筛选条件的主站访客记录' : '暂无主站访客记录';
          tr.append(td);
          mainBody.replaceChildren(tr);
        } else {
          mainBody.replaceChildren(...mainVisits.map((v) => {
            const tr = document.createElement('tr');
            const tdT = document.createElement('td');
            tdT.textContent = v.label || '--';
            const tdIp = document.createElement('td');
            const code = document.createElement('code');
            code.className = 'owner-ip-code';
            code.textContent = v.ip || '--';
            tdIp.append(code);
            const tdGeo = makeIpGeoCell(v.geo, v.isp);
            const tdPage = document.createElement('td');
            tdPage.textContent = v.page || '/';
            const tdDev = document.createElement('td');
            tdDev.textContent = v.device || '未知设备';
            tr.append(tdT, tdIp, tdGeo, tdPage, tdDev);
            return tr;
          }));
        }
      }

      const musicVisits = (latestData.music_visits || []).filter((v) =>
        matchQuery([v.label, v.ip, v.geo, v.isp, v.kind, String(v.status), v.device])
      );
      setText('#tab-count-music', String(musicVisits.length));
      const musicBody = $('#owner-visits-music');
      if (musicBody) {
        if (!musicVisits.length) {
          const tr = document.createElement('tr');
          const td = document.createElement('td');
          td.colSpan = 6;
          td.className = 'stats-empty';
          td.textContent = q ? '没有匹配筛选条件的音乐站访客记录' : '暂无音乐站访客记录（等待下一次采集）';
          tr.append(td);
          musicBody.replaceChildren(tr);
        } else {
          musicBody.replaceChildren(...musicVisits.map((v) => {
            const tr = document.createElement('tr');
            const tdT = document.createElement('td');
            tdT.textContent = v.label || '--';
            const tdIp = document.createElement('td');
            const code = document.createElement('code');
            code.className = 'owner-ip-code';
            code.textContent = v.ip || '--';
            tdIp.append(code);
            const tdGeo = makeIpGeoCell(v.geo, v.isp);
            const tdKind = document.createElement('td');
            tdKind.textContent = v.kind || '访问';
            const tdSt = document.createElement('td');
            tdSt.className = 'num';
            tdSt.textContent = v.status ? String(v.status) : '--';
            const tdDev = document.createElement('td');
            tdDev.textContent = v.device || '未知设备';
            tr.append(tdT, tdIp, tdGeo, tdKind, tdSt, tdDev);
            return tr;
          }));
        }
      }
    };

    const deleteComment = async (id, btn) => {
      const token = getToken();
      if (!token) return;
      if (!window.confirm(`确定要永久删除留言 #${id} 吗？删除后无法恢复。`)) return;
      if (btn) btn.disabled = true;
      setStatus(commentMsg, '', '');
      try {
        const resp = await fetchWithTimeout(`/api/owner/comments/${id}`, {
          method: 'DELETE',
          headers: { Authorization: `Bearer ${token}` },
        });
        const data = await resp.json().catch(() => ({}));
        if (resp.ok && data?.ok) {
          setStatus(commentMsg, `已删除留言 #${id}。`, 'ok');
          loadOverview(token, true);
        } else if (resp.status === 401) {
          lockConsole('登录态已失效，请重新输入口令。');
        } else {
          setStatus(commentMsg, `删除失败（HTTP ${resp.status}）。`, 'error');
        }
      } catch {
        setStatus(commentMsg, '网络异常，删除失败。', 'error');
      } finally {
        if (btn) btn.disabled = false;
      }
    };

    const renderOverview = (data) => {
      latestData = data;
      if (gate) gate.hidden = true;
      if (app) app.hidden = false;

      setText('#owner-updated', `刷新时间：${data.updated_at || '--'}`);
      setText('#owner-collected', `后台快照：${data.collected_at || '--'}`);

      const main = data.main || {};
      const md = data.music_detail || {};
      const sy = data.system_detail || {};

      setText('#o-kpi-pv', `${fmtCount(main.total_pv)} PV`);
      setText(
        '#o-kpi-pv-sub',
        `今日 ${fmtCount(main.today_pv)} PV · ${fmtCount(main.today_uv)} UV（累计 ${fmtCount(main.total_uv)} UV）`
      );
      setText('#o-kpi-ips', fmtCount(main.unique_ips_7d));
      setText('#o-kpi-music', `${fmtCount(md.music_hits_7d)} 访问 / ${fmtCount(md.stream_hits_7d)} 播放流`);
      setText(
        '#o-kpi-music-sub',
        `曲目 ${fmtCount(md.songs)} · 累计播放 ${fmtCount(md.total_plays)} 次`
      );
      setText('#o-kpi-uptime', sy.uptime_str || '等待采集');
      setText(
        '#o-kpi-hw-sub',
        `温度 ${sy.cpu_temp_c != null ? sy.cpu_temp_c + '°C' : '--'} · 内存 ${sy.mem_pct ?? '--'}% · 磁盘 ${sy.disk_pct ?? '--'}%`
      );

      // 30d SVG chart
      renderStatsSvgChart($('#owner-chart-30d'), main.series_30d || [], 'owner-pv-area-30d');

      // Geo distribution Top 10
      const geoEl = $('#owner-geo-list');
      if (geoEl) {
        const geos = data.geo_summary || [];
        if (!geos.length) {
          const li = document.createElement('li');
          li.className = 'stats-empty';
          li.textContent = '暂无地区分布数据';
          geoEl.replaceChildren(li);
        } else {
          const maxHits = Math.max(1, ...geos.map((g) => Number(g.hits) || 0));
          geoEl.replaceChildren(...geos.map((g) => {
            const li = document.createElement('li');
            li.className = 'owner-geo-row';
            const head = document.createElement('div');
            head.className = 'owner-geo-head';
            const name = document.createElement('span');
            name.className = 'owner-geo-name';
            name.textContent = g.geo || '未知地区';
            const count = document.createElement('span');
            count.className = 'owner-geo-count';
            count.textContent = `${fmtCount(g.hits)} 次 · ${fmtCount(g.unique_ips)} IP`;
            head.append(name, count);
            const bar = document.createElement('div');
            bar.className = 'stats-bar';
            const fill = document.createElement('i');
            fill.style.width = `${Math.max(4, ((Number(g.hits) || 0) / maxHits) * 100).toFixed(1)}%`;
            bar.append(fill);
            li.append(head, bar);
            return li;
          }));
        }
      }

      // Visitor IP & Geo tables
      renderVisitTables();

      // Comments moderation
      const comments = data.comments || [];
      setText('#owner-comments-count', `${fmtCount(main.total_comments)} 条`);
      const cList = $('#owner-comments-list');
      if (cList) {
        if (!comments.length) {
          const li = document.createElement('li');
          li.className = 'stats-empty';
          li.textContent = '暂无留言';
          cList.replaceChildren(li);
        } else {
          cList.replaceChildren(...comments.map((c) => {
            const li = document.createElement('li');
            li.className = 'stats-comment-item';
            const head = document.createElement('div');
            head.className = 'owner-comment-head';
            const left = document.createElement('div');
            const meta = document.createElement('div');
            meta.className = 'stats-comment-meta';
            const author = document.createElement('strong');
            author.textContent = `#${c.id} ${c.name || '旅人'}`;
            const info = document.createElement('span');
            info.textContent = `${c.page} · ${c.label}`;
            meta.append(author, info);
            left.append(meta);
            if (c.ip || c.geo) {
              const ipLine = document.createElement('span');
              ipLine.className = 'owner-comment-ip';
              ipLine.textContent = [c.ip, c.geo].filter(Boolean).join(' · ');
              left.append(ipLine);
            }
            const delBtn = document.createElement('button');
            delBtn.type = 'button';
            delBtn.className = 'owner-del-btn';
            delBtn.textContent = '删除';
            delBtn.addEventListener('click', () => deleteComment(c.id, delBtn));
            head.append(left, delBtn);

            const body = document.createElement('p');
            body.className = 'stats-comment-body';
            body.textContent = c.message || '';
            li.append(head, body);
            return li;
          }));
        }
      }

      // Top 15 pages
      const pagesBody = $('#owner-top-pages');
      if (pagesBody) {
        const rows = data.top_pages || [];
        if (!rows.length) {
          const tr = document.createElement('tr');
          const td = document.createElement('td');
          td.colSpan = 3;
          td.className = 'stats-empty';
          td.textContent = '暂无页面访问数据';
          tr.append(td);
          pagesBody.replaceChildren(tr);
        } else {
          pagesBody.replaceChildren(...rows.map((r) => {
            const tr = document.createElement('tr');
            const tdP = document.createElement('td');
            tdP.textContent = r.page;
            const tdTot = document.createElement('td');
            tdTot.className = 'num';
            tdTot.textContent = fmtCount(r.total_pv);
            const td7 = document.createElement('td');
            td7.className = 'num';
            td7.textContent = fmtCount(r.pv_7d);
            tr.append(tdP, tdTot, td7);
            return tr;
          }));
        }
      }

      // Navidrome users
      const usersBody = $('#owner-music-users');
      if (usersBody) {
        const users = md.users || [];
        if (!users.length) {
          const tr = document.createElement('tr');
          const td = document.createElement('td');
          td.colSpan = 4;
          td.className = 'stats-empty';
          td.textContent = '暂无账号数据';
          tr.append(td);
          usersBody.replaceChildren(tr);
        } else {
          usersBody.replaceChildren(...users.map((u) => {
            const tr = document.createElement('tr');
            const tdN = document.createElement('td');
            tdN.textContent = u.name && u.name !== u.user_name ? `${u.user_name} (${u.name})` : u.user_name;
            const tdR = document.createElement('td');
            const pill = document.createElement('span');
            pill.className = `stats-role-pill ${u.is_admin ? 'is-admin' : ''}`;
            pill.textContent = u.is_admin ? '管理员' : '普通用户';
            tdR.append(pill);
            const tdL = document.createElement('td');
            tdL.textContent = u.last_login || '--';
            const tdA = document.createElement('td');
            tdA.textContent = u.last_access || '--';
            tr.append(tdN, tdR, tdL, tdA);
            return tr;
          }));
        }
      }

      // Recent plays
      const recentEl = $('#owner-recent-plays');
      if (recentEl) {
        const plays = md.recent_plays || [];
        if (!plays.length) {
          const li = document.createElement('li');
          li.className = 'stats-empty';
          li.textContent = '暂无播放记录';
          recentEl.replaceChildren(li);
        } else {
          recentEl.replaceChildren(...plays.map((p) => {
            const li = document.createElement('li');
            li.className = 'stats-recent-item';
            const title = document.createElement('span');
            title.className = 'stats-track-title';
            title.textContent = `${p.title || '未知曲目'} · ${p.artist || '未知歌手'}`;
            const meta = document.createElement('div');
            meta.className = 'stats-recent-meta';
            const left = document.createElement('span');
            left.textContent = p.album || '';
            const right = document.createElement('span');
            right.textContent = `${fmtCount(p.play_count)} 次 · ${p.play_date || '--'}`;
            meta.append(left, right);
            li.append(title, meta);
            return li;
          }));
        }
      }

      // Music Nginx 7d + Top 10
      setText('#owner-music-errors', `4xx: ${fmtCount(md.nginx_music_4xx_7d)} · 5xx: ${fmtCount(md.nginx_music_5xx_7d)}`);
      const ngBody = $('#owner-music-nginx');
      if (ngBody) {
        const rows = md.nginx_music_7d || [];
        if (!rows.length) {
          const tr = document.createElement('tr');
          const td = document.createElement('td');
          td.colSpan = 4;
          td.className = 'stats-empty';
          td.textContent = '暂无日志汇总';
          tr.append(td);
          ngBody.replaceChildren(tr);
        } else {
          ngBody.replaceChildren(...rows.map((r) => {
            const tr = document.createElement('tr');
            const tdD = document.createElement('td');
            tdD.textContent = r.day;
            const tdP = document.createElement('td');
            tdP.className = 'num';
            tdP.textContent = fmtCount(r.page);
            const tdL = document.createElement('td');
            tdL.className = 'num';
            tdL.textContent = fmtCount(r.login);
            const tdS = document.createElement('td');
            tdS.className = 'num';
            tdS.textContent = fmtCount(r.stream);
            tr.append(tdD, tdP, tdL, tdS);
            return tr;
          }));
        }
      }
      renderStatsTrackList($('#owner-top-tracks'), md.top_tracks || [], '暂无播放统计');

      // Hardware & services
      setText('#o-hw-temp', sy.cpu_temp_c != null ? `${sy.cpu_temp_c} °C` : '不可用');
      setBar('#o-hw-temp-bar', sy.cpu_temp_c != null ? (Number(sy.cpu_temp_c) / 85) * 100 : 0);
      setText('#o-hw-load', `平均负载（1/5/15m）：${sy.load_avg || '--'}`);
      setText('#o-hw-mem', `${sy.mem_pct ?? '--'}%`);
      setBar('#o-hw-mem-bar', sy.mem_pct || 0);
      setText('#o-hw-mem-sub', `${fmtCount(sy.mem_used_mb)} / ${fmtCount(sy.mem_total_mb)} MB`);
      setText('#o-hw-disk', `${sy.disk_pct ?? '--'}%`);
      setBar('#o-hw-disk-bar', sy.disk_pct || 0);
      setText('#o-hw-disk-sub', `${sy.disk_used_gb ?? '--'} / ${sy.disk_total_gb ?? '--'} GB`);

      const svcWrap = $('#owner-services');
      if (svcWrap) {
        const svcs = sy.services || {};
        svcWrap.replaceChildren(...Object.entries(svcs).map(([unit, st]) => {
          const span = document.createElement('span');
          span.className = `stats-svc-badge ${st === 'active' ? 'is-active' : 'is-down'}`;
          const dot = document.createElement('i');
          const label = document.createElement('span');
          label.textContent = `${unit}: ${st}`;
          span.append(dot, label);
          return span;
        }));
      }

      // Backups
      const bakEl = $('#owner-backups');
      if (bakEl) {
        const baks = sy.backups || [];
        if (!baks.length) {
          const li = document.createElement('li');
          li.className = 'stats-empty';
          li.textContent = '暂无快照记录';
          bakEl.replaceChildren(li);
        } else {
          bakEl.replaceChildren(...baks.map((b) => {
            const li = document.createElement('li');
            li.className = 'owner-backup-chip';
            const name = document.createElement('span');
            name.textContent = b.name;
            const meta = document.createElement('small');
            meta.textContent = `${b.files} 文件 · ${b.size_mb} MB`;
            li.append(name, meta);
            return li;
          }));
        }
      }
    };

    const lockConsole = (msg = '已锁定并清除当前标签页口令。') => {
      setToken('');
      latestData = null;
      if (app) app.hidden = true;
      if (gate) gate.hidden = false;
      setStatus(authStatus, msg, '');
    };

    const loadOverview = async (token, silentFail = false) => {
      const cleaned = String(token || '').trim();
      if (!cleaned) {
        if (!silentFail) setStatus(authStatus, '请输入站长口令。', 'error');
        return false;
      }
      if (loginBtn) loginBtn.disabled = true;
      try {
        const resp = await fetchWithTimeout('/api/owner/overview', {
          cache: 'no-store',
          headers: { Authorization: `Bearer ${cleaned}` },
        });
        const data = await resp.json().catch(() => ({}));
        if (resp.ok && data?.ok) {
          setToken(cleaned);
          if (tokenInput) tokenInput.value = '';
          setStatus(authStatus, '', '');
          renderOverview(data);
          return true;
        }
        if (resp.status === 503) {
          setStatus(authStatus, '服务端尚未配置 TWILIGHT_ADMIN_TOKEN。', 'error');
        } else if (resp.status === 429) {
          setStatus(authStatus, `口令输错次数过多，已锁定 ${data.wait || 300} 秒。`, 'error');
        } else if (resp.status === 401) {
          setToken('');
          if (app) app.hidden = true;
          if (gate) gate.hidden = false;
          if (!silentFail) setStatus(authStatus, '口令不正确，请重试。', 'error');
        } else {
          setStatus(authStatus, `接口返回异常（HTTP ${resp.status}）。`, 'error');
        }
      } catch {
        if (!silentFail) setStatus(authStatus, '无法连接到 RK3566 私有接口。', 'error');
      } finally {
        if (loginBtn) loginBtn.disabled = false;
      }
      return false;
    };

    if (loginForm) {
      on(loginForm, 'submit', (e) => {
        e.preventDefault();
        loadOverview(tokenInput?.value || '', false);
      });
    }

    const lockBtn = $('#owner-lock-btn');
    if (lockBtn) on(lockBtn, 'click', () => lockConsole());

    const refreshBtn = $('#owner-refresh');
    if (refreshBtn) {
      on(refreshBtn, 'click', () => {
        const tok = getToken();
        if (tok) loadOverview(tok, false);
      });
    }

    // Visit tabs switcher
    const tabs = $$('[data-visit-tab]');
    const mainWrap = $('#owner-visits-main-wrap');
    const musicWrap = $('#owner-visits-music-wrap');
    tabs.forEach((btn) => {
      on(btn, 'click', () => {
        activeTab = btn.dataset.visitTab || 'main';
        tabs.forEach((t) => {
          const active = t === btn;
          t.classList.toggle('is-active', active);
          t.setAttribute('aria-selected', String(active));
        });
        if (mainWrap) mainWrap.hidden = activeTab !== 'main';
        if (musicWrap) musicWrap.hidden = activeTab !== 'music';
      });
    });

    if (filterInput) {
      on(filterInput, 'input', renderVisitTables);
    }

    const saved = getToken();
    if (saved) {
      loadOverview(saved, true);
    }
  }

  function initNewsPage() {
    const TOKEN_KEY = 'twilight-stats-token';
    const gate = $('#news-gate');
    const app = $('#news-app');
    const loginForm = $('#news-login-form');
    const tokenInput = $('#news-token-input');
    const loginBtn = $('#news-login-btn');
    const authStatus = $('#news-auth-status');
    const statusMsg = $('#news-status-msg');
    const dateSelect = $('#news-date-select');
    const prevBtn = $('#news-prev-btn');
    const nextBtn = $('#news-next-btn');
    const triggerBtn = $('#news-trigger-btn');
    const lockBtn = $('#news-lock-btn');
    const radarChipsEl = $('#news-radar-chips');
    const radarForm = $('#news-radar-form');
    const radarInput = $('#news-radar-input');
    const ghStarBtn = $('#news-gh-star-btn');
    const secButtons = [...$$('[data-news-sec]')];

    const SEC_DEFS = [
      { key: 'ai', label: '人工智能', tag: 'AI' },
      { key: 'tech', label: '计算机技术', tag: 'TECH' },
      { key: 'games', label: '游戏官方动态', tag: 'GAMES' },
      { key: 'world', label: '国际新闻', tag: 'WORLD' },
    ];
    const SEC_LABEL_MAP = Object.fromEntries(SEC_DEFS.map((d) => [d.key, d.label]));

    let datesList = [];
    let currentDay = '';
    let latestDigest = null;
    let bookmarksList = [];
    let bookmarkByUrl = new Map();
    let radarKeywords = [];
    let activeSec = 'all';
    let wasRefreshing = false;
    let pollTimer = 0;
    pageCleanup.push(() => { if (pollTimer) clearTimeout(pollTimer); });

    const setText = (sel, text) => {
      const el = $(sel);
      if (el) el.textContent = String(text);
    };
    const setStatus = (el, msg, kind = '') => {
      if (!el) return;
      el.textContent = msg;
      el.classList.toggle('is-error', kind === 'error');
      el.classList.toggle('is-ok', kind === 'ok');
    };
    const getToken = () => {
      try { return sessionStorage.getItem(TOKEN_KEY) || ''; } catch { return ''; }
    };
    const setToken = (tok) => {
      try {
        if (tok) sessionStorage.setItem(TOKEN_KEY, tok);
        else sessionStorage.removeItem(TOKEN_KEY);
      } catch { }
    };

    const matchRadar = (item) => {
      if (!radarKeywords.length) return [];
      const hay = `${item.source || ''} ${item.title || ''} ${item.one_liner || ''} ${item.details || ''}`.toLowerCase();
      const hits = [];
      for (const kw of radarKeywords) {
        const k = String(kw || '').trim();
        if (k && hay.includes(k.toLowerCase()) && !hits.includes(k)) hits.push(k);
      }
      return hits;
    };

    const rebuildBookmarkMap = () => {
      bookmarkByUrl = new Map();
      bookmarksList.forEach((b) => {
        if (b && b.url) bookmarkByUrl.set(b.url, b);
      });
      setText('#news-saved-count', String(bookmarksList.length));
    };

    const saveRadarKeywords = async (nextList) => {
      const tok = getToken();
      if (!tok) return;
      try {
        const resp = await fetchWithTimeout('/api/news/keywords', {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            Authorization: `Bearer ${tok}`,
          },
          body: JSON.stringify({ keywords: nextList }),
        });
        const data = await resp.json().catch(() => ({}));
        if (resp.ok && data?.ok && Array.isArray(data.radar_keywords)) {
          radarKeywords = data.radar_keywords;
          renderRadarChips();
          renderSections();
        }
      } catch { }
    };

    const renderRadarChips = () => {
      if (!radarChipsEl) return;
      if (!radarKeywords.length) {
        const span = document.createElement('span');
        span.className = 'news-saved-day';
        span.textContent = '暂无关键词';
        radarChipsEl.replaceChildren(span);
        return;
      }
      radarChipsEl.replaceChildren(...radarKeywords.map((kw) => {
        const chip = document.createElement('span');
        chip.className = 'news-radar-chip';
        const txt = document.createElement('span');
        txt.textContent = kw;
        const del = document.createElement('button');
        del.type = 'button';
        del.textContent = '×';
        del.setAttribute('aria-label', `删除雷达关键词 ${kw}`);
        del.addEventListener('click', () => {
          saveRadarKeywords(radarKeywords.filter((x) => x !== kw));
        });
        chip.append(txt, del);
        return chip;
      }));
    };

    const toggleBookmark = async (item, sectorKey, btn) => {
      const tok = getToken();
      if (!tok || !item?.url) return;
      if (btn) btn.disabled = true;
      const existing = bookmarkByUrl.get(item.url);
      try {
        if (existing) {
          const resp = await fetchWithTimeout(`/api/news/bookmarks/${encodeURIComponent(existing.url_hash)}`, {
            method: 'DELETE',
            headers: { Authorization: `Bearer ${tok}` },
          });
          if (resp.ok) {
            bookmarksList = bookmarksList.filter((b) => b.url !== item.url);
            rebuildBookmarkMap();
            renderSections();
            renderDailyModule();
          }
        } else {
          const resp = await fetchWithTimeout('/api/news/bookmarks', {
            method: 'POST',
            headers: {
              'Content-Type': 'application/json',
              Authorization: `Bearer ${tok}`,
            },
            body: JSON.stringify({
              url: item.url,
              title: item.title || item.one_liner || '未命名条目',
              one_liner: item.one_liner || item.title || '',
              details: item.details || '',
              source: item.source || '',
              sector: sectorKey || 'tech',
              day: item.day || currentDay || '',
            }),
          });
          const data = await resp.json().catch(() => ({}));
          if (resp.ok && data?.ok && data.bookmark) {
            bookmarksList = [data.bookmark, ...bookmarksList.filter((b) => b.url !== data.bookmark.url)];
            rebuildBookmarkMap();
            renderSections();
            renderDailyModule();
          }
        }
      } catch {
        setStatus(statusMsg, '收藏状态更新失败，请稍后重试。', 'error');
      } finally {
        if (btn) btn.disabled = false;
      }
    };

    const buildNewsItemEl = (it, sectorKey, showDay = false) => {
      const hits = matchRadar(it);
      const starred = bookmarkByUrl.has(it.url);
      const li = document.createElement('li');
      li.className = `news-item${hits.length ? ' is-radar-hit' : ''}`;

      const top = document.createElement('div');
      top.className = 'news-item-top';
      const tags = document.createElement('div');
      tags.className = 'news-item-tags';

      const src = document.createElement('span');
      src.className = 'news-item-source';
      src.textContent = it.source || SEC_LABEL_MAP[sectorKey] || '精选';
      tags.append(src);

      if (showDay && it.day) {
        const dayBadge = document.createElement('span');
        dayBadge.className = 'news-saved-day';
        dayBadge.textContent = `${it.day} · ${SEC_LABEL_MAP[sectorKey] || sectorKey || '简报'}`;
        tags.append(dayBadge);
      }

      if (hits.length) {
        const rb = document.createElement('span');
        rb.className = 'news-radar-badge';
        rb.textContent = `★ 命中：${hits.slice(0, 3).join(' · ')}`;
        tags.append(rb);
      }

      const starBtn = document.createElement('button');
      starBtn.type = 'button';
      starBtn.className = `news-star-btn${starred ? ' is-starred' : ''}`;
      starBtn.textContent = starred ? '★ 已收藏' : '☆ 收藏';
      starBtn.addEventListener('click', () => toggleBookmark(it, sectorKey, starBtn));

      top.append(tags, starBtn);

      const p1 = document.createElement('p');
      p1.className = 'news-item-conclusion';
      p1.textContent = it.one_liner || it.title || '';
      const p2 = document.createElement('p');
      p2.className = 'news-item-details';
      p2.textContent = it.details || '';
      li.append(top, p1, p2);

      if (it.url && /^https?:\/\//i.test(it.url)) {
        const a = document.createElement('a');
        a.className = 'news-item-link';
        a.href = it.url;
        a.target = '_blank';
        a.rel = 'noopener noreferrer';
        a.textContent = `查看原文：${it.title || '原文链接'} ↗`;
        li.append(a);
      }
      return li;
    };

    const renderDailyModule = () => {
      const wrap = $('#news-daily-module');
      const ghCard = $('#news-gh-card');
      const tipCard = $('#news-408-card');
      if (!wrap || !ghCard || !tipCard) return;

      const extras = latestDigest?.extras || {};
      const gh = extras.github_pick;
      const tip = extras.cs408_tip;
      const hideInSaved = activeSec === 'saved';

      const hasGh = !hideInSaved && gh && typeof gh === 'object' && gh.name;
      const hasTip = !hideInSaved && tip && typeof tip === 'object' && tip.title;

      ghCard.hidden = !hasGh;
      tipCard.hidden = !hasTip;
      wrap.hidden = !(hasGh || hasTip);

      if (hasGh) {
        setText('#news-gh-name', gh.name);
        setText('#news-gh-stars', `★ ${fmtCount(gh.stars)}`);
        setText('#news-gh-lang', gh.language || '开源');
        setText('#news-gh-summary', gh.summary || '');
        const ghLink = $('#news-gh-link');
        if (ghLink && gh.url && /^https?:\/\//i.test(gh.url)) {
          ghLink.href = gh.url;
        }
        if (ghStarBtn) {
          const starred = bookmarkByUrl.has(gh.url);
          ghStarBtn.className = `news-star-btn${starred ? ' is-starred' : ''}`;
          ghStarBtn.textContent = starred ? '★ 已收藏' : '☆ 收藏';
          ghStarBtn.onclick = () => toggleBookmark({
            url: gh.url,
            title: gh.name,
            one_liner: `${gh.name}（★ ${fmtCount(gh.stars)} · ${gh.language || '开源'}）`,
            details: gh.summary || '',
            source: 'GitHub 每日开源',
            day: currentDay,
          }, 'tech', ghStarBtn);
        }
      }

      if (hasTip) {
        setText('#news-408-subject', tip.subject || '408 核心');
        setText('#news-408-title', tip.title);
        setText('#news-408-summary', tip.summary || '');
        setText('#news-408-key', tip.key_point ? `考点速记：${tip.key_point}` : '');
      }
    };

    const renderSections = () => {
      const container = $('#news-sections');
      if (!container) return;

      // Update radar hit count across current digest
      let radarHitsTotal = 0;
      if (latestDigest?.sections) {
        for (const def of SEC_DEFS) {
          const arr = Array.isArray(latestDigest.sections[def.key]) ? latestDigest.sections[def.key] : [];
          arr.forEach((it) => { if (matchRadar(it).length) radarHitsTotal += 1; });
        }
      }
      setText('#news-radar-count', String(radarHitsTotal));
      renderDailyModule();

      // Saved bookmarks notebook tab
      if (activeSec === 'saved') {
        if (!bookmarksList.length) {
          const box = document.createElement('div');
          box.className = 'stats-card stats-empty';
          box.textContent = '收藏夹还是空的。阅读简报时点击任意条目右上角的「☆ 收藏」，即可沉淀到这里方便周末集中精读。';
          container.replaceChildren(box);
          return;
        }
        const card = document.createElement('section');
        card.className = 'stats-card news-sec-card';
        const head = document.createElement('div');
        head.className = 'news-sec-head';
        const left = document.createElement('div');
        const kicker = document.createElement('span');
        kicker.className = 'stats-kicker';
        kicker.textContent = 'BOOKMARKS · READ LATER';
        const h2 = document.createElement('h2');
        h2.textContent = '我的收藏与稍后精读';
        left.append(kicker, h2);
        const count = document.createElement('span');
        count.className = 'stats-sub-badge';
        count.textContent = `${bookmarksList.length} 条`;
        head.append(left, count);

        const ul = document.createElement('ul');
        ul.className = 'news-item-list';
        bookmarksList.forEach((b) => ul.append(buildNewsItemEl(b, b.sector || 'tech', true)));
        card.append(head, ul);
        container.replaceChildren(card);
        return;
      }

      if (!latestDigest) {
        const box = document.createElement('div');
        box.className = 'stats-card stats-empty';
        box.textContent = '暂无已生成的简报。在 RK3566 配置好 DEEPSEEK_API_KEY 后，点上方「立即生成今日简报」或等待 12:30 自动推送。';
        container.replaceChildren(box);
        return;
      }

      const secs = latestDigest.sections || {};
      const cards = [];
      for (const def of SEC_DEFS) {
        if (activeSec !== 'all' && activeSec !== 'radar' && activeSec !== def.key) continue;
        let items = Array.isArray(secs[def.key]) ? secs[def.key] : [];
        if (activeSec === 'radar') {
          items = items.filter((it) => matchRadar(it).length > 0);
        }
        if (!items.length) continue;

        const card = document.createElement('section');
        card.className = 'stats-card news-sec-card';
        const head = document.createElement('div');
        head.className = 'news-sec-head';
        const left = document.createElement('div');
        const kicker = document.createElement('span');
        kicker.className = 'stats-kicker';
        kicker.textContent = def.tag;
        const h2 = document.createElement('h2');
        h2.textContent = def.label;
        left.append(kicker, h2);
        const count = document.createElement('span');
        count.className = 'stats-sub-badge';
        count.textContent = `${items.length} 条`;
        head.append(left, count);

        const ul = document.createElement('ul');
        ul.className = 'news-item-list';
        items.forEach((it) => ul.append(buildNewsItemEl(it, def.key, false)));

        card.append(head, ul);
        cards.push(card);
      }

      if (!cards.length) {
        const box = document.createElement('div');
        box.className = 'stats-card stats-empty';
        box.textContent = activeSec === 'radar'
          ? '当日简报暂未命中任何雷达关键词，可在上方添加新的关注词。'
          : (activeSec === 'all' ? '当日暂无筛选后的高价值新闻。' : '该板块当日暂无重要更新。');
        container.replaceChildren(box);
      } else {
        container.replaceChildren(...cards);
      }
    };

    const syncDateControls = () => {
      if (!dateSelect) return;
      if (!datesList.length) {
        const opt = document.createElement('option');
        opt.value = '';
        opt.textContent = '暂无历史简报';
        dateSelect.replaceChildren(opt);
        if (prevBtn) prevBtn.disabled = true;
        if (nextBtn) nextBtn.disabled = true;
        return;
      }
      dateSelect.replaceChildren(...datesList.map((d) => {
        const opt = document.createElement('option');
        opt.value = d.day;
        opt.textContent = `${d.day}（${d.item_count} 条）`;
        opt.selected = d.day === currentDay;
        return opt;
      }));
      const idx = datesList.findIndex((d) => d.day === currentDay);
      if (prevBtn) prevBtn.disabled = idx < 0 || idx >= datesList.length - 1;
      if (nextBtn) nextBtn.disabled = idx <= 0;
    };

    const renderNews = (data) => {
      if (gate) gate.hidden = true;
      if (app) app.hidden = false;

      datesList = Array.isArray(data.dates) ? data.dates : [];
      latestDigest = data.digest || null;
      bookmarksList = Array.isArray(data.bookmarks) ? data.bookmarks : [];
      radarKeywords = Array.isArray(data.radar_keywords) ? data.radar_keywords : [];
      currentDay = latestDigest?.day || datesList[0]?.day || '';
      rebuildBookmarkMap();
      renderRadarChips();
      syncDateControls();

      if (latestDigest) {
        setText('#news-day-kicker', `BRIEFING · ${latestDigest.day}`);
        setText('#news-count-badge', `${latestDigest.item_count || 0} 条精选`);
        setText('#news-mail-badge', latestDigest.mail_sent ? 'QQ 邮件：已推送' : 'QQ 邮件：未推送');
        setText('#news-model-badge', `模型：${latestDigest.model || '--'}`);
        setText('#news-headline-note', latestDigest.headline_note || '今日去噪简报');
        setText('#news-gen-time', `生成时间：${latestDigest.generated_at || '--'}`);
        const ss = latestDigest.source_stats || {};
        const okCount = Array.isArray(ss.ok) ? ss.ok.length : 0;
        const failNames = Array.isArray(ss.failed) ? ss.failed.map((f) => f.source).join('、') : '';
        const usage = ss.usage || {};
        const tokText = usage.prompt_tokens ? ` · Token: ${usage.prompt_tokens} in / ${usage.completion_tokens} out` : '';
        setText(
          '#news-source-summary',
          `成功拉取 ${okCount} 个信源${failNames ? `（超时/跳过：${failNames}）` : ''}${tokText}`
        );
      } else {
        setText('#news-day-kicker', 'BRIEFING · 等待首次生成');
        setText('#news-count-badge', '0 条');
        setText('#news-mail-badge', 'QQ 邮件：待发送');
        setText('#news-model-badge', '模型：DeepSeek');
        setText('#news-headline-note', '当前尚无历史简报，完成配置后点「立即生成今日简报」即可体验。');
        setText('#news-gen-time', '生成时间：--');
        setText('#news-source-summary', '');
      }

      setText(
        '#news-config-hint',
        `DeepSeek：${data.deepseek_configured ? '已配置' : '未配置'} · QQ 邮箱：${data.qq_mail_configured ? '已配置' : '未配置'}`
      );

      renderSections();

      if (data.refreshing) {
        wasRefreshing = true;
        if (triggerBtn) triggerBtn.disabled = true;
        setStatus(statusMsg, '正在后台抓取信源并调用 DeepSeek 总结（约需 20~40 秒）……', 'ok');
        clearTimeout(pollTimer);
        pollTimer = setTimeout(() => {
          const tok = getToken();
          if (tok) loadNews(tok, currentDay, true);
        }, 4000);
      } else {
        if (triggerBtn) triggerBtn.disabled = false;
        if (data.last_error) {
          wasRefreshing = false;
          setStatus(statusMsg, `最近一次刷新出现异常（${data.last_error}），请查看 journalctl 日志。`, 'error');
        } else if (wasRefreshing) {
          wasRefreshing = false;
          const tStr = latestDigest?.generated_at || '--';
          const cnt = latestDigest?.item_count ?? 0;
          const mStr = latestDigest?.mail_sent ? '已推送至 QQ 邮箱' : '仅更新网页归档';
          setStatus(statusMsg, `✓ 今日简报已生成完成（${tStr} · 共 ${cnt} 条 · ${mStr}）`, 'ok');
        } else {
          setStatus(statusMsg, '', '');
        }
      }
    };

    if (radarForm) {
      on(radarForm, 'submit', (e) => {
        e.preventDefault();
        const raw = (radarInput?.value || '').trim();
        if (!raw) return;
        if (radarKeywords.some((k) => k.toLowerCase() === raw.toLowerCase())) {
          if (radarInput) radarInput.value = '';
          return;
        }
        if (radarInput) radarInput.value = '';
        saveRadarKeywords([...radarKeywords, raw].slice(0, 20));
      });
    }

    const lockNews = (msg = '已锁定并清除当前标签页口令。') => {
      clearTimeout(pollTimer);
      setToken('');
      latestDigest = null;
      if (app) app.hidden = true;
      if (gate) gate.hidden = false;
      setStatus(authStatus, msg, '');
    };

    const loadNews = async (token, reqDate = '', silentFail = false) => {
      const cleaned = String(token || '').trim();
      if (!cleaned) {
        if (!silentFail) setStatus(authStatus, '请输入站长口令。', 'error');
        return false;
      }
      if (loginBtn) loginBtn.disabled = true;
      try {
        const qs = reqDate ? `?date=${encodeURIComponent(reqDate)}` : '';
        const resp = await fetchWithTimeout(`/api/news${qs}`, {
          cache: 'no-store',
          headers: { Authorization: `Bearer ${cleaned}` },
        });
        const data = await resp.json().catch(() => ({}));
        if (resp.ok && data?.ok) {
          setToken(cleaned);
          if (tokenInput) tokenInput.value = '';
          setStatus(authStatus, '', '');
          renderNews(data);
          return true;
        }
        if (resp.status === 503) {
          setStatus(authStatus, '服务端尚未配置 TWILIGHT_ADMIN_TOKEN。', 'error');
        } else if (resp.status === 429) {
          setStatus(authStatus, `口令输错次数过多，已锁定 ${data.wait || 300} 秒。`, 'error');
        } else if (resp.status === 401) {
          setToken('');
          if (app) app.hidden = true;
          if (gate) gate.hidden = false;
          if (!silentFail) setStatus(authStatus, '口令不正确，请重试。', 'error');
        } else {
          setStatus(authStatus, `简报接口异常（HTTP ${resp.status}）。`, 'error');
        }
      } catch {
        if (!silentFail) setStatus(authStatus, '无法连接到 RK3566 简报接口。', 'error');
      } finally {
        if (loginBtn) loginBtn.disabled = false;
      }
      return false;
    };

    if (loginForm) {
      on(loginForm, 'submit', (e) => {
        e.preventDefault();
        loadNews(tokenInput?.value || '', '', false);
      });
    }
    if (lockBtn) on(lockBtn, 'click', () => lockNews());
    if (dateSelect) {
      on(dateSelect, 'change', () => {
        const tok = getToken();
        if (tok && dateSelect.value) loadNews(tok, dateSelect.value, false);
      });
    }
    if (prevBtn) {
      on(prevBtn, 'click', () => {
        const idx = datesList.findIndex((d) => d.day === currentDay);
        const tok = getToken();
        if (tok && idx >= 0 && idx < datesList.length - 1) {
          loadNews(tok, datesList[idx + 1].day, false);
        }
      });
    }
    if (nextBtn) {
      on(nextBtn, 'click', () => {
        const idx = datesList.findIndex((d) => d.day === currentDay);
        const tok = getToken();
        if (tok && idx > 0) {
          loadNews(tok, datesList[idx - 1].day, false);
        }
      });
    }
    secButtons.forEach((btn) => {
      on(btn, 'click', () => {
        activeSec = btn.dataset.newsSec || 'all';
        secButtons.forEach((b) => {
          const active = b === btn;
          b.classList.toggle('is-active', active);
          b.setAttribute('aria-selected', String(active));
        });
        renderSections();
      });
    });

    if (triggerBtn) {
      on(triggerBtn, 'click', async () => {
        const tok = getToken();
        if (!tok) return;
        const sendMail = window.confirm('是否同时把本次新生成的简报推送到你的 QQ 邮箱？\n\n点「确定」= 生成并发送邮件\n点「取消」= 仅刷新网页归档（不发邮件）');
        triggerBtn.disabled = true;
        setStatus(statusMsg, '已提交后台生成任务，正在拉取最新信源……', 'ok');
        try {
          const resp = await fetchWithTimeout('/api/news/refresh', {
            method: 'POST',
            headers: {
              'Content-Type': 'application/json',
              Authorization: `Bearer ${tok}`,
            },
            body: JSON.stringify({ send_mail: sendMail }),
          });
          const data = await resp.json().catch(() => ({}));
          if (resp.status === 202 && data?.ok) {
            wasRefreshing = true;
            clearTimeout(pollTimer);
            pollTimer = setTimeout(() => loadNews(tok, '', true), 4000);
          } else if (resp.status === 429) {
            triggerBtn.disabled = false;
            setStatus(statusMsg, `手动刷新冷却中，请 ${data.wait || 120} 秒后再试。`, 'error');
          } else if (resp.status === 409) {
            setStatus(statusMsg, '后台已在生成中，请稍候自动刷新……', 'ok');
            clearTimeout(pollTimer);
            pollTimer = setTimeout(() => loadNews(tok, '', true), 4000);
          } else {
            triggerBtn.disabled = false;
            setStatus(statusMsg, `触发失败（HTTP ${resp.status}）。`, 'error');
          }
        } catch {
          triggerBtn.disabled = false;
          setStatus(statusMsg, '请求失败，请检查网络连接。', 'error');
        }
      });
    }

    const saved = getToken();
    if (saved) {
      loadNews(saved, '', true);
    }
  }

  // Persistent background music (かたわれ時 / 黄昏之时) — plays once per session with gentle fade-in
  function initBgm() {
    const audio = $('#bgm-audio');
    const toggle = $('#bgm-toggle');
    if (!audio || !toggle) return;

    const SESSION_KEY = 'twilight-bgm-session';
    const TARGET_VOL = 0.36;
    const isUtilityPage = () => {
      const p = location.pathname.replace(/\/$/, '') || '/';
      return p === '/owner' || p === '/stats' || p === '/news';
    };
    const getSessionState = () => {
      try { return sessionStorage.getItem(SESSION_KEY) || ''; } catch { return ''; }
    };
    const setSessionState = (val) => {
      try {
        if (val) sessionStorage.setItem(SESSION_KEY, val);
        else sessionStorage.removeItem(SESSION_KEY);
      } catch { }
    };
    const isStoppedThisSession = () => {
      const st = getSessionState();
      return st === 'paused' || st === 'ended';
    };

    if (!window.__twilightBgmBound) {
      window.__twilightBgmBound = true;
      audio.loop = false;
      audio.volume = TARGET_VOL;

      let fadeTimer = 0;
      const stopFade = () => {
        if (fadeTimer) {
          clearInterval(fadeTimer);
          fadeTimer = 0;
        }
      };
      const fadeIn = () => {
        stopFade();
        audio.volume = 0.02;
        const steps = 20;
        let step = 0;
        fadeTimer = setInterval(() => {
          step += 1;
          if (audio.paused || audio.ended) {
            stopFade();
            return;
          }
          audio.volume = Math.min(TARGET_VOL, (TARGET_VOL * step) / steps);
          if (step >= steps) stopFade();
        }, 50);
      };

      const syncUI = () => {
        const playing = !audio.paused && !audio.ended;
        toggle.classList.toggle('is-playing', playing);
        toggle.setAttribute('aria-pressed', String(playing));
        toggle.setAttribute(
          'aria-label',
          playing ? '暂停背景音乐：かたわれ時 (黄昏之时)' : '播放背景音乐：かたわれ時 (黄昏之时)'
        );
      };

      let armed = false;
      let trying = false;
      const disarm = () => {
        if (!armed) return;
        armed = false;
        document.removeEventListener('click', resumeOnInteract, true);
        document.removeEventListener('touchend', resumeOnInteract, true);
        document.removeEventListener('keydown', resumeOnInteract, true);
      };
      const startWithFade = () => {
        if (audio.ended) audio.currentTime = 0;
        audio.volume = 0.08;
        const p = audio.play();
        if (!p || typeof p.then !== 'function') {
          fadeIn();
          return Promise.resolve();
        }
        return p.then(() => {
          fadeIn();
        });
      };
      const IGNORED_KEYS = new Set(['Tab', 'Shift', 'Control', 'Alt', 'Meta', 'Escape', 'ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight']);
      const resumeOnInteract = (e) => {
        if (isUtilityPage()) return;
        if (e.type === 'keydown' && IGNORED_KEYS.has(e.key)) return;
        if (e.target?.closest?.('#bgm-toggle')) {
          disarm();
          return;
        }
        if (e.target?.closest?.('a[target="_blank"], a[href^="https://music."], a[href^="http://music."]')) {
          return;
        }
        if (isStoppedThisSession() || !audio.paused || trying) return;
        trying = true;
        startWithFade()
          .then(() => {
            disarm();
          })
          .catch(() => {
            // Stay armed on mobile if a scroll/touchend was rejected as non-activation
            audio.volume = TARGET_VOL;
          })
          .finally(() => {
            trying = false;
          });
      };
      const arm = () => {
        if (armed || isStoppedThisSession() || isUtilityPage()) return;
        armed = true;
        document.addEventListener('click', resumeOnInteract, true);
        document.addEventListener('touchend', resumeOnInteract, true);
        document.addEventListener('keydown', resumeOnInteract, true);
      };

      audio.addEventListener('play', syncUI);
      audio.addEventListener('pause', () => {
        stopFade();
        syncUI();
      });
      audio.addEventListener('ended', () => {
        stopFade();
        disarm();
        setSessionState('ended');
        audio.currentTime = 0;
        syncUI();
      });

      toggle.addEventListener('click', () => {
        disarm();
        if (audio.paused || audio.ended) {
          setSessionState('playing');
          startWithFade().catch(() => { });
        } else {
          setSessionState('paused');
          stopFade();
          audio.pause();
        }
      });

      window.__twilightBgmTryAuto = () => {
        syncUI();
        if (isUtilityPage() || isStoppedThisSession() || !audio.paused) return;
        startWithFade().catch(arm);
      };
    }

    window.__twilightBgmTryAuto?.();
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
