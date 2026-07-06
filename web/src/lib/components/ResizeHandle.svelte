<script lang="ts">
	let {
		onRatio,
		onReset,
		label
	}: {
		onRatio: (ratio: number) => void;
		onReset: () => void;
		label: string;
	} = $props();

	let element = $state<HTMLDivElement | null>(null);
	let dragging = $state(false);
	let savedBodyUserSelect = '';
	let savedBodyCursor = '';

	function computeRatio(clientX: number): number {
		const parent = element?.parentElement;
		if (!parent) return 0.5;
		const rect = parent.getBoundingClientRect();
		const ratio = (clientX - rect.left) / rect.width;
		return Math.min(0.95, Math.max(0.05, ratio));
	}

	function applyBodyDragStyles() {
		savedBodyUserSelect = document.body.style.userSelect;
		savedBodyCursor = document.body.style.cursor;
		document.body.style.userSelect = 'none';
		document.body.style.cursor = 'col-resize';
	}

	function restoreBodyDragStyles() {
		document.body.style.userSelect = savedBodyUserSelect;
		document.body.style.cursor = savedBodyCursor;
	}

	function stopDragging(event: PointerEvent) {
		if (!dragging) return;
		if (element?.hasPointerCapture(event.pointerId)) {
			element.releasePointerCapture(event.pointerId);
		}
		dragging = false;
		restoreBodyDragStyles();
	}

	function handlePointerDown(event: PointerEvent) {
		if (!element) return;
		element.setPointerCapture(event.pointerId);
		dragging = true;
		applyBodyDragStyles();
		onRatio(computeRatio(event.clientX));
	}

	function handlePointerMove(event: PointerEvent) {
		if (!dragging) return;
		onRatio(computeRatio(event.clientX));
	}

	$effect(() => {
		return () => {
			if (dragging) {
				restoreBodyDragStyles();
			}
		};
	});
</script>

<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
<div
	bind:this={element}
	role="separator"
	aria-orientation="vertical"
	aria-label={label}
	tabindex="0"
	class="resize-handle"
	class:dragging
	onpointerdown={handlePointerDown}
	onpointermove={handlePointerMove}
	onpointerup={stopDragging}
	onpointercancel={stopDragging}
	ondblclick={onReset}
></div>

<style>
	.resize-handle {
		flex: 0 0 10px;
		align-self: stretch;
		position: relative;
		cursor: col-resize;
		touch-action: none;
	}

	.resize-handle::before {
		content: '';
		position: absolute;
		top: 0;
		bottom: 0;
		left: 50%;
		width: 2px;
		border-radius: 2px;
		background: color-mix(in srgb, var(--md-sys-color-outline-variant) 60%, transparent);
		transform: translateX(-50%);
		transition:
			width 120ms,
			background 120ms;
	}

	.resize-handle:hover::before,
	.resize-handle.dragging::before {
		width: 3px;
		background: var(--md-sys-color-primary);
	}
</style>
