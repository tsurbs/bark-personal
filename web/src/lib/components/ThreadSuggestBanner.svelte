<script lang="ts">
	let {
		reason,
		onStart,
		onStay
	}: {
		reason: string;
		onStart: () => void;
		onStay: () => void;
	} = $props();
</script>

<div class="m3-surface-container-high rounded-[var(--md-sys-shape-corner-large)] px-4 py-3" role="status">
	<p class="m3-body-medium m-0 mb-1">This seems like a new topic. Start fresh thread?</p>
	<p class="m3-body-small m-0 mb-3">{reason}</p>
	<div class="flex gap-2">
		<button type="button" class="m3-filled-button" onclick={onStart}>Start</button>
		<button type="button" class="m3-outlined-button" onclick={onStay}>Stay</button>
	</div>
</div>
