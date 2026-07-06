<script lang="ts">
	import { formatRelativeTime, type Thread } from '$lib/types';
	import BrandMark from './BrandMark.svelte';
	import M3Icon from './M3Icon.svelte';
	import ThreadActionsDialog from './ThreadActionsDialog.svelte';
	import ThreadDeleteDialog from './ThreadDeleteDialog.svelte';
	import ThreadEditDialog from './ThreadEditDialog.svelte';

	let {
		threads,
		activeThreadId,
		creatingThread = false,
		optimisticThreadId = null,
		onSelect,
		onNew,
		onRename,
		onDelete
	}: {
		threads: Thread[];
		activeThreadId: string | null;
		creatingThread?: boolean;
		optimisticThreadId?: string | null;
		onSelect: (id: string) => void;
		onNew: () => void;
		onRename: (id: string, title: string) => void | Promise<boolean>;
		onDelete: (id: string, keepContext: boolean) => void | Promise<boolean>;
	} = $props();

	const listDisabled = $derived(creatingThread);

	let actionsThread = $state<Thread | null>(null);
	let editThread = $state<Thread | null>(null);
	let deleteThread = $state<Thread | null>(null);

	function openActions(thread: Thread, e: MouseEvent) {
		e.stopPropagation();
		actionsThread = thread;
	}

	function startEdit() {
		if (!actionsThread) return;
		editThread = actionsThread;
		actionsThread = null;
	}

	function startDelete() {
		if (!actionsThread) return;
		deleteThread = actionsThread;
		actionsThread = null;
	}

	async function handleRename(title: string) {
		if (!editThread) return;
		const ok = await onRename(editThread.id, title);
		if (ok) editThread = null;
	}

	async function handleDelete(keepContext: boolean) {
		if (!deleteThread) return;
		const ok = await onDelete(deleteThread.id, keepContext);
		if (ok) deleteThread = null;
	}
</script>

<aside class="flex h-full w-[var(--bark-nav-width)] shrink-0 flex-col">
	<header class="flex items-center justify-between safe-top px-4 pt-4 pb-2">
		<div class="bark-brand">
			<BrandMark size="small" />
			<h1 class="bark-wordmark__title m-0">Bark</h1>
		</div>
		<button
			type="button"
			class={['m3-icon-button', creatingThread && 'm3-icon-button--disabled']}
			aria-label="New thread"
			aria-busy={creatingThread}
			disabled={creatingThread}
			onclick={onNew}
		>
			{#if creatingThread}
				<span class="m3-spinner" aria-hidden="true"></span>
			{:else}
				<M3Icon name="add" size={22} />
			{/if}
		</button>
	</header>

	<nav
		class={['flex-1 overflow-y-auto px-3 pb-3 pt-2', listDisabled && 'pointer-events-none opacity-60']}
		aria-label="Threads"
		aria-busy={listDisabled}
	>
		{#if threads.length === 0}
			<p class="m3-body-small px-3 py-2 m-0">No threads yet.</p>
		{:else}
			<ul class="flex flex-col gap-0.5 list-none m-0 p-0">
				{#each threads as thread (thread.id)}
					<li class="m3-nav-item-row">
						<button
							type="button"
							class="m3-nav-item {activeThreadId === thread.id ? 'm3-nav-item--active' : ''}"
							onclick={() => onSelect(thread.id)}
						>
							<span class="m3-nav-item__title">{thread.title || 'Untitled'}</span>
							<span class="m3-nav-item__supporting">
								{#if thread.creating || thread.id === optimisticThreadId}
									<span class="m3-chip m3-chip--creating">Creating…</span>
								{:else}
									{formatRelativeTime(thread.updated_at)}
								{/if}
							</span>
						</button>
						{#if !thread.creating && thread.id !== optimisticThreadId}
							<button
								type="button"
								class="m3-icon-button m3-nav-item__menu-btn"
								aria-label="Thread options"
								onclick={(e) => openActions(thread, e)}
							>
								<M3Icon name="more_vert" size={20} />
							</button>
						{/if}
					</li>
				{/each}
			</ul>
		{/if}
	</nav>
</aside>

{#if actionsThread}
	<ThreadActionsDialog
		title={actionsThread.title || 'Untitled'}
		onRename={startEdit}
		onDelete={startDelete}
		onCancel={() => (actionsThread = null)}
	/>
{/if}

{#if editThread}
	<ThreadEditDialog
		title={editThread.title || 'Untitled'}
		onSave={handleRename}
		onCancel={() => (editThread = null)}
	/>
{/if}

{#if deleteThread}
	<ThreadDeleteDialog
		title={deleteThread.title || 'Untitled'}
		onConfirm={handleDelete}
		onCancel={() => (deleteThread = null)}
	/>
{/if}
