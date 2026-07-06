import { marked } from 'marked';
import { createHighlighter, type Highlighter } from 'shiki';
import mermaid from 'mermaid';

let highlighterPromise: Promise<Highlighter> | null = null;

async function getHighlighter(): Promise<Highlighter> {
	if (!highlighterPromise) {
		highlighterPromise = createHighlighter({
			themes: ['github-dark'],
			langs: [
				'javascript',
				'typescript',
				'python',
				'bash',
				'shell',
				'json',
				'yaml',
				'markdown',
				'html',
				'css',
				'sql',
				'rust',
				'go'
			]
		});
	}
	return highlighterPromise;
}

marked.setOptions({ gfm: true, breaks: true });

const EXTERNAL_SRC = /^(?:https?:|data:|blob:)/i;

/** Map workspace or API file paths to the backend /files/ route (same-origin absolute). */
export function resolveFileUrl(url: string): string {
	if (!url || EXTERNAL_SRC.test(url)) return url;
	if (url.startsWith('/files/')) return url;
	const path = url.replace(/^\.?\/+/, '').replace(/^files\//, '');
	const segments = path.split('/').filter((segment) => segment && segment !== '.' && segment !== '..');
	if (!segments.length) return url;
	return `/files/${segments.map(encodeURIComponent).join('/')}`;
}

/** Map local/workspace image paths (files/x.png, /abs/path, bare names) to the backend file route. */
export function resolveImageSrc(src: string): string {
	return resolveFileUrl(src);
}

marked.use({
	renderer: {
		image({ href, title, text }) {
			const src = resolveImageSrc(href ?? '');
			const titleAttr = title ? ` title="${escapeHtml(title)}"` : '';
			return `<img src="${escapeHtml(src)}" alt="${escapeHtml(text ?? '')}"${titleAttr} loading="lazy" />`;
		}
	}
});

/** Extract image srcs referenced via markdown syntax in a message body. */
export function extractMarkdownImageSrcs(source: string): string[] {
	if (!source) return [];
	return [...source.matchAll(/!\[[^\]]*\]\(\s*<?([^)\s>]+)/g)]
		.map((match) => match[1] ?? '')
		.filter(Boolean);
}

/** Lightweight markdown for chat bubbles (no shiki/mermaid). */
export function renderChatMarkdown(source: string): string {
	return marked.parse(source, { async: false }) as string;
}

export async function renderMarkdown(source: string): Promise<string> {
	const tokens = marked.lexer(source);
	const highlighter = await getHighlighter();
	const parts: string[] = [];

	for (const token of tokens) {
		if (token.type === 'code') {
			if (token.lang === 'mermaid') {
				parts.push(`<div class="mermaid">${escapeHtml(token.text)}</div>`);
				continue;
			}
			const lang = token.lang || 'text';
			try {
				const html = highlighter.codeToHtml(token.text, { lang, theme: 'github-dark' });
				parts.push(html);
			} catch {
				parts.push(`<pre><code>${escapeHtml(token.text)}</code></pre>`);
			}
			continue;
		}

		parts.push(marked.parser([token]));
	}

	// Handle fenced mermaid blocks parsed as code with lang mermaid
	const html = parts.join('');
	return html.replace(
		/<pre><code class="language-mermaid">([\s\S]*?)<\/code><\/pre>/g,
		(_, diagram: string) => `<div class="mermaid">${decodeHtml(diagram)}</div>`
	);
}

export async function initMermaid(): Promise<void> {
	mermaid.initialize({
		startOnLoad: false,
		theme: 'dark',
		securityLevel: 'loose'
	});
}

export async function renderMermaidDiagrams(container: HTMLElement): Promise<void> {
	const nodes = container.querySelectorAll<HTMLElement>('.mermaid');
	if (nodes.length === 0) return;

	await initMermaid();
	await mermaid.run({ nodes: Array.from(nodes) });
}

function escapeHtml(text: string): string {
	return text
		.replace(/&/g, '&amp;')
		.replace(/</g, '&lt;')
		.replace(/>/g, '&gt;')
		.replace(/"/g, '&quot;');
}

function decodeHtml(text: string): string {
	const el = document.createElement('textarea');
	el.innerHTML = text;
	return el.value;
}

export async function copyStageContent(text: string): Promise<void> {
	await navigator.clipboard.writeText(text);
}

export async function shareStageContent(title: string, text: string): Promise<boolean> {
	if (!navigator.share) return false;
	await navigator.share({ title, text });
	return true;
}

export function exportStageContent(filename: string, content: string, fromUrl = false): void {
	if (fromUrl) {
		const a = document.createElement('a');
		a.href = content;
		a.download = filename;
		a.click();
		return;
	}
	const blob = new Blob([content], { type: 'text/markdown;charset=utf-8' });
	const url = URL.createObjectURL(blob);
	const a = document.createElement('a');
	a.href = url;
	a.download = filename;
	a.click();
	URL.revokeObjectURL(url);
}
