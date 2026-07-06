<script lang="ts">
	import M3Icon from './M3Icon.svelte';

	let {
		title,
		onSave,
		onCancel
	}: {
		title: string;
		onSave: (title: string) => void | Promise<void>;
		onCancel: () => void;
	} = $props();

	let value = $state('');
	let saving = $state(false);
	let inputEl: HTMLInputElement | undefined = $state();

	$effect(() => {
		value = title;
		queueMicrotask(() => inputEl?.focus());
	});

	async function handleSave() {
		const trimmed = value.trim();
		if (!trimmed || saving) return;
		saving = true;
		try {
			await onSave(trimmed);
		} finally {
			saving = false;
		}
	}

	function handleKeydown(e: KeyboardEvent) {
		if (e.key === 'Escape') onCancel();
		if (e.key === 'Enter') void handleSave();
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
		aria-labelledby="thread-edit-title"
		tabindex="-1"
	>
		<div class="m3-dialog__content">
			<div class="flex items-start gap-3 mb-4">
				<M3Icon name="edit" size={28} />
				<div class="min-w-0 flex-1">
					<h2 id="thread-edit-title" class="m3-title-large m-0">Rename thread</h2>
					<label class="sr-only" for="thread-edit-input">Thread title</label>
					<input
						id="thread-edit-input"
						bind:this={inputEl}
						class="m3-text-field mt-4 w-full"
						type="text"
						maxlength={256}
						bind:value
						disabled={saving}
					/>
				</div>
			</div>
		</div>
		<div class="m3-dialog__actions">
			<button type="button" class="m3-text-button" disabled={saving} onclick={onCancel}>Cancel</button>
			<button
				type="button"
				class="m3-filled-button"
				disabled={saving || !value.trim()}
				onclick={() => void handleSave()}
			>
				Save
			</button>
		</div>
	</div>
</div>
