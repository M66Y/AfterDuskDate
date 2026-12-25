export const site = {
  nickname: '林',
  latin: 'Johnny Lin',
  subtitle: '在黄昏之时，叫出彼此的名字',
  intro: '前尘隔海，古屋仍在。这里收藏着一位旅人的小故事，以及那些醒来后仍舍不得忘记的碎片。',
  // 上线后填入正式域名（如 https://your-domain.com），og:image 会自动拼接为完整绝对地址
  siteUrl: 'https://afterdusk.date',
  ogImage: '/images/og-cover.jpg',
  now: {
    listening: 'なんでもないや (movie ver.) · RADWIMPS',
    reading: '《你的名字。》· 新海诚',
    sky: '成都 · 正在读取天气…',
    status: '如果醒来后总会忘记，那就把这一刻系成红绳，留在天光里。',
    // 后续往下面三个数组里继续添加条目即可自动随机轮播
    listeningPool: [
      'なんでもないや (movie ver.) · RADWIMPS',
      'スパークル (movie ver.) · RADWIMPS',
      '夢灯籠 · RADWIMPS',
      '愛にできることはまだあるかい · RADWIMPS',
      '发如雪 · 周杰伦',
      '轨迹 · 周杰伦',
      'ハルジオン · YOASOBI',
      'The Other Side of Paradise (Explicit) · Six Teen、Tide Hymn',
      '赤と青 · ROTH BART BARON',
      'Cherry Candy · Lunak',
      '去北极忘记你 · Gareth.T',
      '哎呀 爱呀 · 罗昕妤',
      '我是真的爱上你 · 王杰',
      '富士山下 · 陈奕迅',
      '葡萄成熟时 · 陈奕迅',
      '天灰 · S.H.E',
      'starlight · (K)NoW_NAME',
      'かたわれ時 (黄昏之时) · RADWIMPS',
      'デート (约会) · RADWIMPS',
      'Life is Like a Boat · Rie fu',
      'Call of Silence · 澤野弘之',
    ],
    readingPool: [
      '《龙族》· 江南',
      '《云边有个小卖部》· 张嘉佳',
      '《心》· 夏目漱石',
      '《听听那冷雨》· 余光中',
      '《1984》· 奥威尔',
    ],
    statusPool: [
      '如果醒来后总会忘记，那就把这一刻系成红绳，留在天光里。',
      '今天成都的风很舒服，等一场晚霞。',
      '听一万遍《反方向的钟》，能回到过去吗？',
      'Music so good even a devil may cry.',
      '想要对你说的不敢说的爱 会不会有人可以明白？不会有人 不会有人 不会有人',
    ],
    // 实时播放器地址（RK3566 上自建的 Navidrome）
    musicUrl: 'https://music.afterdusk.date',
    // 实时天气坐标（当前：成都，使用免费免密钥的 Open-Meteo 接口）
    weather: {
      city: '成都',
      latitude: 30.5728,
      longitude: 104.0668,
      fallback: '成都 · 晴 · 黄昏之时约 18:12',
    },
  },
  email: '2956910087@qq.com',
  socials: [
    { label: 'GITHUB', href: 'https://github.com/M66Y' },
    { label: 'BILIBILI', href: 'https://space.bilibili.com/588900304' },
  ] as { label: string; href: string }[],
  // 喜欢的照片墙轮播：把图片放进 public/images/ 后，在下面按格式添加即可
  // category 可选：'二次元' | '生活记录' | '游戏'
  galleryCategories: ['全部', '二次元', '生活记录', '游戏'],
  gallery: [
    { src: '/images/work-time-letter.jpg', webp: '/images/work-time-letter.webp', width: 1600, height: 1000, caption: '红绳与蓝紫彗星', tag: '收藏画面', category: '二次元' },
    { src: '/images/work-sky-map.jpg', webp: '/images/work-sky-map.webp', width: 1600, height: 1382, caption: '东京 × 糸守町的天空', tag: '经典海报', category: '二次元' },
    { src: '/images/hero.jpg', webp: '/images/hero.webp', width: 1900, height: 2688, caption: '黄昏之时的晴空塔与云海', tag: '主视觉', category: '二次元' },
  ],
  // 评论配置：免登录直接输入（线上直连 RK3566 /api/comments + SQLite 共享，本地开发离线时回退 localStorage）
  comments: {
    blockedWords: ['广告', '代刷', '兼职', '刷单', '赌博', '色情', 'vx', 'wechat', 'qq群', '加微'],
    cooldownSeconds: 5,
  },
};
