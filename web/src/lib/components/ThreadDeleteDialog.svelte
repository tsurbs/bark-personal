<script lang="ts">
	import M3Icon from './M3Icon.svelte';

	let {
		title,
		onConfirm,
		onCancel
	}: {
		title: string;
		onConfirm: (keepContext: boolean) => void | Promise<void>;
		onCancel: () => void;
	} = $props();

	let keepContext = $state(true);
	let deleting = $state(false);

	async function handleDelete() {
		if (deleting) return;
		deleting = true;
		try {
			await onConfirm(keepContext);
		} finally {
			deleting = false;
		}
	}

	function handleKeydown(e: KeyboardEvent) {
		if (e.key === 'Escape') onCancel();
	}
</script>

<svelte:window onkeydown={handleKeydown} />

<div class="m3-dialog-scrim safe-top safe-bottom">
	<button type="button" class="m3-dialog-scrim__backdrop" aria-label="Close dialog" onclick={onCancel}
	></button>
	<div
		class="m3-dialog"
		role="dialog"
		aria-modal="true"
		aria-labelledby="thread-delete-title"
		tabindex="-1"
	>
		<div class="m3-dialog__content">
			<div class="flex items-start gap-3 mb-4">
				<M3Icon name="delete" size={28} />
				<div>
					<h2 id="thread-delete-title" class="m3-title-large m-0">Delete thread?</h2>
					<p class="m3-body-medium mt-2 mb-0">
						<span class="thread-delete-name">{title || 'Untitled'}</span> will be removed from your thread list.
					</p>
					<label class="m3-checkbox mt-4">
						<input type="checkbox" bind:checked={keepContext} disabled={deleting} />
						<span class="m3-checkbox__label">
							<span class="m3-label-large">Keep context in memory</span>
							<span class="m3-body-small block mt-1">
								Bark can still recall this conversation, but messages will be deleted.
							</span>
						</span>
					</label>
				</div>
			</div>
		</div>
		<div class="m3-dialog__actions">
			<button type="button" class="m3-text-button" disabled={deleting} onclick={onCancel}>Cancel</button>
			<button
				type="button"
				class="m3-filled-button m3-filled-button--destructive"
				disabled={deleting}
				onclick={() => void handleDelete()}
			>
				Delete
			</button>
		</div>
	</div>
</div>

<style>
	.thread-delete-name {
		color: var(--md-sys-color-on-surface);
		font-weight: 550;
	}
</style>
