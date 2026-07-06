<script lang="ts">
	type BrandMarkSize = 'small' | 'default' | 'large';

	let {
		size = 'default',
		decorative = true,
		title = 'Bark'
	}: {
		size?: BrandMarkSize;
		decorative?: boolean;
		title?: string;
	} = $props();

	const sizeClass = $derived(size === 'default' ? undefined : `bark-mark--${size}`);
</script>

<span
	class={['bark-mark', sizeClass]}
	role={decorative ? undefined : 'img'}
	aria-hidden={decorative ? 'true' : undefined}
	aria-label={decorative ? undefined : title}
>
	<svg viewBox="0 0 64 64" focusable="false" aria-hidden="true">
		{#if !decorative}
			<title>{title}</title>
		{/if}
		<path
			d="M19 45.5c-5.2-4-7.8-9.2-7.8-15.4 0-9.7 6.9-17 16.3-17 7.1 0 12.9 4.4 15.1 10.9 5.9.6 10.2 5.3 10.2 11.2 0 7.8-6.8 13.8-17.7 15.3l-3.4 6.1c-.6 1.1-2.2 1.1-2.8 0l-3.2-5.7c-2.5-.8-4.7-1.8-6.7-3.4Z"
			fill="currentColor"
			opacity="0.18"
		/>
		<path
			d="M31.5 8.8c2.7 0 4.9 2.2 4.9 4.9v14.9c0 2.7-2.2 4.9-4.9 4.9s-4.9-2.2-4.9-4.9V13.7c0-2.7 2.2-4.9 4.9-4.9Z"
			fill="currentColor"
		/>
		<path
			d="M19.2 17.1c2.4-1.3 5.4-.4 6.7 2l7.2 13c1.3 2.4.4 5.4-2 6.7s-5.4.4-6.7-2l-7.2-13c-1.3-2.4-.4-5.4 2-6.7Z"
			fill="currentColor"
		/>
		<path
			d="M43.8 17.1c2.4 1.3 3.3 4.3 2 6.7l-7.2 13c-1.3 2.4-4.3 3.3-6.7 2s-3.3-4.3-2-6.7l7.2-13c1.3-2.4 4.3-3.3 6.7-2Z"
			fill="currentColor"
		/>
		<path
			d="M22.4 41.4c0-5.1 4.1-9.2 9.2-9.2s9.2 4.1 9.2 9.2-4.1 9.2-9.2 9.2-9.2-4.1-9.2-9.2Z"
			fill="currentColor"
		/>
	</svg>
</span>
