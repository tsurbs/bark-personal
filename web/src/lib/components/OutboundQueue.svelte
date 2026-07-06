<script lang="ts">
	import { fly } from 'svelte/transition';
	import M3Icon from './M3Icon.svelte';
	import type { QueuedOutbound } from '$lib/types';

	let {
		items,
		onEdit
	}: {
		items: QueuedOutbound[];
		onEdit: (id: string) => void;
	} = $props();

	function previewText(text: string): string {
		const single = text.replace(/\s+/g, ' ').trim();
		return single.length > 120 ? `${single.slice(0, 120)}…` : single;
	}

	function attachmentLabel(attachments?: string[]): string | null {
		if (!attachments?.length) return null;
		if (attachments.length === 1) {
			return attachments[0]!.split('/').pop() ?? '1 attachment';
		}
		return `${attachments.length} attachments`;
	}
</script>

{#if items.length > 0}
	<div class="bark-outbound-queue" aria-label="Queued messages">
		{#each items as item, index (item.id)}
			<div
				class="bark-outbound-queue__item"
				class:bark-outbound-queue__item--next={index === 0}
				transition:fly={{ y: 12, duration: 180 }}
			>
				<div class="bark-outbound-queue__body">
					{#if index === 0}
						<span class="bark-outbound-queue__label m3-label-medium">Next</span>
					{/if}
					<p class="bark-outbound-queue__preview m3-body-medium m-0">
						{previewText(item.text) || '(attachment only)'}
					</p>
					{#if attachmentLabel(item.attachments)}
						<span class="bark-outbound-queue__attachment m3-body-small">
							<M3Icon name="attach_file" size={14} />
							{attachmentLabel(item.attachments)}
						</span>
					{/if}
				</div>
				<button
					type="button"
					class="m3-icon-button bark-outbound-queue__edit"
					aria-label="Edit queued message"
					onclick={() => onEdit(item.id)}
				>
					<M3Icon name="edit" size={18} />
				</button>
			</div>
		{/each}
	</div>
{/if}
