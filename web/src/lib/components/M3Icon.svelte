<script lang="ts">
	let {
		name,
		filled = false,
		size = 24
	}: {
		name: string;
		filled?: boolean;
		size?: number;
	} = $props();
</script>

<span
	class="material-symbols-rounded {filled ? 'material-symbols-rounded--filled' : ''}"
	style="font-size: {size}px"
	aria-hidden="true"
>{name}</span>
