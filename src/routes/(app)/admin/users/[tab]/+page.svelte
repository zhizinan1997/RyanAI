<script lang="ts">
	import { goto } from '$app/navigation';
	import { page } from '$app/stores';
	import { onMount } from 'svelte';

	// The admin pages moved into Settings; /admin/users/groups?id=<id> opens that group.
	onMount(() => {
		const id = $page.url.searchParams.get('id');
		const tab = $page.params.tab;
		const target =
			tab === 'groups'
				? `/settings/admin/groups${id ? `/${encodeURIComponent(id)}` : ''}`
				: tab === 'credit'
					? '/settings/admin/credit-stats'
					: tab === 'creditLog'
						? '/settings/admin/credit-log'
						: tab === 'checkin'
							? '/settings/admin/checkin'
							: '/settings/admin/users';
		goto(target, { replaceState: true });
	});
</script>
