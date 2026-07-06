<script lang="ts">
	import { uploadFile } from '$lib/api/rest';
	import { renderChatMarkdown, resolveFileUrl } from '$lib/markdown';
	import BrandMark from './BrandMark.svelte';
	import ChatMessage from './ChatMessage.svelte';
	import ConnectionPill from './ConnectionPill.svelte';
	import M3Icon from './M3Icon.svelte';
	import OutboundQueue from './OutboundQueue.svelte';
	import ThreadSuggestBanner from './ThreadSuggestBanner.svelte';
	import type { Attachment, ChatMessage as ChatMessageType, QueuedOutbound, TurnPhase } from '$lib/types';

	let {
		messages,
		streamingText,
		statusText,
		connectivityLabel,
		threadSuggestReason,
		attachments,
		mobile = false,
		loadingMessages = false,
		turnPhase = 'idle',
		outboundQueue = [],
		queuedOfflineCount = 0,
		activeThreadId = null,
		creatingThread = false,
		onSend,
		onCancel,
		onNewThread,
		onOpenStage,
		onOpenAttachment,
		onThreadSuggestStart,
		onThreadSuggestStay,
		onUploadError,
		onEditQueued,
		onEditMessage,
		onSwitchBranch,
		artifactCount = 0,
		stageOpen = false,
		hasUnseenArtifacts = false,
		onOpenArtifactShelf
	}: {
		messages: ChatMessageType[];
		streamingText: string;
		statusText: string;
		connectivityLabel: string | null;
		threadSuggestReason: string | null;
		attachments: Attachment[];
		mobile?: boolean;
		loadingMessages?: boolean;
		turnPhase?: TurnPhase;
		outboundQueue?: QueuedOutbound[];
		queuedOfflineCount?: number;
		activeThreadId?: string | null;
		creatingThread?: boolean;
		onSend: (text: string, attachmentPaths: string[]) => void;
		onCancel: () => void;
		onNewThread: () => void;
		onOpenStage: (message: ChatMessageType) => void;
		onOpenAttachment?: (attachment: Attachment) => void;
		onThreadSuggestStart: () => void;
		onThreadSuggestStay: () => void;
		onUploadError?: (message: string) => void;
		onEditQueued?: (id: string) => { text: string; attachments?: string[] } | null;
		onEditMessage?: (id: string, text: string) => void;
		onSwitchBranch?: (messageId: string) => void;
		artifactCount?: number;
		stageOpen?: boolean;
		hasUnseenArtifacts?: boolean;
		onOpenArtifactShelf?: () => void;
	} = $props();

	let draft = $state('');
	let pendingAttachments = $state<string[]>([]);
	let uploading = $state(false);
	const examplePrompts = ['Plan my day', 'Find that note', 'Draft a reply', 'Set a reminder'];
	const streamingHtml = $derived(streamingText ? renderChatMarkdown(streamingText) : '');
	const composerDisabled = $derived(!activeThreadId || creatingThread);
	const isTurnActive = $derived(turnPhase !== 'idle');
	const showThinking = $derived(
		turnPhase === 'thinking' && !streamingText && !statusText
	);
	const footerStatus = $derived(
		statusText || (showThinking ? 'Thinking…' : '')
	);
	const sendDisabled = $derived(
		uploading || composerDisabled || (!draft.trim() && pendingAttachments.length === 0)
	);

	function handleKeydown(e: KeyboardEvent) {
		if (e.key === 'Enter' && !e.shiftKey) {
			e.preventDefault();
			submit();
		}
	}

	function submit() {
		if (sendDisabled && !isTurnActive) return;
		if (isTurnActive) {
			const text = draft.trim();
			if (!text && pendingAttachments.length === 0) return;
			onSend(text, pendingAttachments);
			draft = '';
			pendingAttachments = [];
			return;
		}
		const text = draft.trim();
		if (!text && pendingAttachments.length === 0) return;
		onSend(text, pendingAttachments);
		draft = '';
		pendingAttachments = [];
	}

	function handleComposerAction() {
		if (isTurnActive) {
			onCancel();
			return;
		}
		submit();
	}

	async function handleFiles(files: FileList | null) {
		if (!files?.length) return;
		uploading = true;
		try {
			for (const file of Array.from(files)) {
				const result = await uploadFile(file);
				pendingAttachments = [...pendingAttachments, result.path];
			}
		} catch {
			onUploadError?.('Upload failed — try again');
		} finally {
			uploading = false;
		}
	}

	function useExamplePrompt(prompt: string) {
		if (!activeThreadId) {
			onNewThread();
		}
		draft = prompt;
	}

	function handleEditQueued(id: string) {
		const restored = onEditQueued?.(id);
		if (!restored) return;
		draft = restored.text;
		pendingAttachments = restored.attachments ? [...restored.attachments] : [];
	}
</script>

