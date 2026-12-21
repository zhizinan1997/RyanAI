<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { toast } from 'svelte-sonner';
	import { getContext, onMount, tick } from 'svelte';
	import { getBackendConfig } from '$lib/apis';
	import {
		deleteSplashNoticeMedia,
		getAdminConfig,
		updateAdminConfig,
		uploadSplashNoticeMedia
	} from '$lib/apis/auths';
	import { config as appConfig } from '$lib/stores';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import Switch from '$lib/components/common/Switch.svelte';
	import Textarea from '$lib/components/common/Textarea.svelte';
	import SplashNoticeOverlay from '$lib/components/layout/Overlay/SplashNotice.svelte';
	import AdminSettingField from './AdminSettingField.svelte';
	import AdminSettingRow from './AdminSettingRow.svelte';
	import AdminSettingSaveButton from './AdminSettingSaveButton.svelte';
	import AdminSettingSection from './AdminSettingSection.svelte';

	const i18n: any = getContext('i18n');
	const SPLASH_NOTICE_MEDIA_MAX_SIZE_MB = 15;
	const ALLOWED_MIME_TYPES = ['image/png', 'image/jpeg', 'image/gif', 'image/webp'];

	export let saveHandler: Function;

	const inputClass =
		'w-full h-7 rounded-lg border border-base-100/50 bg-base-50/40 px-2 text-xs text-base-700 outline-hidden transition-colors placeholder:text-base-300 focus:border-blue-400 dark:border-base-0/[0.04] dark:bg-base-0/[0.03] dark:text-base-300 dark:placeholder:text-base-700 dark:focus:border-blue-500';
	const textareaClass =
		'w-full rounded-lg border border-base-100/50 bg-base-50/40 px-2.5 py-2 text-xs leading-relaxed text-base-700 outline-hidden transition-colors placeholder:text-base-300 focus:border-blue-400 dark:border-base-0/[0.04] dark:bg-base-0/[0.03] dark:text-base-300 dark:placeholder:text-base-700 dark:focus:border-blue-500';

	let adminConfig: any = null;
	let savedConfig: Record<string, any> | null = null;
	let saving = false;
	let showPreview = false;
	let mediaInputElement: HTMLInputElement;
	let isUploadingMedia = false;
	let isRemovingMedia = false;
	let isDragging = false;

	$: settings = adminConfig
		? {
				ENABLE_SPLASH_NOTICE: Boolean(adminConfig.ENABLE_SPLASH_NOTICE),
				SPLASH_NOTICE_TITLE: adminConfig.SPLASH_NOTICE_TITLE ?? '',
				SPLASH_NOTICE_CONTENT: adminConfig.SPLASH_NOTICE_CONTENT ?? ''
			}
		: null;

	$: settingLabels = {
		ENABLE_SPLASH_NOTICE: $i18n.t('Enable Splash Notice'),
		SPLASH_NOTICE_TITLE: $i18n.t('Splash Notice Title'),
		SPLASH_NOTICE_CONTENT: $i18n.t('Splash Notice Content')
	};

	const submitHandler = async () => {
		if (!adminConfig) return;
		saving = true;
		try {
			await updateAdminConfig(getAccessToken(), adminConfig);
			savedConfig = structuredClone(settings);
			saveHandler();
		} catch (error) {
			console.error(error);
			toast.error(`${error}`);
		} finally {
			saving = false;
		}
	};

	const getLocalizedUploadError = (error: unknown) => {
		if (typeof error !== 'string') {
			return $i18n.t('Failed to upload file.');
		}

		switch (error) {
			case 'No file selected':
				return $i18n.t('No file selected');
			case 'Unsupported image format. Please upload a PNG, JPG, GIF, or WebP file.':
				return $i18n.t('Please upload a PNG, JPG, GIF, or WebP image.');
			case 'Uploaded file is empty':
				return $i18n.t('Uploaded file is empty');
			case 'Image is too large. Please keep it under 15 MB.':
				return $i18n.t('Image is too large. Please keep it under {{SIZE}} MB.', {
					SIZE: SPLASH_NOTICE_MEDIA_MAX_SIZE_MB
				});
			default:
				return error;
		}
	};

	const uploadFile = async (file: File) => {
		if (!ALLOWED_MIME_TYPES.includes(file.type)) {
			toast.error($i18n.t('Please upload a PNG, JPG, GIF, or WebP image.'));
			return;
		}

		if (file.size > SPLASH_NOTICE_MEDIA_MAX_SIZE_MB * 1024 * 1024) {
			toast.error(
				$i18n.t('Image is too large. Please keep it under {{SIZE}} MB.', {
					SIZE: SPLASH_NOTICE_MEDIA_MAX_SIZE_MB
				})
			);
			return;
		}

		isUploadingMedia = true;

		try {
			const res = await uploadSplashNoticeMedia(getAccessToken(), file);
			adminConfig = {
				...adminConfig,
				SPLASH_NOTICE_MEDIA_URL: res.url
			};
			await appConfig.set(await getBackendConfig());
			toast.success($i18n.t('File uploaded successfully'));
		} catch (error) {
			console.error(error);
			toast.error(getLocalizedUploadError(error));
		} finally {
			isUploadingMedia = false;
			if (mediaInputElement) mediaInputElement.value = '';
		}
	};

	const uploadMedia = async () => {
		const files = mediaInputElement?.files ?? [];
		if (!files.length) return;
		await uploadFile(files[0]);
	};

	const handleDrop = async (event: DragEvent) => {
		event.preventDefault();
		isDragging = false;
		if (isUploadingMedia) return;
		const file = event.dataTransfer?.files?.[0];
		if (file) {
			await uploadFile(file);
		}
	};

	const removeMedia = async () => {
		if (isRemovingMedia) return;
		isRemovingMedia = true;
		try {
			await deleteSplashNoticeMedia(getAccessToken());
			adminConfig = {
				...adminConfig,
				SPLASH_NOTICE_MEDIA_URL: ''
			};
			await appConfig.set(await getBackendConfig());
			toast.success($i18n.t('File removed successfully.'));
		} catch (error) {
			console.error(error);
			toast.error($i18n.t('Failed to remove file.'));
		} finally {
			isRemovingMedia = false;
		}
	};

	onMount(async () => {
		try {
			adminConfig = await getAdminConfig(getAccessToken());
			await tick();
			savedConfig = structuredClone(settings);
		} catch (error) {
			console.error(error);
			toast.error(`${error}`);
		}
	});
