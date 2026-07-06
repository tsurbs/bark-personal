<script lang="ts">
	import { getArtifact, getArtifactVersion } from '$lib/api/rest';
	import { copyStageContent, exportStageContent, renderMarkdown, renderMermaidDiagrams, resolveFileUrl, shareStageContent } from '$lib/markdown';
	import {
		formatArtifactAuthor,
		formatRelativeTime,
		resolveStageView,
		terminalSessionId,
		type Artifact,
		type ArtifactVersionMeta,
		type StageContent
	} from '$lib/types';
	import { app } from '$lib/stores/app.svelte';
	import ArtifactDeleteDialog from './ArtifactDeleteDialog.svelte';
	import ArtifactRenameDialog from './ArtifactRenameDialog.svelte';
	import M3Icon from './M3Icon.svelte';
	import TerminalStage from './TerminalStage.svelte';

	let {
		content,
		artifact = undefined,
		mobile,
		focused = false,
		split = false,
		onFocus,
		onSaveEdit,
		onRename,
		onDelete,
		onPin
	}: {
		content: StageContent | null;
		artifact?: Artifact;
		mobile: boolean;
		focused?: boolean;
		split?: boolean;
		onFocus: () => void;
		onSaveEdit: (artifactId: string, body: string) => void;
		onRename: (artifactId: string, title: string) => void;
		onDelete: (artifactId: string) => void;
		onPin: (artifactId: string, pinned: boolean) => void;
	} = $props();

	let html = $state('');
	let textPreview = $state('');
	let container: HTMLElement | undefined = $state();
	let shareOk = $state(typeof navigator !== 'undefined' && !!navigator.share);
	let copied = $state(false);
	let sharing = $state(false);
	let markdownLoading = $state(false);
	let htmlSrcdoc = $state<string | undefined>(undefined);
	let htmlLoading = $state(false);
	let copiedTimer: ReturnType<typeof setTimeout> | null = null;

	let showHistory = $state(false);
	let historyVersions = $state<ArtifactVersionMeta[]>([]);
	let historyLoading = $state(false);
	let viewingVersion = $state<number | null>(null);
	let versionBody = $state('');
	let versionLoading = $state(false);

	let editing = $state(false);
	let editDraft = $state('');
	let menuOpen = $state(false);
	let menuWrap: HTMLDivElement | undefined = $state();
	let renameOpen = $state(false);
	let deleteOpen = $state(false);
	let restarting = $state(false);

	const view = $derived(content ? resolveStageView(content) : 'download');
	const isTerminal = $derived(view === 'terminal');
	const terminalId = $derived(content && isTerminal ? terminalSessionId(content) : '');
	const terminalProject = $derived(content?.project ?? content?.title);
	const codingSession = $derived(terminalId ? app.state.codingSessions[terminalId] : undefined);
	const artifactStatus = $derived(artifact?.status);
	const useStaticTerminal = $derived(
		isTerminal &&
			(artifactStatus === 'ended' || codingSession?.exitCode != null) &&
			(!codingSession || codingSession.output.length === 0)
	);
	const displayBody = $derived(
		viewingVersion != null ? versionBody : (content?.body ?? '')
	);
	const hasCaption = $derived(
		!!displayBody?.trim() && view !== 'markdown' && view !== 'html' && !isTerminal
	);
	const canEdit = $derived(
		!!artifact && (artifact.kind === 'markdown' || artifact.kind === 'text') && viewingVersion == null
	);
	const showHistoryButton = $derived(
		!!artifact && (artifact.version > 1 || artifact.kind === 'markdown' || artifact.kind === 'text')
	);
	const isEditableKind = $derived(artifact?.kind === 'markdown' || artifact?.kind === 'text');
	const terminalEnded = $derived(
		isTerminal && (artifactStatus === 'ended' || codingSession?.exitCode != null)
	);
	const terminalLost = $derived(terminalEnded && codingSession?.exitCode === -1);
	const bodyFill = $derived(
		editing || isTerminal || view === 'html' || view === 'pdf'
	);

	$effect(() => {
		if (!content) {
			showHistory = false;
			viewingVersion = null;
			editing = false;
			menuOpen = false;
		}
	});

	let lastContentId: string | null = $state(null);

	$effect(() => {
		const id = content?.id ?? null;
		if (id === lastContentId) return;
		lastContentId = id;
		viewingVersion = null;
		versionBody = '';
		editing = false;
	});

	$effect(() => {
		if (!content || view !== 'markdown' || editing) {
			if (!editing) html = '';
			markdownLoading = false;
			return;
		}
		const body = displayBody;
		markdownLoading = true;
		void renderMarkdown(body).then((result) => {
			html = result;
			markdownLoading = false;
		});
	});

	$effect(() => {
		if (!content || view !== 'text' || !content.url || editing) {
			if (!editing) textPreview = '';
			return;
		}
		const url = resolveFileUrl(content.url);
		void fetch(url, { credentials: 'include' })
			.then((response) => response.text())
			.then((text) => {
				textPreview = text;
			})
			.catch(() => {
				textPreview = 'Could not load file preview.';
			});
	});

	$effect(() => {
		if (!content || view !== 'html' || !content.url) {
			htmlSrcdoc = undefined;
			htmlLoading = false;
			return;
		}
		const url = resolveFileUrl(content.url);
		htmlLoading = true;
		void fetch(url, { credentials: 'include' })
			.then((response) => {
				if (!response.ok) throw new Error(String(response.status));
				return response.text();
			})
			.then((text) => {
				htmlSrcdoc = text;
				htmlLoading = false;
			})
			.catch(() => {
				htmlSrcdoc = '<p>Could not load HTML file.</p>';
				htmlLoading = false;
			});
	});

	$effect(() => {
		if (html && container) {
			void renderMermaidDiagrams(container);
		}
	});

	async function loadHistory() {
		if (!artifact?.id) return;
		historyLoading = true;
		try {
			const data = await getArtifact(artifact.id);
			historyVersions = [...data.versions].sort((a, b) => b.version - a.version);
		} catch {
			historyVersions = [];
		} finally {
			historyLoading = false;
		}
	}

	async function toggleHistory() {
		if (showHistory) {
			showHistory = false;
			viewingVersion = null;
			return;
		}
		showHistory = true;
		await loadHistory();
	}

	async function viewVersion(version: number) {
		if (!artifact?.id) return;
		versionLoading = true;
		try {
			const data = await getArtifactVersion(artifact.id, version);
			versionBody = data.body;
			viewingVersion = version;
			editing = false;
		} catch {
			versionBody = 'Could not load version.';
			viewingVersion = version;
		} finally {
			versionLoading = false;
		}
	}

	function returnToLatest() {
		viewingVersion = null;
		versionBody = '';
	}

	function startEdit() {
		if (!canEdit || !content) return;
		editDraft = content.body;
		editing = true;
		showHistory = false;
		viewingVersion = null;
	}

	function cancelEdit() {
		editing = false;
		editDraft = '';
	}

	function saveEdit() {
		if (!artifact?.id) return;
		onSaveEdit(artifact.id, editDraft);
		editing = false;
		editDraft = '';
	}

	async function copy() {
		if (!content) return;
		const body = displayBody;
		try {
			if ((view === 'markdown' || view === 'html') && body) {
				await copyStageContent(body);
			} else if (content.url) {
				const response = await fetch(resolveFileUrl(content.url), { credentials: 'include' });
				const blob = await response.blob();
				await navigator.clipboard.write([new ClipboardItem({ [blob.type]: blob })]);
			} else if (body) {
				await copyStageContent(body);
			}
			copied = true;
			if (copiedTimer) clearTimeout(copiedTimer);
			copiedTimer = setTimeout(() => {
				copied = false;
			}, 2000);
		} catch {
			// clipboard failed silently
		}
	}

	async function share() {
		if (!content || sharing) return;
		sharing = true;
		const body = displayBody;
		try {
			if ((view === 'markdown' || view === 'html') && body) {
				shareOk = await shareStageContent(content.title ?? 'Bark', body);
			} else if (content.url && navigator.share) {
				await navigator.share({
					title: content.title ?? 'Bark',
					url: content.url
				});
			}
		} finally {
			sharing = false;
		}
	}

	function exportFile() {
		if (!content) return;
		const body = displayBody;
		const name = (content.title ?? 'bark-export').replace(/\s+/g, '-').toLowerCase();
		if (view === 'html' && body && !content.url) {
			exportStageContent(`${name}.html`, body);
			return;
		}
		if (content.url) {
			const ext = content.url.split('?')[0]?.split('.').pop() ?? 'bin';
			exportStageContent(`${name}.${ext}`, content.url, true);
			return;
		}
		exportStageContent(`${name}.md`, body);
	}

	function closeMenu() {
		menuOpen = false;
	}

	function toggleMenu() {
		menuOpen = !menuOpen;
	}

	function onWindowClick(event: MouseEvent) {
		if (!menuOpen) return;
		const target = event.target;
		if (target instanceof Node && menuWrap?.contains(target)) return;
		menuOpen = false;
	}

	async function restartSession() {
		if (!artifact?.id || restarting) return;
		restarting = true;
		try {
			await app.restartCodingSession(artifact.id);
		} finally {
			restarting = false;
		}
	}
