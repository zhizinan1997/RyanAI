<script lang="ts">
	import DOMPurify from 'dompurify';

	import { getBackendConfig, getVersionUpdates } from '$lib/apis';
	import { getAdminConfig, updateAdminConfig } from '$lib/apis/auths';
	import {
		createNotification,
		deleteNotification,
		getNotifications,
		updateNotification
	} from '$lib/apis/configs';
	import BuildVersion from '$lib/components/common/BuildVersion.svelte';
	import { WEBUI_BUILD_CHANNEL, WEBUI_VERSION } from '$lib/constants';
	import { config, notifications as _notifications, showChangelog } from '$lib/stores';
	import type { Notification } from '$lib/types';
	import { compareVersion, getChangedKeys } from '$lib/utils';
	import { onMount, getContext, tick } from 'svelte';
	import { toast } from 'svelte-sonner';
	import { v4 as uuidv4 } from 'uuid';
	import Plus from '$lib/components/icons/Plus.svelte';
	import NotificationsEditor from './Interface/NotificationsEditor.svelte';
	import Events from './Events.svelte';
	import AdminSettingField from './AdminSettingField.svelte';
	import AdminSettingSection from './AdminSettingSection.svelte';
	import AdminSettingSaveButton from './AdminSettingSaveButton.svelte';

	const i18n: any = getContext('i18n');

	export let saveHandler: Function;

	let updateAvailable: boolean | null = null;
	let version = {
		current: WEBUI_VERSION,
		latest: ''
	};

	let adminConfig: any = null;
	let saving = false;

	let notifications: Notification[] = [];
	let deletedNotificationIds: string[] = [];

	let savedConfig: Record<string, any> | null = null;

	export let dirty = false;
	$: dirty = getChangedKeys(savedConfig, settings).length > 0;
	$: settings = {
		WEBUI_URL: adminConfig?.WEBUI_URL,
		SITE_NOTIFICATIONS: { notifications, deletedNotificationIds }
	};
	$: settingLabels = {
		WEBUI_URL: $i18n.t('settings.admin.general.webuiUrl.label'),
		SITE_NOTIFICATIONS: $i18n.t('Notifications')
	};
	const inputClass =
		'w-full h-7 rounded-lg border border-base-100/50 bg-base-50/40 px-2 text-xs text-base-700 outline-hidden transition-colors placeholder:text-base-300 focus:border-blue-400 dark:border-base-0/[0.04] dark:bg-base-0/[0.03] dark:text-base-300 dark:placeholder:text-base-700 dark:focus:border-blue-500';
	const checkForVersionUpdates = async () => {
		updateAvailable = null;
		version = await getVersionUpdates(localStorage.token).catch((error) => {
			return {
				current: WEBUI_VERSION,
				latest: null
			};
		});

		console.info(version);

		updateAvailable = compareVersion(version.latest, version.current);
		console.info(updateAvailable);
	};

	const updateNotifications = async () => {
		for (const id of [...deletedNotificationIds]) {
			await deleteNotification(localStorage.token, id);
			deletedNotificationIds = deletedNotificationIds.filter((deletedId) => deletedId !== id);
		}

		for (const notification of notifications) {
			if (
				notification.id.startsWith('local-') &&
				(notification.title ?? '').trim() === '' &&
				(notification.content ?? '').trim() === ''
			) {
				continue;
			}

			const payload = {
				type: notification.type || 'info',
				title: notification.title ?? '',
				content: notification.content ?? '',
				active: notification.active ?? true,
				dismissible: notification.dismissible ?? true,
				published_at: notification.published_at ?? null
			};

			if (notification.id.startsWith('local-')) {
				await createNotification(localStorage.token, payload);
			} else {
				await updateNotification(localStorage.token, notification.id, payload);
			}
		}

		const refreshed = await getNotifications(localStorage.token, 1, 100, true);
		notifications = refreshed.items;
		const activeNotifications = await getNotifications(localStorage.token, 1, 100, false);
		_notifications.set(activeNotifications.items);
	};

	const updateHandler = async () => {
		if (saving) return;
		saving = true;
		try {
			const res = await updateAdminConfig(localStorage.token, adminConfig);
			if (!res) throw new Error($i18n.t('Failed to update settings'));
			if (res.sessions_revoked) {
				localStorage.removeItem('token');
				window.location.href = '/auth?state=logout&form=signin';
				return;
			}
			await updateNotifications();
			savedConfig = structuredClone(settings);
			await config.set(await getBackendConfig());
			saveHandler();
		} catch (error) {
			toast.error(
				error instanceof Error
					? error.message
					: Array.isArray(error)
						? error.map((entry) => entry.msg).join('\n')
						: String(error)
			);
		} finally {
			saving = false;
		}
	};

	onMount(async () => {
		adminConfig = await getAdminConfig(localStorage.token);
		const notificationsRes = await getNotifications(localStorage.token, 1, 100, true).catch(() => ({
			items: []
		}));
		notifications = notificationsRes?.items ?? [];

		await tick();
		savedConfig = structuredClone(settings);

		if (WEBUI_BUILD_CHANNEL === 'main' && $config?.features?.enable_version_update_check) {
			checkForVersionUpdates();
		}
	});
