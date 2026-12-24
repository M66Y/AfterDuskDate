import { defineCollection, z } from 'astro:content';
import { glob } from 'astro/loaders';

const notes = defineCollection({
  loader: glob({ pattern: '**/*.md', base: './src/content/notes' }),
  schema: z.object({
    title: z.string(),
    date: z.coerce.date(),
    category: z.enum(['折腾笔记', '游戏', '日常随笔']),
    readTime: z.number(),
    summary: z.string(),
    cover: z.string(),
    featured: z.boolean(),
    tags: z.array(z.string()),
  }),
});

export const collections = { notes };