</script>

{#if content}
	<section
		class={[
			'stage-pane__inner flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden',
			split && focused && 'stage-pane__inner--focused'
		]}
		onpointerdowncapture={onFocus}
		onfocusincapture={onFocus}
	>
		<header class="stage-card__header safe-x">
			<div class="min-w-0">
				<h2 class="m3-title-medium m-0 truncate">
					{#if viewingVersion != null}
						Version {viewingVersion}
					{:else if isTerminal}
						{terminalProject ?? 'Coding session'}
					{:else}
						{content.title ?? 'Stage'}
					{/if}
				</h2>
				{#if viewingVersion != null}
					<p class="m3-body-small m-0 mt-0.5">read-only</p>
				{:else if content.kind && !isTerminal}
					<p class="m3-body-small m-0 mt-0.5">{content.kind}</p>
				{:else if isTerminal}
					<p class="m3-body-small m-0 mt-0.5">terminal</p>
				{/if}
			</div>
			<div class="flex items-center gap-1 shrink-0">
				{#if viewingVersion != null}
					<button type="button" class="m3-tonal-button stage-latest-chip" onclick={returnToLatest}>
						Latest
					</button>
				{:else if showHistoryButton}
					<button
						type="button"
						class={['m3-icon-button', showHistory && 'm3-icon-button--active']}
						aria-label="Version history"
						aria-expanded={showHistory}
						onclick={() => void toggleHistory()}
					>
						<M3Icon name="history" size={20} />
					</button>
				{/if}
				{#if canEdit && !editing}
					<button type="button" class="m3-icon-button" aria-label="Edit" onclick={startEdit}>
						<M3Icon name="edit" size={20} />
					</button>
				{/if}
				{#if artifact}
					<div class="stage-menu-wrap" bind:this={menuWrap}>
						<button
							type="button"
							class="m3-icon-button"
							aria-label="More actions"
							aria-expanded={menuOpen}
							aria-haspopup="menu"
							onclick={toggleMenu}
						>
							<M3Icon name="more_vert" size={20} />
						</button>
						{#if menuOpen}
							<div class="stage-menu" role="menu">
								<button
									type="button"
									class="stage-menu__item"
									role="menuitem"
									onclick={() => {
										closeMenu();
										renameOpen = true;
									}}
								>
									<M3Icon name="edit" size={18} />
									<span>Rename</span>
								</button>
								<button
									type="button"
									class="stage-menu__item"
									role="menuitem"
									onclick={() => {
										closeMenu();
										onPin(artifact.id, !artifact.pinned);
									}}
								>
									<M3Icon name={artifact.pinned ? 'keep_off' : 'keep'} size={18} />
									<span>{artifact.pinned ? 'Unpin' : 'Pin'}</span>
								</button>
								<button
									type="button"
									class="stage-menu__item stage-menu__item--destructive"
									role="menuitem"
									onclick={() => {
										closeMenu();
										deleteOpen = true;
									}}
								>
									<M3Icon name="delete" size={18} />
									<span>Delete</span>
								</button>
							</div>
						{/if}
					</div>
				{/if}
				{#if isTerminal && terminalEnded && artifact?.id}
					<button
						type="button"
						class="m3-tonal-button stage-restart-chip"
						disabled={restarting}
						onclick={() => void restartSession()}
					>
						{#if restarting}
							<span class="m3-spinner" aria-hidden="true"></span>
						{:else}
							Restart
						{/if}
					</button>
				{:else if isTerminal}
					<button
						type="button"
						class="m3-icon-button"
						aria-label="Stop session"
						disabled={codingSession?.exitCode != null || artifactStatus === 'ended'}
						onclick={() => app.stopCodingSession(terminalId)}
					>
						<M3Icon name="stop_circle" size={20} />
					</button>
				{:else if !editing}
					<button type="button" class="m3-icon-button" aria-label="Copy" onclick={copy}>
						{#if copied}
							<span class="m3-label-medium stage-copied">Copied!</span>
						{:else}
							<M3Icon name="content_copy" size={20} />
						{/if}
					</button>
					{#if shareOk}
						<button
							type="button"
							class={['m3-icon-button', sharing && 'm3-icon-button--disabled']}
							aria-label="Share"
							disabled={sharing}
							onclick={share}
						>
							{#if sharing}
								<span class="m3-spinner" aria-hidden="true"></span>
							{:else}
								<M3Icon name="share" size={20} />
							{/if}
						</button>
					{/if}
					<button type="button" class="m3-icon-button" aria-label="Export" onclick={exportFile}>
						<M3Icon name="download" size={20} />
					</button>
				{/if}
			</div>
		</header>

		{#if showHistory && artifact?.id}
			<div class="stage-history-panel safe-x">
				{#if historyLoading}
					<p class="m3-body-small m-0">Loading versions…</p>
				{:else if historyVersions.length === 0}
					<p class="m3-body-small m-0">No version history.</p>
				{:else}
					<ul class="stage-history-list list-none m-0 p-0">
						{#each historyVersions as entry (entry.version)}
							<li>
								<button
									type="button"
									class={[
										'stage-history-item',
										viewingVersion === entry.version && 'stage-history-item--active'
									]}
									onclick={() => void viewVersion(entry.version)}
								>
									<span class="m3-label-medium">v{entry.version}</span>
									<span class="m3-body-small">
										{formatArtifactAuthor(entry.author)} · {formatRelativeTime(entry.createdAt)}
									</span>
								</button>
							</li>
						{/each}
					</ul>
				{/if}
			</div>
		{/if}

		<article
			class={[
				isTerminal && !useStaticTerminal
					? 'stage-terminal-body flex min-h-0 flex-1 flex-col'
					: 'flex min-h-0 flex-1 flex-col overflow-y-auto px-5 pb-6 pt-2 md:px-6',
				bodyFill && 'stage-body--fill'
			]}
		>
			{#if editing && isEditableKind}
				<div class="stage-edit flex h-full min-h-0 flex-col">
					<textarea
						class="stage-edit__field"
						bind:value={editDraft}
						aria-label="Edit artifact content"
					></textarea>
					<div class="flex justify-end gap-2 mt-3">
						<button type="button" class="m3-text-button" onclick={cancelEdit}>Cancel</button>
						<button type="button" class="m3-filled-button" onclick={saveEdit}>Save</button>
					</div>
				</div>
			{:else if versionLoading}
				<p class="m3-body-medium stage-loading">Loading version…</p>
			{:else if useStaticTerminal}
				<div class="stage-static-terminal flex min-h-0 flex-1 flex-col">
					<p class="stage-static-terminal__badge m3-label-medium">
						{terminalLost ? 'Session lost' : 'Session ended'}
					</p>
					{#if terminalLost}
						<p class="m3-body-small m-0">The server no longer has this session. Restart to continue in the same project.</p>
					{/if}
					{#if artifact?.id}
						<button
							type="button"
							class="m3-filled-button stage-static-terminal__restart"
							disabled={restarting}
							onclick={() => void restartSession()}
						>
							{#if restarting}
								<span class="m3-spinner" aria-hidden="true"></span>
								Restarting…
							{:else}
								Restart session
							{/if}
						</button>
					{/if}
					<pre class="stage-static-terminal__scroll">{displayBody || 'No output captured.'}</pre>
				</div>
			{:else if isTerminal && terminalId}
				{#key terminalId}
					<TerminalStage
						sessionId={terminalId}
						project={terminalProject}
						session={codingSession}
						artifactId={artifact?.id}
						onRestart={restartSession}
						restarting={restarting}
					/>
				{/key}
			{:else if view === 'image' && content.url}
				<figure class="stage-file stage-file--image">
					<img src={resolveFileUrl(content.url)} alt={content.title ?? 'Image'} />
					{#if hasCaption}
						<figcaption class="m3-body-small mt-2">{displayBody}</figcaption>
					{/if}
				</figure>
			{:else if view === 'pdf' && content.url}
				<iframe class="stage-file stage-file--pdf" src={resolveFileUrl(content.url)} title={content.title ?? 'PDF'}></iframe>
				{#if hasCaption}
					<p class="m3-body-small mt-2">{displayBody}</p>
				{/if}
			{:else if view === 'video' && content.url}
				<video class="stage-file stage-file--video" src={resolveFileUrl(content.url)} controls>
					<track kind="captions" />
				</video>
				{#if hasCaption}
					<p class="m3-body-small mt-2">{displayBody}</p>
				{/if}
			{:else if view === 'audio' && content.url}
				<audio class="stage-file stage-file--audio" src={resolveFileUrl(content.url)} controls></audio>
				{#if hasCaption}
					<p class="m3-body-small mt-2">{displayBody}</p>
				{/if}
			{:else if view === 'text' && content.url && viewingVersion == null}
				<pre class="stage-file stage-file--text">{textPreview || 'Loading…'}</pre>
			{:else if view === 'text' && (viewingVersion != null || !content.url)}
				<pre class="stage-file stage-file--text">{displayBody}</pre>
			{:else if view === 'html'}
				{#if content.url}
					{#if htmlLoading && !htmlSrcdoc}
						<p class="m3-body-medium stage-loading">Loading…</p>
					{:else}
						<iframe
							class="stage-file stage-file--html"
							title={content.title ?? 'HTML'}
							sandbox="allow-scripts"
							srcdoc={htmlSrcdoc}
						></iframe>
					{/if}
				{:else}
					<iframe
						class="stage-file stage-file--html"
						title={content.title ?? 'HTML'}
						sandbox="allow-scripts"
						srcdoc={displayBody}
					></iframe>
				{/if}
			{:else if view === 'markdown'}
				{#if markdownLoading && !html}
					<p class="m3-body-medium stage-loading">Loading…</p>
				{:else}
					<div bind:this={container} class="markdown-stage {displayBody.includes('```') ? 'full-width' : ''}">
						{@html html}
					</div>
				{/if}
			{:else if content.url}
				<div class="stage-file stage-file--download">
					<M3Icon name="draft" size={32} />
					<p class="m3-body-medium m-0 mt-2">{content.title ?? 'File'}</p>
					{#if content.mime}
						<p class="m3-body-small m-0 mt-1">{content.mime}</p>
					{/if}
					{#if hasCaption}
						<p class="m3-body-small m-0 mt-2">{displayBody}</p>
					{/if}
					<a class="m3-tonal-button mt-4 inline-flex" href={resolveFileUrl(content.url)} download>
						<M3Icon name="download" size={18} />
						<span class="ml-1">Download</span>
					</a>
				</div>
			{/if}
		</article>
	</section>
{/if}

{#if renameOpen && artifact}
	<ArtifactRenameDialog
		title={artifact.title}
		onCancel={() => (renameOpen = false)}
		onSave={(title) => {
			onRename(artifact.id, title);
			renameOpen = false;
		}}
	/>
{/if}

{#if deleteOpen && artifact}
	<ArtifactDeleteDialog
		title={artifact.title}
		onCancel={() => (deleteOpen = false)}
		onConfirm={() => {
			onDelete(artifact.id);
			deleteOpen = false;
		}}
	/>
{/if}

<svelte:window onclick={onWindowClick} />