</script>

<form
	class="flex h-full flex-col justify-between text-sm"
	on:submit|preventDefault={async () => {
		updateHandler();
	}}
>
	<div class="flex-1 min-h-0 overflow-y-auto scrollbar-hover pe-1.5">
		{#if adminConfig !== null}
			<AdminSettingSection title={$i18n.t('settings.admin.general.title')} first>
				<div class="flex items-start justify-between gap-4">
					<div class="min-w-0 text-xs">
						<div class="text-base-800 dark:text-base-200">
							{$i18n.t('settings.admin.general.version.label')}
						</div>
						<div class="mt-1 flex flex-wrap gap-x-1 text-base-700 dark:text-base-200">
							<BuildVersion />

							{#if WEBUI_BUILD_CHANNEL === 'main' && $config?.features?.enable_version_update_check}
								{#if version.latest === null}
									<span class="text-base-500 dark:text-base-400"
										>{$i18n.t('Could not check for updates')}</span
									>
								{:else}
									<a
										href="https://github.com/open-webui/open-webui/releases/tag/v{version.latest}"
										target="_blank"
										class="text-base-500 hover:text-base-700 dark:text-base-500 dark:hover:text-base-300"
									>
										{updateAvailable === null
											? $i18n.t('Checking for updates...')
											: updateAvailable
												? `(v${version.latest} ${$i18n.t('available!')})`
												: $i18n.t('(latest)')}
									</a>
								{/if}
							{/if}
						</div>

						<button
							class="mt-0.5 text-xs text-base-400 transition-colors hover:text-base-700 dark:text-base-600 dark:hover:text-base-300"
							type="button"
							on:click={() => {
								showChangelog.set(true);
							}}
						>
							{$i18n.t('settings.admin.general.seeWhatSNew.label')}
						</button>
					</div>

					{#if WEBUI_BUILD_CHANNEL === 'main' && $config?.features?.enable_version_update_check}
						<button
							class="shrink-0 text-xs text-base-500 transition-colors hover:text-base-900 dark:text-base-500 dark:hover:text-base-0"
							type="button"
							on:click={() => {
								checkForVersionUpdates();
							}}
						>
							{$i18n.t('settings.admin.general.checkForUpdates.label')}
						</button>
					{/if}
				</div>

				<div class="text-xs">
					<div class="flex items-start justify-between gap-4">
						<div class="min-w-0">
							<div class="text-base-800 dark:text-base-200">
								{$i18n.t('settings.admin.general.help.label')}
							</div>
							<div class="mt-0.5 text-base-500 dark:text-base-400">
								<!-- LICENSE covers this Open WebUI wordmark.
								Do not alter, remove, obscure, or replace it except as LICENSE permits:
								https://docs.openwebui.com/license. -->
								{$i18n.t('settings.admin.general.help.description')}
							</div>
						</div>

						<a
							class="shrink-0 text-base-500 transition-colors hover:text-base-900 dark:text-base-500 dark:hover:text-base-0"
							href="https://docs.openwebui.com/"
							target="_blank"
						>
							{$i18n.t('Documentation')}
						</a>
					</div>

					<div class="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-base-500 dark:text-base-400">
						<a
							class="hover:text-base-700 dark:hover:text-base-300"
							href="https://discord.gg/5rJgQTnV4s"
							target="_blank">Discord</a
						>
						<a
							class="hover:text-base-700 dark:hover:text-base-300"
							href="https://twitter.com/OpenWebUI"
							target="_blank">X</a
						>
						<a
							class="hover:text-base-700 dark:hover:text-base-300"
							href="https://github.com/open-webui/open-webui"
							target="_blank">GitHub</a
						>
					</div>
				</div>

				<div class="text-xs">
					<!-- LICENSE covers this Open WebUI license attribution.
					Do not alter, remove, obscure, or replace it except as LICENSE permits:
					https://docs.openwebui.com/license. -->
					<div class="text-base-800 dark:text-base-200">
						{$i18n.t('settings.admin.general.license.label')}
					</div>

					{#if $config?.license_metadata}
						<a
							href="https://docs.openwebui.com/enterprise"
							target="_blank"
							class="mt-0.5 block text-base-500"
						>
							<span class="capitalize text-base-1000 dark:text-base-0"
								>{$config?.license_metadata?.type} license</span
							>
							{$i18n.t('registered to')}
							<span class="capitalize text-base-1000 dark:text-base-0"
								>{$config?.license_metadata?.organization_name}</span
							>
							for
							<span class="text-base-1000 dark:text-base-0"
								>{$config?.license_metadata?.seats ?? 'Unlimited'} users.</span
							>
						</a>
						{#if $config?.license_metadata?.html}
							<div class="mt-0.5 text-base-500">
								{@html DOMPurify.sanitize($config?.license_metadata?.html)}
							</div>
						{/if}
					{:else}
						<a
							class="mt-0.5 block text-base-400 transition-colors hover:text-base-700 dark:text-base-600 dark:hover:text-base-300"
							href="https://docs.openwebui.com/enterprise"
							target="_blank"
						>
							{$i18n.t(
								'Upgrade to a licensed plan for enhanced capabilities, including custom theming and branding, and dedicated support.'
							)}
						</a>
					{/if}
				</div>
				<AdminSettingField
					label={$i18n.t('settings.admin.general.webuiUrl.label')}
					description={$i18n.t('settings.admin.general.webuiUrl.description')}
					forId="webui-url"
				>
					<input
						id="webui-url"
						class={inputClass}
						type="text"
						placeholder={`e.g.) "http://localhost:3000"`}
						bind:value={adminConfig.WEBUI_URL}
					/>
				</AdminSettingField>
			</AdminSettingSection>

			<AdminSettingSection title={$i18n.t('Notifications')}>
				<div>
					<div class="mb-1 flex min-h-7 w-full items-center justify-between gap-2">
						<div class="min-w-0 text-xs text-base-600 dark:text-base-400">
							{$i18n.t('Notifications')}
						</div>
						<button
							class="flex size-6 items-center justify-center text-base-400 dark:text-base-600"
							type="button"
							aria-label={$i18n.t('Add Notification')}
							on:click={() => {
								if (
									notifications.length === 0 ||
									(notifications[notifications.length - 1]?.title ?? '').trim() !== '' ||
									(notifications[notifications.length - 1]?.content ?? '').trim() !== ''
								) {
									notifications = [
										...notifications,
										{
											id: `local-${uuidv4()}`,
											type: 'info',
											title: '',
											content: '',
											active: true,
											dismissible: true,
											created_at: Math.floor(Date.now() / 1000),
											updated_at: Math.floor(Date.now() / 1000),
											published_at: Math.floor(Date.now() / 1000)
										}
									];
								}
							}}
						>
							<Plus />
						</button>
					</div>

					<NotificationsEditor bind:notifications bind:deletedNotificationIds />
				</div>
			</AdminSettingSection>

			<Events />
		{/if}
	</div>

	<div class="flex justify-end pt-3 text-sm font-normal">
		<AdminSettingSaveButton {settings} {savedConfig} labels={settingLabels} disabled={saving} />
	</div>
</form>