<section class="relative flex h-full min-w-0 flex-1 flex-col">
	<div class="absolute right-4 top-4 z-10 flex items-center gap-2 safe-top">
		{#if !stageOpen && artifactCount > 0 && onOpenArtifactShelf}
			<button
				type="button"
				class="artifact-shelf-trigger"
				aria-label="{artifactCount} thread artifact{artifactCount === 1 ? '' : 's'}"
				onclick={onOpenArtifactShelf}
			>
				<M3Icon name="layers" size={18} />
				<span class="artifact-shelf-trigger__count">{artifactCount}</span>
				{#if hasUnseenArtifacts}
					<span class="artifact-shelf-trigger__dot" aria-hidden="true"></span>
				{/if}
			</button>
		{/if}
		<ConnectionPill label={connectivityLabel} />
	</div>

	<div class="flex-1 overflow-y-auto">
		<div class="mx-auto flex min-h-full w-full max-w-[var(--bark-column-width)] flex-col gap-3 px-6 pb-4 safe-x {mobile ? 'pt-16' : 'pt-6'}">
			{#if threadSuggestReason}
				<ThreadSuggestBanner
					reason={threadSuggestReason}
					onStart={onThreadSuggestStart}
					onStay={onThreadSuggestStay}
				/>
			{/if}

			{#if loadingMessages}
				<div class="flex flex-col gap-3" aria-busy="true" aria-label="Loading messages">
					<div class="bark-skeleton bark-skeleton--user"></div>
					<div class="bark-skeleton bark-skeleton--assistant"></div>
					<div class="bark-skeleton bark-skeleton--assistant bark-skeleton--short"></div>
				</div>
			{:else if messages.length === 0 && !streamingText && !showThinking}
				<div class="bark-empty-state flex-1">
					<div class="bark-empty-state__inner">
						<BrandMark size="large" />
						<h2 class="m3-title-medium m-0 mt-2">
							{activeThreadId ? 'What should Bark help with?' : 'Start a conversation'}
						</h2>
						{#if !activeThreadId}
							<p class="m3-body-medium m-0 mt-2">Create a thread to begin chatting with Bark.</p>
							<button type="button" class="m3-filled-button mt-4" onclick={onNewThread}>
								<M3Icon name="add" size={18} />
								<span class="ml-1">New thread</span>
							</button>
						{:else}
							<div class="bark-prompt-row" aria-label="Example prompts">
								{#each examplePrompts as prompt (prompt)}
									<button type="button" class="bark-prompt-chip" onclick={() => useExamplePrompt(prompt)}>
										{prompt}
									</button>
								{/each}
							</div>
						{/if}
					</div>
				</div>
			{/if}

			{#each messages as message (message.id)}
				<ChatMessage
					{message}
					{turnPhase}
					onOpenStage={() => onOpenStage(message)}
					onOpenAttachment={onOpenAttachment}
					onEdit={onEditMessage}
					onSwitchBranch={onSwitchBranch}
				/>
			{/each}

			{#if streamingText}
				<div class="m3-message-assistant markdown-chat">
					<span class="stream-cursor">{@html streamingHtml}</span>
				</div>
			{:else if showThinking}
				<div class="m3-message-assistant m3-thinking-placeholder" aria-live="polite">
					<span class="m3-thinking-dot"></span>
					<span class="m3-thinking-dot"></span>
					<span class="m3-thinking-dot"></span>
				</div>
			{/if}

			{#if attachments.length > 0}
				<div class="chat-attachments">
					{#each attachments as file, i (`${file.url}:${i}`)}
						{#if file.mime.startsWith('image/')}
							<figure class="chat-attachment chat-attachment--image">
								<img src={resolveFileUrl(file.url)} alt={file.name} loading="lazy" />
							</figure>
						{:else}
							<a href={resolveFileUrl(file.url)} class="m3-text-button inline-flex" target="_blank" rel="noopener">
								<M3Icon name="attach_file" size={18} />
								<span class="ml-1">{file.name}</span>
							</a>
						{/if}
					{/each}
				</div>
			{/if}
		</div>
	</div>

	<footer class="m3-composer safe-bottom safe-x">
		<div class="mx-auto flex w-full max-w-[var(--bark-column-width)] flex-col gap-2">
			<OutboundQueue items={outboundQueue} onEdit={handleEditQueued} />
			{#if footerStatus}
				<p class="status-crossfade px-3 m-0">{footerStatus}</p>
			{/if}
			{#if queuedOfflineCount > 0}
				<p class="m3-body-small px-3 m-0">{queuedOfflineCount} offline message{queuedOfflineCount === 1 ? '' : 's'} waiting</p>
			{/if}
			{#if pendingAttachments.length > 0}
				<div class="flex flex-wrap gap-2">
					{#each pendingAttachments as path (path)}
						<span class="m3-chip">
							<M3Icon name="draft" size={16} />
							{path.split('/').pop()}
						</span>
					{/each}
				</div>
			{/if}
			<div class="m3-composer__row">
				<label
					class={['m3-icon-button', (uploading || composerDisabled) && 'm3-icon-button--disabled']}
					aria-label="Attach file"
					aria-disabled={uploading || composerDisabled}
				>
					{#if uploading}
						<span class="m3-spinner" aria-hidden="true"></span>
					{:else}
						<M3Icon name="attach_file" />
					{/if}
					<input
						type="file"
						class="hidden"
						multiple
						disabled={uploading || composerDisabled}
						onchange={(e) => handleFiles(e.currentTarget.files)}
					/>
				</label>
				<textarea
					class="m3-composer__field"
					placeholder={composerDisabled ? 'Start a conversation…' : 'Message Bark…'}
					rows="1"
					bind:value={draft}
					disabled={composerDisabled}
					onkeydown={handleKeydown}
				></textarea>
				<button
					type="button"
					class={[
						'm3-icon-button',
						isTurnActive ? 'm3-icon-button--stop' : 'm3-icon-button--send'
					]}
					aria-label={isTurnActive ? 'Stop response' : 'Send message'}
					disabled={!isTurnActive && sendDisabled}
					onclick={handleComposerAction}
				>
					<M3Icon name={isTurnActive ? 'stop' : 'send'} filled={!isTurnActive} />
				</button>
			</div>
		</div>
	</footer>
</section>
