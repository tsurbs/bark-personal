<script lang="ts">
	import { extractMarkdownImageSrcs, renderChatMarkdown, resolveFileUrl } from '$lib/markdown';
	import { app } from '$lib/stores/app.svelte';
	import {
		artifactKindIcon,
		deriveArtifactTitle,
		formatRelativeTime,
		isImageMime,
		shouldAutoExpandToStage,
		type Attachment,
		type ChatMessage,
		type LlmDebugCall,
		type TurnPhase
	} from '$lib/types';
	import M3Icon from './M3Icon.svelte';

	let {
		message,
		turnPhase = 'idle',
		onOpenStage,
		onOpenAttachment,
		onEdit,
		onSwitchBranch
	}: {
		message: ChatMessage;
		turnPhase?: TurnPhase;
		onOpenStage: () => void;
		onOpenAttachment?: (attachment: Attachment) => void;
		onEdit?: (id: string, text: string) => void;
		onSwitchBranch?: (messageId: string) => void;
	} = $props();

	let editing = $state(false);
	let editDraft = $state('');

	const isUser = $derived(message.role === 'user');
	const isStageArtifact = $derived(!!message.stage);
	const isArtifactRef = $derived(!!message.artifactRef);
	const liveArtifact = $derived(
		message.artifactRef
			? app.state.artifacts.find((a) => a.id === message.artifactRef!.artifactId)
			: undefined
	);
	const isArtifact = $derived(
		!isUser &&
			(isArtifactRef || isStageArtifact || shouldAutoExpandToStage(message.content))
	);
	const hasCode = $derived(isStageArtifact ? !!message.stage?.body?.includes('```') : message.content.includes('```'));
	const title = $derived(
		liveArtifact?.title ?? message.artifactRef?.title ?? message.stage?.title ?? deriveArtifactTitle(message.content)
	);
	const artifactVersion = $derived(liveArtifact?.version ?? message.artifactRef?.version);
	const artifactUpdatedAt = $derived(liveArtifact?.updatedAt);
	const artifactKind = $derived(
		liveArtifact?.kind ?? message.artifactRef?.kind ?? message.stage?.kind ?? 'markdown'
	);
	const isLiveTerminal = $derived(liveArtifact?.status === 'live');
	const wordCount = $derived(
		(message.stage?.body ?? message.content).trim().split(/\s+/).filter(Boolean).length
	);
	const preview = $derived(
		(message.stage?.body ?? message.content)
			.replace(/^#{1,6}\s+.+$/m, '')
			.replace(/```[\s\S]*?```/g, '')
			.trim()
			.slice(0, 200)
	);
	const attachments = $derived(message.attachments ?? []);
	const contentImageSrcs = $derived(extractMarkdownImageSrcs(message.content));
	const imageAttachments = $derived(
		attachments.filter(
			(file) => isImageMime(file.mime) && !isReferencedInContent(file, contentImageSrcs)
		)
	);
	const fileAttachments = $derived(attachments.filter((file) => !isImageMime(file.mime)));
	const artifactMeta = $derived(
		isArtifactRef || isStageArtifact
			? `v${artifactVersion ?? 1} · updated ${formatRelativeTime(artifactUpdatedAt) || 'recently'}`
			: isStageArtifact && !message.stage?.body?.trim()
				? (message.stage?.kind ?? 'file')
				: `${wordCount} words${hasCode ? ' · code' : ''}`
	);
	const assistantHtml = $derived(
		!isUser && !isArtifact && message.content ? renderChatMarkdown(message.content) : ''
	);
	const statusLabel = $derived(message.status === 'offline-queued' ? 'Offline queued' : null);
	const canEdit = $derived(isUser && turnPhase === 'idle' && !!onEdit);
	const siblings = $derived(message.sibling_ids ?? []);
	const siblingIndex = $derived(siblings.indexOf(message.id));
	const siblingCount = $derived(siblings.length);
	const showSiblingNav = $derived(isUser && siblingCount > 1 && siblingIndex >= 0 && !!onSwitchBranch);
	const llmDebugJson = $derived(
		message.llmDebug?.calls?.length
			? JSON.stringify({ calls: message.llmDebug.calls }, null, 2)
			: ''
	);
	const llmDebugSummary = $derived(summarizeLlmDebug(message.llmDebug?.calls ?? []));

	function summarizeLlmDebug(calls: LlmDebugCall[]): string {
		const responses = calls.filter((call) => call.kind === 'response');
		const tools = responses.flatMap((call) =>
			(call.tool_calls ?? []).map((item) => String(item.tool_name ?? 'tool'))
		);
		const models = [...new Set(responses.map((call) => String(call.model_name ?? 'model')).filter(Boolean))];
		const parts = [`${responses.length} model call${responses.length === 1 ? '' : 's'}`];
		if (models.length) parts.push(models.join(', '));
		if (tools.length) parts.push(`${tools.length} tool call${tools.length === 1 ? '' : 's'}: ${tools.join(', ')}`);
		return parts.join(' · ');
	}

	function splitName(path: string): { stem: string; ext: string } {
		let name = path.split('/').pop()?.split(/[?#]/)[0] ?? '';
		try {
			name = decodeURIComponent(name);
		} catch {
			// keep raw name if percent-decoding fails
		}
		const dot = name.lastIndexOf('.');
		const stem = (dot > 0 ? name.slice(0, dot) : name).toLowerCase().replace(/-/g, '_');
		const ext = dot > 0 ? name.slice(dot).toLowerCase() : '';
		return { stem, ext };
	}

	/** True when the markdown body already embeds this image (mirrors backend fuzzy resolution). */
	function isReferencedInContent(file: Attachment, srcs: string[]): boolean {
		if (srcs.length === 0) return false;
		const target = splitName(file.name || file.url);
		return srcs.some((src) => {
			if (src === file.url) return true;
			const ref = splitName(src);
			if (!ref.stem) return false;
			if (ref.ext && target.ext && ref.ext !== target.ext) return false;
			return target.stem === ref.stem || target.stem.startsWith(`${ref.stem}_`);
		});
	}

	function startEdit() {
		if (!canEdit) return;
		editDraft = message.content;
		editing = true;
	}

	function cancelEdit() {
		editing = false;
		editDraft = '';
	}

	function saveEdit() {
		const trimmed = editDraft.trim();
		if (!trimmed || trimmed === message.content) {
			cancelEdit();
			return;
		}
		onEdit?.(message.id, trimmed);
		editing = false;
		editDraft = '';
	}

	function handleEditKeydown(e: KeyboardEvent) {
		if (e.key === 'Enter' && !e.shiftKey) {
			e.preventDefault();
			saveEdit();
		}
		if (e.key === 'Escape') {
			cancelEdit();
		}
	}

	function switchSibling(direction: -1 | 1) {
		if (!siblings.length || siblingIndex < 0) return;
		const nextIndex = siblingIndex + direction;
		if (nextIndex < 0 || nextIndex >= siblings.length) return;
		const targetId = siblings[nextIndex];
		if (targetId) onSwitchBranch?.(targetId);
	}

	/** Delegate clicks on inline markdown images to the content stage. */
	function stageInlineImages(node: HTMLElement) {
		function handleClick(event: MouseEvent) {
			if (!onOpenAttachment) return;
			const img = (event.target as HTMLElement).closest('img');
			if (!img || !node.contains(img)) return;
			const url = img.getAttribute('src');
			if (!url) return;
			onOpenAttachment({
				url,
				name: img.getAttribute('alt') || url.split('/').pop() || 'Image',
				mime: 'image/*'
			});
		}
		node.addEventListener('click', handleClick);
		return () => node.removeEventListener('click', handleClick);
	}
</script>

<div class="group flex flex-col gap-1 {isUser ? 'items-end' : 'items-start'}">
	{#if isUser}
		<div class="flex flex-col items-end gap-1">
			{#if editing}
				<div class="m3-message-user m3-message-user--edit flex flex-col gap-2">
					<textarea
						class="m3-composer__field w-full min-h-[4rem] resize-y"
						bind:value={editDraft}
						onkeydown={handleEditKeydown}
						aria-label="Edit message"
					></textarea>
					<div class="flex justify-end gap-2">
						<button type="button" class="m3-text-button" onclick={cancelEdit}>Cancel</button>
						<button type="button" class="m3-filled-button" onclick={saveEdit}>Save</button>
					</div>
				</div>
			{:else}
				<div class="m3-message-user">{message.content}</div>
			{/if}
			{#if statusLabel}
				<span class="m3-chip m3-chip--status">{statusLabel}</span>
			{/if}
		</div>
	{:else if isArtifact}
		<button type="button" class="artifact-card" onclick={onOpenStage} aria-label="Open in stage">
			<span class="artifact-card__icon">
				<M3Icon
					name={isStageArtifact && message.stage?.mime?.startsWith('image/')
						? 'image'
						: isStageArtifact && message.stage?.kind === 'html'
							? 'web'
							: artifactKindIcon(artifactKind)}
					size={20}
				/>
			</span>
			<span class="artifact-card__body">
				<span class="artifact-card__title-row">
					<span class="artifact-card__title">{title}</span>
					{#if isLiveTerminal}
						<span class="artifact-card__live-dot" aria-label="Live session"></span>
					{/if}
				</span>
				<span class="artifact-card__meta">{artifactMeta}</span>
				{#if preview && !isArtifactRef}
					<span class="artifact-card__preview">{preview}</span>
				{/if}
			</span>
		</button>
	{:else if message.content}
		<div class="m3-message-assistant markdown-chat" {@attach stageInlineImages}>{@html assistantHtml}</div>
	{/if}

	{#if imageAttachments.length > 0}
		<div class="chat-attachments">
			{#each imageAttachments as file, i (`${file.url}:${i}`)}
				<figure class="chat-attachment chat-attachment--image">
					{#if onOpenAttachment}
						<button type="button" class="chat-attachment__open" onclick={() => onOpenAttachment(file)}>
							<img src={resolveFileUrl(file.url)} alt={file.name} loading="lazy" />
						</button>
					{:else}
						<img src={resolveFileUrl(file.url)} alt={file.name} loading="lazy" />
					{/if}
					{#if file.name}
						<figcaption class="m3-body-small">{file.name}</figcaption>
					{/if}
				</figure>
			{/each}
		</div>
	{/if}

	{#if fileAttachments.length > 0}
		<ul class="chat-attachments chat-attachments--files list-none m-0 p-0">
			{#each fileAttachments as file, i (`${file.url}:${i}`)}
				<li>
					{#if onOpenAttachment}
						<button type="button" class="m3-text-button inline-flex" onclick={() => onOpenAttachment(file)}>
							<M3Icon name="attach_file" size={18} />
							<span class="ml-1">{file.name}</span>
						</button>
					{:else}
						<a href={resolveFileUrl(file.url)} class="m3-text-button inline-flex" target="_blank" rel="noopener">
							<M3Icon name="attach_file" size={18} />
							<span class="ml-1">{file.name}</span>
						</a>
					{/if}
				</li>
			{/each}
		</ul>
	{/if}

	{#if !isUser && turnPhase === 'idle' && llmDebugJson}
		<details class="llm-debug">
			<summary class="llm-debug__summary">
				<M3Icon name="data_object" size={16} />
				<span>LLM debug</span>
				<span class="llm-debug__meta">{llmDebugSummary}</span>
			</summary>
			<pre class="llm-debug__body">{llmDebugJson}</pre>
		</details>
	{/if}

	<div class="m3-message-actions flex items-center gap-1">
		{#if showSiblingNav}
			<div class="branch-nav flex items-center gap-0.5" aria-label="Message variants">
				<button
					type="button"
					class="m3-icon-button"
					disabled={siblingIndex <= 0 || turnPhase !== 'idle'}
					aria-label="Previous variant"
					onclick={() => switchSibling(-1)}
				>
					<M3Icon name="chevron_left" size={16} />
				</button>
				<span class="m3-body-small px-1 tabular-nums">{siblingIndex + 1}/{siblingCount}</span>
				<button
					type="button"
					class="m3-icon-button"
					disabled={siblingIndex >= siblingCount - 1 || turnPhase !== 'idle'}
					aria-label="Next variant"
					onclick={() => switchSibling(1)}
				>
					<M3Icon name="chevron_right" size={16} />
				</button>
			</div>
		{/if}
		{#if canEdit && !editing}
			<button type="button" class="m3-text-button opacity-0 group-hover:opacity-100 focus:opacity-100" onclick={startEdit} aria-label="Edit message">
				<M3Icon name="edit" size={16} />
			</button>
		{/if}
		{#if !isUser && !isArtifact && message.content.trim()}
			<button type="button" class="m3-text-button" onclick={onOpenStage}>
				<M3Icon name="open_in_full" size={16} />
				<span class="ml-1">Open in stage</span>
			</button>
		{/if}
		{#if message.created_at}
			<span class="m3-body-small px-2">{new Date(message.created_at).toLocaleTimeString()}</span>
		{/if}
	</div>
</div>
