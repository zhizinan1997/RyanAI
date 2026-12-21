<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { toast } from 'svelte-sonner';
	import { createEventDispatcher, getContext } from 'svelte';

	import Spinner from '$lib/components/common/Spinner.svelte';
	import Modal from '$lib/components/common/Modal.svelte';
	import XMark from '$lib/components/icons/XMark.svelte';
	import { defaultCreditLogCutoff, parseCreditLogCutoff } from './credit-log-cutoff.js';
	import { deleteCreditLogs } from '$lib/apis/credit/index.js';

	const i18n = getContext('i18n');
	const dispatch = createEventDispatcher();

	export let show = false;

	let loading = false;

	let input = '';
	$: if (show) input = defaultCreditLogCutoff();

	const submitHandler = async () => {
		if (loading) return;
		const timestamp = parseCreditLogCutoff(input);
		if (timestamp === null) {
			toast.error(input ? $i18n.t('Invalid format.') : $i18n.t('Timestamp cannot be empty'));
			return;
		}

		loading = true;
		try {
			const res = await deleteCreditLogs(getAccessToken(), timestamp);
			if (!res) {
				toast.error($i18n.t('Error'));
				return;
			}
			toast.success($i18n.t('Delete {{count}} Logs Successfully', { count: res.affect_rows }));
			dispatch('save');
			show = false;
		} catch (error) {
			toast.error(`${error}`);
		} finally {
			loading = false;
		}
	};
</script>

<Modal size="sm" bind:show ariaLabel={$i18n.t('Delete Logs')}>
	<div>
		<div class=" flex justify-between dark:text-gray-300 px-5 pt-4">
			<div class=" text-lg font-medium self-center">{$i18n.t('Delete Logs')}</div>
			<button
				class="self-center"
				aria-label={$i18n.t('Close modal')}
				on:click={() => {
					show = false;
				}}
			>
				<XMark className={'size-5'} />
			</button>
		</div>

		<div class="flex flex-col md:flex-row w-full px-4 pb-3 md:space-x-4 dark:text-gray-200">
			<div class=" flex flex-col w-full sm:flex-row sm:justify-center sm:space-x-6">
				<form class="flex flex-col w-full" on:submit|preventDefault={() => submitHandler()}>
					<div class="px-1">
						<div class="flex flex-col w-full mb-3">
							<label for="credit-log-cutoff" class="mb-2 text-xs text-gray-500">
								{$i18n.t('Delete Credit Logs Before This Time')}
							</label>

							<div class="flex-1">
								<input
									class="w-full rounded-lg py-2 px-4 text-sm dark:text-gray-300 dark:bg-gray-850 outline-none border border-gray-200 dark:border-gray-600 disabled:opacity-50 disabled:cursor-not-allowed"
									id="credit-log-cutoff"
									bind:value={input}
									type="datetime-local"
									required
								/>
							</div>
						</div>
					</div>

					<div class="flex justify-end text-sm font-medium">
						<button
							class="px-3.5 py-1.5 text-sm font-medium bg-black hover:bg-gray-900 text-white dark:bg-white dark:text-black dark:hover:bg-gray-100 transition rounded-full flex flex-row space-x-1 items-center {loading
								? ' cursor-not-allowed'
								: ''}"
							type="submit"
							disabled={loading}
						>
							{$i18n.t('Delete')}

							{#if loading}
								<div class="ml-2 self-center">
									<Spinner />
								</div>
							{/if}
						</button>
					</div>
				</form>
			</div>
		</div>
	</div>
</Modal>

<style>
	input::-webkit-outer-spin-button,
	input::-webkit-inner-spin-button {
		/* display: none; <- Crashes Chrome on hover */
		-webkit-appearance: none;
		margin: 0; /* <-- Apparently some margin are still there even though it's hidden */
	}

	.tabs::-webkit-scrollbar {
		display: none; /* for Chrome, Safari and Opera */
	}

	.tabs {
		-ms-overflow-style: none; /* IE and Edge */
		scrollbar-width: none; /* Firefox */
	}

	input[type='number'] {
		-moz-appearance: textfield; /* Firefox */
	}
</style>
