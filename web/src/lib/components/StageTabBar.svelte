<script lang="ts">
	import { artifactKindIcon, type Artifact } from '$lib/types';
	import M3Icon from './M3Icon.svelte';

	let {
		artifacts,
		activeTabId,
		previewActive,
		previewTitle = 'Preview',
		unseenArtifactIds,
		canSplit,
		onSelectTab,
		onSplit,
		onClosePane
	}: {
		artifacts: Artifact[];
		activeTabId: string | null;
		previewActive: boolean;
		previewTitle?: string;
		unseenArtifactIds: Set<string>;
		canSplit: boolean;
		onSelectTab: (id: string) => void;
		onSplit: () => void;
		onClosePane: () => void;
	} = $props();

	function truncateTitle(title: string, max = 24): string {
		return title.length > max ? `${title.slice(0, max)}…` : title;
	}
</script>

<div class="stage-tab-bar">
	<div class="stage-tab-bar__tabs" role="tablist" aria-label="Thread artifacts">
		{#each artifacts as artifact (artifact.id)}
			<button
				type="button"
				class={[
					'stage-tab',
					activeTabId === artifact.id && 'stage-tab--active',
					artifact.status === 'ended' && 'stage-tab--ended',
					unseenArtifactIds.has(artifact.id) && 'stage-tab--unseen'
				]}
				role="tab"
				aria-selected={activeTabId === artifact.id}
				onclick={() => onSelectTab(artifact.id)}
			>
				<M3Icon name={artifactKindIcon(artifact.kind)} size={15} />
				<span class="stage-tab__label">{truncateTitle(artifact.title)}</span>
				{#if artifact.status === 'live'}
					<span class="stage-tab__dot stage-tab__dot--live" aria-hidden="true"></span>
				{:else if unseenArtifactIds.has(artifact.id)}
					<span class="stage-tab__dot" aria-hidden="true"></span>
				{/if}
			</button>
		{/each}
		{#if previewActive}
			<button
				type="button"
				class={['stage-tab', activeTabId === 'preview' && 'stage-tab--active']}
				role="tab"
				aria-selected={activeTabId === 'preview'}
				onclick={() => onSelectTab('preview')}
			>
				<M3Icon name="visibility" size={15} />
				<span class="stage-tab__label">{truncateTitle(previewTitle)}</span>
			</button>
		{/if}
	</div>
	<div class="stage-tab-bar__actions">
		{#if canSplit}
			<button
				type="button"
				class="m3-icon-button"
				aria-label="Open to the side"
				onclick={onSplit}
			>
				<M3Icon name="splitscreen_right" size={20} />
			</button>
		{/if}
		<button type="button" class="m3-icon-button" aria-label="Close panel" onclick={onClosePane}>
			<M3Icon name="close" size={20} />
		</button>
	</div>
</div>
