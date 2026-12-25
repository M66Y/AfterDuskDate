import type { APIRoute } from 'astro';
import { getCollection } from 'astro:content';
import { site } from '../data/site';

const escapeXml = (str: string) =>
  str
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&apos;');

export const GET: APIRoute = async ({ site: astroSite }) => {
  const base = (astroSite?.toString() || site.siteUrl || 'https://afterdusk.date').replace(/\/$/, '');
  const notes = (await getCollection('notes')).sort(
    (a, b) => b.data.date.valueOf() - a.data.date.valueOf()
  );

  const items = notes
    .map((note) => {
      const link = `${base}/notes/${encodeURIComponent(note.id)}/`;
      return `    <item>
      <title>${escapeXml(note.data.title)}</title>
      <link>${escapeXml(link)}</link>
      <guid>${escapeXml(link)}</guid>
      <pubDate>${note.data.date.toUTCString()}</pubDate>
      <category>${escapeXml(note.data.category)}</category>
      <description>${escapeXml(note.data.summary)}</description>
    </item>`;
    })
    .join('\n');

  const body = `<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">
  <channel>
    <title>黄昏之时</title>
    <link>${escapeXml(base)}/</link>
    <description>${escapeXml(site.intro)}</description>
    <language>zh-CN</language>
    <atom:link href="${escapeXml(base)}/rss.xml" rel="self" type="application/rss+xml" />
${items}
  </channel>
</rss>
`;

  return new Response(body, {
    headers: { 'Content-Type': 'application/rss+xml; charset=utf-8' },
  });
};
