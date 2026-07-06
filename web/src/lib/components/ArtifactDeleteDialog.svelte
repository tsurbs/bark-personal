<script lang="ts">
	import M3Icon from './M3Icon.svelte';

	let {
		title,
		onConfirm,
		onCancel
	}: {
		title: string;
		onConfirm: () => void | Promise<void>;
		onCancel: () => void;
	} = $props();

	let deleting = $state(false);

	async function handleDelete() {
		if (deleting) return;
		deleting = true;
		await onConfirm();
		deleting = false;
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
		aria-labelledby="artifact-delete-title"
		tabindex="-1"
	>
		<div class="m3-dialog__content">
			<div class="flex items-start gap-3 mb-4">
				<M3Icon name="delete" size={28} />
				<div>
					<h2 id="artifact-delete-title" class="m3-title-large m-0">Delete artifact?</h2>
					<p class="m3-body-medium mt-2 mb-0">
						<span class="artifact-delete-name">{title || 'Untitled'}</span> will be removed from this thread.
					</p>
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
	.artifact-delete-name {
		color: var(--md-sys-color-on-surface);
		font-weight: 550;
	}
</style>
