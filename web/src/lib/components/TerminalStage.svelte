<script lang="ts">
	import { onMount } from 'svelte';
	import { Terminal } from '@xterm/xterm';
	import { FitAddon } from '@xterm/addon-fit';
	import '@xterm/xterm/css/xterm.css';
	import type { CodingSessionState } from '$lib/types';
	import { app } from '$lib/stores/app.svelte';

	let {
		sessionId,
		project,
		session,
		artifactId = undefined,
		onRestart = undefined,
		restarting = false
	}: {
		sessionId: string;
		project?: string;
		session: CodingSessionState | undefined;
		artifactId?: string;
		onRestart?: () => void | Promise<void>;
		restarting?: boolean;
	} = $props();

	let root: HTMLDivElement | undefined = $state();
	let container: HTMLDivElement | undefined = $state();
	let term: Terminal | null = null;
	let fitAddon: FitAddon | null = null;
	let ready = $state(false);
	let replayedChunks = 0;
	let lastResizeKey = '';
	let fitFrame = 0;

	const ended = $derived(session?.exitCode != null);
	const exitCode = $derived(session?.exitCode ?? null);
	const output = $derived(session?.output ?? []);

	function decodeBase64(b64: string): string {
		const binary = atob(b64);
		const bytes = new Uint8Array(binary.length);
		for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
		return new TextDecoder().decode(bytes);
	}

	function encodeBase64(text: string): string {
		const bytes = new TextEncoder().encode(text);
		let binary = '';
		for (const byte of bytes) binary += String.fromCharCode(byte);
		return btoa(binary);
	}

	function writeChunks(from: number): void {
		if (!term) return;
		const chunks = output;
		for (let i = from; i < chunks.length; i++) {
			term.write(decodeBase64(chunks[i]!));
		}
		replayedChunks = chunks.length;
	}

	function fitAndResize(): void {
		if (!term || !fitAddon || !container) return;
		fitAddon.fit();
		const key = `${term.cols}x${term.rows}`;
		if (key === lastResizeKey) return;
		lastResizeKey = key;
		app.sendCodingResize(sessionId, term.cols, term.rows);
	}

	function scheduleFit(): void {
		cancelAnimationFrame(fitFrame);
		fitFrame = requestAnimationFrame(() => {
			fitFrame = requestAnimationFrame(() => {
				fitAndResize();
			});
		});
	}

	onMount(() => {
		const instance = new Terminal({
			cursorBlink: true,
			fontFamily: 'var(--bark-font-mono)',
			fontSize: 13,
			lineHeight: 1.25,
			scrollback: 5000,
			theme: {
				background: '#151918',
				foreground: '#e5e9e6',
				cursor: '#4ade80',
				cursorAccent: '#05130c',
				selectionBackground: 'rgba(74, 222, 128, 0.25)',
				black: '#151918',
				red: '#f2b8b0',
				green: '#4ade80',
				yellow: '#fbbf24',
				blue: '#a9c7e8',
				magenta: '#c4b5fd',
				cyan: '#67e8f9',
				white: '#e5e9e6',
				brightBlack: '#6b756f',
				brightRed: '#ffb4ab',
				brightGreen: '#86efac',
				brightYellow: '#fde68a',
				brightBlue: '#bfdbfe',
				brightMagenta: '#ddd6fe',
				brightCyan: '#a5f3fc',
				brightWhite: '#f5f7f6'
			}
		});
		const fit = new FitAddon();
		instance.loadAddon(fit);
		term = instance;
		fitAddon = fit;

		if (container) {
			instance.open(container);
			writeChunks(0);
			app.attachCodingSession(sessionId);

			instance.onData((data) => {
				if (app.getCodingSession(sessionId)?.exitCode != null) return;
				app.sendCodingInput(sessionId, encodeBase64(data));
			});

			scheduleFit();
			instance.focus();
			ready = true;
		}

		return () => {
			cancelAnimationFrame(fitFrame);
			instance.dispose();
			term = null;
			fitAddon = null;
		};
	});

	$effect(() => {
		const el = root;
		if (!el || !ready) return;
		const observer = new ResizeObserver(() => {
			scheduleFit();
		});
		observer.observe(el);
		scheduleFit();
		return () => observer.disconnect();
	});

	$effect(() => {
		if (!ready || !term) return;
		const count = output.length;
		if (count <= replayedChunks) return;
		writeChunks(replayedChunks);
	});
</script>

<div class="terminal-stage" bind:this={root}>
	<div class="terminal-stage__mount" bind:this={container} aria-label={project ? `Terminal: ${project}` : 'Coding terminal'}></div>
	{#if ended}
		<div class="terminal-stage__overlay" role="status">
			<p class="m3-title-small m-0">
				{exitCode === -1 ? 'Session lost' : 'Session ended'}
			</p>
			{#if exitCode != null}
				<p class="m3-body-small m-0 mt-1">
					{exitCode === -1 ? 'Server restart — restart the session to continue.' : `Exit code ${exitCode}`}
				</p>
			{/if}
			{#if artifactId && onRestart}
				<button
					type="button"
					class="m3-filled-button terminal-stage__restart mt-4"
					disabled={restarting}
					onclick={() => void onRestart()}
				>
					{#if restarting}
						<span class="m3-spinner" aria-hidden="true"></span>
						Restarting…
					{:else}
						Restart session
					{/if}
				</button>
			{/if}
		</div>
	{/if}
</div>

<style>
	.terminal-stage {
		position: relative;
		display: flex;
		flex-direction: column;
		flex: 1 1 0;
		align-self: stretch;
		width: 100%;
		min-height: 0;
		border-radius: var(--md-sys-shape-corner-medium);
		background: #151918;
		overflow: hidden;
	}

	.terminal-stage__mount {
		flex: 1 1 0;
		min-height: 0;
		padding: 8px 10px 12px;
	}

	.terminal-stage__mount :global(.xterm-viewport) {
		border-radius: var(--md-sys-shape-corner-small);
	}

	.terminal-stage__overlay {
		position: absolute;
		inset: 0;
		display: grid;
		place-content: center;
		text-align: center;
		padding: 24px;
		background: rgba(9, 11, 10, 0.72);
		color: var(--md-sys-color-on-surface);
	}

	.terminal-stage__restart {
		justify-self: center;
		display: inline-flex;
		align-items: center;
		gap: 8px;
	}
</style>
