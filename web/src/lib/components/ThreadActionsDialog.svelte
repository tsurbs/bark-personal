<script lang="ts">
	import M3Icon from './M3Icon.svelte';

	let {
		title,
		onRename,
		onDelete,
		onCancel
	}: {
		title: string;
		onRename: () => void;
		onDelete: () => void;
		onCancel: () => void;
	} = $props();

	function handleKeydown(e: KeyboardEvent) {
		if (e.key === 'Escape') onCancel();
	}
</script>

<svelte:window onkeydown={handleKeydown} />

<div class="m3-dialog-scrim safe-top safe-bottom">
	<button type="button" class="m3-dialog-scrim__backdrop" aria-label="Close dialog" onclick={onCancel}
	></button>
	<div
		class="m3-dialog m3-dialog--actions"
		role="dialog"
		aria-modal="true"
		aria-labelledby="thread-actions-title"
		tabindex="-1"
	>
		<div class="m3-dialog__content">
			<h2 id="thread-actions-title" class="m3-title-large m-0 truncate">
				{title || 'Untitled'}
			</h2>
			<p class="m3-body-small mt-2 mb-0">Thread options</p>
			<div class="m3-action-list mt-4">
				<button type="button" class="m3-action-list__item" onclick={onRename}>
					<M3Icon name="edit" size={20} />
					Rename
				</button>
				<button type="button" class="m3-action-list__item m3-action-list__item--destructive" onclick={onDelete}>
					<M3Icon name="delete" size={20} />
					Delete
				</button>
			</div>
		</div>
		<div class="m3-dialog__actions">
			<button type="button" class="m3-text-button" onclick={onCancel}>Cancel</button>
		</div>
	</div>
</div>
