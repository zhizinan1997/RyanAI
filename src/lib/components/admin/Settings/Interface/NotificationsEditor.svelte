<script lang="ts">
	import dayjs from 'dayjs';
	import Switch from '$lib/components/common/Switch.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import SettingsSelect from '$lib/components/common/SettingsSelect.svelte';
	import XMark from '$lib/components/icons/XMark.svelte';
	import type { Notification } from '$lib/types';
	import { getContext } from 'svelte';
	import type { Writable } from 'svelte/store';
	import type { i18n as i18nType } from 'i18next';
	const i18n: Writable<i18nType> = getContext('i18n');

	export let notifications: Notification[] = [];
	export let deletedNotificationIds: string[] = [];

	const typeDots: Record<string, string> = {
		info: 'bg-sky-500',
		success: 'bg-emerald-500',
		warning: 'bg-amber-500',
		error: 'bg-rose-500'
	};

	const deleteNotificationItem = (notification: Notification) => {
		if (
			!notification.id.startsWith('local-') &&
			!deletedNotificationIds.includes(notification.id)
		) {
			deletedNotificationIds = [...deletedNotificationIds, notification.id];
		}

		notifications = notifications.filter((item) => item.id !== notification.id);
	};

	const statusLabel = (notification: Notification) => {
		if (notification.id.startsWith('local-')) {
			return notification.active
				? $i18n.t('Unsaved')
				: `${$i18n.t('Unsaved')} · ${$i18n.t('Draft')}`;
		}
		if (!notification.active || !notification.published_at) {
			return $i18n.t('Draft');
		}
		return `${$i18n.t('Published')} · ${dayjs(notification.published_at * 1000)
			.locale($i18n.language)
			.format('YYYY-MM-DD HH:mm')}`;
	};
</script>

<div class="flex flex-col gap-1.5">
	{#each notifications as notification (notification.id)}
		<div
			class="rounded-lg border border-base-100/60 px-2 py-1.5 transition focus-within:border-blue-400 dark:border-base-850/60 dark:focus-within:border-blue-500"
			id="notification-item-{notification.id}"
		>
			<div class="flex items-center gap-1">
				<span
					class="ms-1 size-1.5 shrink-0 rounded-full {typeDots[notification.type] ?? typeDots.info}"
					aria-hidden="true"
				></span>
				<SettingsSelect
					bind:value={notification.type}
					required
					ariaLabel={$i18n.t('Type')}
					className="w-20 shrink-0"
					selectClassName="!h-6 !border-transparent !bg-transparent !ps-1 dark:!bg-transparent"
				>
					<option value="info" class="text-base-900">{$i18n.t('Info')}</option>
					<option value="success" class="text-base-900">{$i18n.t('Success')}</option>
					<option value="warning" class="text-base-900">{$i18n.t('Warning')}</option>
					<option value="error" class="text-base-900">{$i18n.t('Error')}</option>
				</SettingsSelect>

				<input
					class="h-6 min-w-0 flex-1 bg-transparent text-[0.8125rem] font-medium text-base-800 outline-hidden placeholder:font-normal placeholder:text-base-300 dark:text-base-100 dark:placeholder:text-base-700"
					placeholder={$i18n.t('Title')}
					aria-label={$i18n.t('Title')}
					bind:value={notification.title}
				/>

				<Tooltip content={$i18n.t('Delete')}>
					<button
						class="flex size-6 shrink-0 items-center justify-center rounded-md text-base-400 transition hover:bg-base-100 hover:text-base-700 dark:text-base-600 dark:hover:bg-base-850 dark:hover:text-base-300"
						type="button"
						aria-label={$i18n.t('Delete')}
						on:click={() => deleteNotificationItem(notification)}
					>
						<XMark className="size-3.5" />
					</button>
				</Tooltip>
			</div>

			<textarea
				class="mt-0.5 block min-h-10 max-h-60 w-full resize-none bg-transparent px-1 text-xs leading-5 text-base-700 outline-hidden placeholder:text-base-300 dark:text-base-300 dark:placeholder:text-base-700 [field-sizing:content]"
				placeholder={$i18n.t('Content (Markdown supported)')}
				aria-label={$i18n.t('Content')}
				rows="2"
				bind:value={notification.content}
			></textarea>

			<div
				class="mt-1 flex flex-wrap items-center justify-between gap-x-3 gap-y-1 border-t border-base-100/60 px-1 pt-1.5 dark:border-base-850/60"
			>
				<span class="text-[0.6875rem] tabular-nums text-base-400 dark:text-base-500">
					{statusLabel(notification)}
				</span>

				<div class="flex items-center gap-3">
					<div class="flex items-center gap-1.5 text-[0.6875rem] text-base-500 dark:text-base-400">
						<Tooltip
							content={$i18n.t(
								'Users must open it and choose “I have read”. “Mark all as read” skips it.'
							)}
						>
							<span
								id="notification-ack-label-{notification.id}"
								class="cursor-help underline decoration-base-300 decoration-dotted underline-offset-2 dark:decoration-base-600"
							>
								{$i18n.t('Requires acknowledgement')}
							</span>
						</Tooltip>
						<Switch
							id="notification-ack-{notification.id}"
							ariaLabelledbyId="notification-ack-label-{notification.id}"
							state={!notification.dismissible}
							on:change={(e) => {
								notification.dismissible = !e.detail;
							}}
						/>
					</div>

					<div class="flex items-center gap-1.5 text-[0.6875rem] text-base-500 dark:text-base-400">
						<span id="notification-published-label-{notification.id}">{$i18n.t('Published')}</span>
						<Switch
							id="notification-published-{notification.id}"
							ariaLabelledbyId="notification-published-label-{notification.id}"
							bind:state={notification.active}
						/>
					</div>
				</div>
			</div>
		</div>
	{/each}
</div>