</script>

<input
	bind:this={mediaInputElement}
	type="file"
	hidden
	accept="image/png,image/jpeg,image/gif,image/webp"
	on:change={uploadMedia}
/>

<form class="flex h-full flex-col justify-between text-sm" on:submit|preventDefault={submitHandler}>
	<h2 class="mb-4 text-sm font-medium text-base-900 dark:text-base-0">
		{$i18n.t('Splash Notice')}
	</h2>

	<div class="flex-1 min-h-0 overflow-y-auto scrollbar-hover pr-1.5">
		{#if adminConfig === null}
			<div class="flex justify-center py-8">
				<Spinner className="size-6" />
			</div>
		{:else}
			<AdminSettingSection title={$i18n.t('Display')} first>
				<AdminSettingRow
					let:labelId
					label={$i18n.t('Enable Splash Notice')}
					description={$i18n.t(
						'After enabling, a splash notice appears in the center every time a user opens or refreshes the page.'
					)}
				>
					<Switch
						id={`${labelId}-control`}
						ariaLabelledbyId={labelId}
						bind:state={adminConfig.ENABLE_SPLASH_NOTICE}
					/>
				</AdminSettingRow>
			</AdminSettingSection>

			<AdminSettingSection title={$i18n.t('Content')}>
				<AdminSettingField label={$i18n.t('Splash Notice Title')} forId="splash-notice-title-input">
					<input
						id="splash-notice-title-input"
						class={inputClass}
						type="text"
						placeholder={$i18n.t('Enter splash notice title')}
						bind:value={adminConfig.SPLASH_NOTICE_TITLE}
					/>
				</AdminSettingField>

				<AdminSettingField
					label={$i18n.t('Splash Notice Content')}
					forId="splash-notice-content-input"
					description={$i18n.t(
						'Markdown is supported, making it suitable for announcements, update notes, and event notifications.'
					)}
				>
					<Textarea
						id="splash-notice-content-input"
						className={textareaClass}
						minSize={110}
						maxSize={280}
						placeholder={$i18n.t('Enter splash notice content in Markdown')}
						bind:value={adminConfig.SPLASH_NOTICE_CONTENT}
					/>
				</AdminSettingField>
			</AdminSettingSection>

			<AdminSettingSection title={$i18n.t('Splash Notice Visual')}>
				<AdminSettingField
					description={$i18n.t(
						'Recommended: Use a wide image or GIF for the right-side visual area.'
					)}
				>
					<!-- svelte-ignore a11y-no-static-element-interactions -->
					<div
						class="group/media relative overflow-hidden rounded-xl border transition-colors {isDragging
							? 'border-blue-400 bg-blue-50/40 dark:border-blue-500 dark:bg-blue-500/10'
							: 'border-base-100/60 bg-base-50/40 dark:border-base-0/[0.06] dark:bg-base-0/[0.02]'}"
						on:dragover|preventDefault={() => {
							isDragging = true;
						}}
						on:dragleave={() => {
							isDragging = false;
						}}
						on:drop={handleDrop}
					>
						{#if adminConfig.SPLASH_NOTICE_MEDIA_URL}
							<div
								class="relative aspect-[16/9] max-h-56 w-full overflow-hidden bg-base-100/60 dark:bg-base-950/60"
							>
								<img
									src={adminConfig.SPLASH_NOTICE_MEDIA_URL}
									alt={$i18n.t('Splash Notice Visual')}
									class="h-full w-full object-cover transition-transform duration-300 group-hover/media:scale-[1.015]"
								/>
								{#if isUploadingMedia || isRemovingMedia}
									<div
										class="absolute inset-0 flex items-center justify-center bg-black/35 backdrop-blur-xs"
									>
										<Spinner className="size-5 text-white" />
									</div>
								{/if}
							</div>

							<div
								class="flex items-center justify-between gap-2 border-t border-base-100/50 px-3 py-2 dark:border-base-0/[0.05]"
							>
								<span class="truncate text-[0.6875rem] text-base-400 dark:text-base-500">
									{$i18n.t('PNG, JPG, GIF, or WebP up to {{SIZE}} MB', {
										SIZE: SPLASH_NOTICE_MEDIA_MAX_SIZE_MB
									})}
								</span>
								<div class="flex shrink-0 items-center gap-1.5">
									<button
										type="button"
										disabled={isUploadingMedia || isRemovingMedia}
										on:click={() => mediaInputElement.click()}
										class="inline-flex h-6 items-center gap-1 rounded-md border border-base-200/80 bg-base-0 px-2.5 text-[0.6875rem] font-normal text-base-700 transition hover:bg-base-50 disabled:cursor-not-allowed disabled:opacity-50 dark:border-base-0/[0.08] dark:bg-base-0/[0.04] dark:text-base-300 dark:hover:bg-base-0/[0.08]"
									>
										{#if isUploadingMedia}
											{$i18n.t('Uploading...')}
										{:else}
											{$i18n.t('Replace')}
										{/if}
									</button>
									<button
										type="button"
										disabled={isUploadingMedia || isRemovingMedia}
										on:click={removeMedia}
										class="inline-flex h-6 items-center rounded-md px-2 text-[0.6875rem] font-normal text-base-500 transition hover:bg-red-50 hover:text-red-600 disabled:cursor-not-allowed disabled:opacity-50 dark:text-base-400 dark:hover:bg-red-500/10 dark:hover:text-red-400"
									>
										{$i18n.t('Remove')}
									</button>
								</div>
							</div>
						{:else}
							<button
								type="button"
								disabled={isUploadingMedia}
								on:click={() => mediaInputElement.click()}
								class="flex w-full flex-col items-center justify-center gap-2 px-4 py-8 text-center transition hover:bg-base-100/40 disabled:cursor-not-allowed disabled:opacity-60 dark:hover:bg-base-0/[0.03]"
							>
								<div
									class="flex size-9 items-center justify-center rounded-xl border border-base-200/70 bg-base-0 text-base-500 shadow-xs dark:border-base-0/[0.08] dark:bg-base-0/[0.04] dark:text-base-400"
								>
									{#if isUploadingMedia}
										<Spinner className="size-4" />
									{:else}
										<svg
											xmlns="http://www.w3.org/2000/svg"
											viewBox="0 0 20 20"
											fill="currentColor"
											class="size-4"
										>
											<path
												fill-rule="evenodd"
												d="M1 5.25A2.25 2.25 0 0 1 3.25 3h13.5A2.25 2.25 0 0 1 19 5.25v9.5A2.25 2.25 0 0 1 16.75 17H3.25A2.25 2.25 0 0 1 1 14.75v-9.5Zm1.5 5.81v3.69c0 .414.336.75.75.75h13.5a.75.75 0 0 0 .75-.75v-2.69l-2.22-2.219a.75.75 0 0 0-1.06 0l-1.91 1.909.47.47a.75.75 0 1 1-1.06 1.06L6.53 8.091a.75.75 0 0 0-1.06 0l-2.97 2.97ZM12 7a1 1 0 1 1-2 0 1 1 0 0 1 2 0Z"
												clip-rule="evenodd"
											/>
										</svg>
									{/if}
								</div>
								<div class="space-y-0.5">
									<div class="text-xs font-medium text-base-700 dark:text-base-200">
										{#if isUploadingMedia}
											{$i18n.t('Uploading...')}
										{:else}
											{$i18n.t('Drag and drop an image here, or click to upload')}
										{/if}
									</div>
									<div class="text-[0.6875rem] text-base-400 dark:text-base-500">
										{$i18n.t('PNG, JPG, GIF, or WebP up to {{SIZE}} MB', {
											SIZE: SPLASH_NOTICE_MEDIA_MAX_SIZE_MB
										})}
									</div>
								</div>
							</button>
						{/if}
					</div>
				</AdminSettingField>
			</AdminSettingSection>
		{/if}
	</div>

	<div class="flex items-center justify-end gap-2 pt-3">
		<button
			type="button"
			disabled={adminConfig === null}
			on:click={() => {
				showPreview = true;
			}}
			class="inline-flex h-7 shrink-0 items-center justify-center gap-1.5 rounded-lg border border-base-200/80 bg-base-0 px-2.5 text-xs font-normal text-base-700 transition hover:bg-base-50 disabled:cursor-not-allowed disabled:opacity-50 dark:border-base-0/[0.08] dark:bg-base-0/[0.03] dark:text-base-300 dark:hover:bg-base-0/[0.07]"
		>
			<svg
				xmlns="http://www.w3.org/2000/svg"
				viewBox="0 0 16 16"
				fill="currentColor"
				class="size-3.5 text-base-400 dark:text-base-500"
			>
				<path d="M8 9.5a1.5 1.5 0 1 0 0-3 1.5 1.5 0 0 0 0 3Z" />
				<path
					fill-rule="evenodd"
					d="M1.38 8.28a.87.87 0 0 1 0-.566 7.003 7.003 0 0 1 13.238.006.87.87 0 0 1 0 .566A7.003 7.003 0 0 1 1.379 8.28ZM11 8a3 3 0 1 1-6 0 3 3 0 0 1 6 0Z"
					clip-rule="evenodd"
				/>
			</svg>
			{$i18n.t('Preview')}
		</button>

		<AdminSettingSaveButton
			{settings}
			{savedConfig}
			labels={settingLabels}
			disabled={adminConfig === null || saving}
			loading={saving}
		/>
	</div>
</form>

{#if adminConfig !== null}
	<SplashNoticeOverlay
		bind:show={showPreview}
		title={adminConfig.SPLASH_NOTICE_TITLE ?? ''}
		content={adminConfig.SPLASH_NOTICE_CONTENT ?? ''}
		mediaUrl={adminConfig.SPLASH_NOTICE_MEDIA_URL ?? ''}
	/>
{/if}
