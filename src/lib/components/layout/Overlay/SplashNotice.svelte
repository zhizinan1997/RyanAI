<script lang="ts">
	import DOMPurify from 'dompurify';
	import { marked } from 'marked';
	import * as FocusTrap from 'focus-trap';
	import { getContext } from 'svelte';
	import { cubicIn, cubicOut, quintOut } from 'svelte/easing';
	import type { TransitionConfig } from 'svelte/transition';

	export let show = false;
	export let title = '';
	export let content = '';
	export let mediaUrl = '';

	const i18n: any = getContext('i18n');

	let mediaLoaded = false;
	let mediaFailed = false;
	let lastMediaUrl = '';

	let cardElement: HTMLDivElement | null = null;
	let scrollElement: HTMLDivElement | null = null;
	let canScrollUp = false;
	let canScrollDown = false;
	let pointerInside = false;
	let spotX = 50;
	let spotY = 0;
	let parallaxX = 0;
	let parallaxY = 0;

	$: sanitizedTitle = (title ?? '').trim();
	$: sanitizedMediaUrl =
		(mediaUrl ?? '').startsWith('/') ||
		(mediaUrl ?? '').startsWith('data:image/') ||
		(mediaUrl ?? '').startsWith('http://') ||
		(mediaUrl ?? '').startsWith('https://')
			? (mediaUrl ?? '').trim()
			: '';

	$: if (sanitizedMediaUrl !== lastMediaUrl) {
		lastMediaUrl = sanitizedMediaUrl;
		mediaLoaded = false;
		mediaFailed = false;
	}

	$: hasVisual = sanitizedMediaUrl !== '' && !mediaFailed;

	$: rawContent = (content ?? '').trim();
	$: plainTextLength = rawContent
		.replace(/!\[([^\]]*)\]\([^)]*\)/g, '$1')
		.replace(/\[([^\]]+)\]\([^)]*\)/g, '$1')
		.replace(/https?:\/\/\S+/g, 'link')
		.replace(/[`*_~>#-]/g, '')
		.replace(/\s+/g, ' ')
		.trim().length;
	$: hasStructuredMarkdown = /^#{1,3}\s|^[-*+]\s|^\d+\.\s|^>\s|^```/m.test(rawContent);
	$: isShortCopy = plainTextLength > 0 && plainTextLength <= 150 && !hasStructuredMarkdown;

	const renderNoticeMarkdown = (source: string) => {
		if (!source) return '';
		const rendered = marked.parse(source, {
			async: false,
			breaks: true,
			gfm: true
		}) as string;
		const clean = DOMPurify.sanitize(rendered, {
			ADD_ATTR: ['target', 'rel']
		});
		return clean.replace(/<a\s+([^>]*href="https?:\/\/[^"]*"[^>]*)>/gi, (match, attrs) => {
			if (/target=/i.test(attrs)) return match;
			return `<a ${attrs} target="_blank" rel="noopener noreferrer">`;
		});
	};

	$: parsedContent = renderNoticeMarkdown(rawContent);

	const prefersReducedMotion = () =>
		typeof window !== 'undefined' &&
		window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;

	const close = () => {
		show = false;
	};

	const splashBackdrop = (_node: Element, { isOut = false } = {}): TransitionConfig => {
		const reduced = prefersReducedMotion();
		return {
			duration: reduced ? 140 : isOut ? 220 : 340,
			easing: isOut ? cubicIn : cubicOut,
			css: (t) =>
				reduced
					? `opacity: ${t};`
					: `opacity: ${t}; backdrop-filter: blur(${(t * 20).toFixed(2)}px) saturate(${(1 + t * 0.12).toFixed(3)}); -webkit-backdrop-filter: blur(${(t * 20).toFixed(2)}px) saturate(${(1 + t * 0.12).toFixed(3)});`
		};
	};

	const splashCard = (_node: Element, { isOut = false } = {}): TransitionConfig => {
		const reduced = prefersReducedMotion();
		return {
			duration: reduced ? 140 : isOut ? 210 : 440,
			delay: reduced || isOut ? 0 : 20,
			easing: isOut ? cubicIn : quintOut,
			css: (t, u) => {
				if (reduced) {
					return `opacity: ${t};`;
				}
				const y = isOut ? u * 10 : u * 22;
				const scale = isOut ? 0.97 + t * 0.03 : 0.955 + t * 0.045;
				const blur = isOut ? 0 : u * 3.5;
				return `opacity: ${Math.min(1, t * 1.15)}; transform: translate3d(0, ${y.toFixed(2)}px, 0) scale(${scale.toFixed(4)});${blur > 0.05 ? ` filter: blur(${blur.toFixed(2)}px);` : ''}`;
			}
		};
	};

	const portalOverlay = (node: HTMLDivElement) => {
		if (typeof document === 'undefined') return {};

		document.body.appendChild(node);

		const previousOverflow = document.body.style.overflow;
		document.body.style.overflow = 'hidden';

		const focusTrap = FocusTrap.createFocusTrap(node, {
			escapeDeactivates: false,
			fallbackFocus: node,
			allowOutsideClick: true
		});

		try {
			focusTrap.activate();
		} catch {
			// Ignore if focus cannot be trapped immediately
		}

		const handleKeyDown = (event: KeyboardEvent) => {
			if (event.key === 'Escape') {
				event.preventDefault();
				event.stopPropagation();
				close();
			}
		};

		window.addEventListener('keydown', handleKeyDown, true);

		return {
			destroy() {
				window.removeEventListener('keydown', handleKeyDown, true);
				try {
					focusTrap.deactivate();
				} catch {
					// Ignore if already deactivated
				}
				document.body.style.overflow = previousOverflow;
				if (node.parentNode === document.body) {
					document.body.removeChild(node);
				}
			}
		};
	};

	const trackImageLoad = (img: HTMLImageElement) => {
		if (img.complete && img.naturalWidth > 0) {
			mediaLoaded = true;
		}
		return {};
	};

	const updateScrollMask = () => {
		if (!scrollElement) return;
		const { scrollTop, scrollHeight, clientHeight } = scrollElement;
		canScrollUp = scrollTop > 4;
		canScrollDown = scrollHeight - scrollTop - clientHeight > 4;
	};

	const observeScroll = (node: HTMLDivElement) => {
		scrollElement = node;
		updateScrollMask();

		const resizeObserver =
			typeof ResizeObserver !== 'undefined' ? new ResizeObserver(updateScrollMask) : null;
		resizeObserver?.observe(node);

		return {
			destroy() {
				resizeObserver?.disconnect();
				if (scrollElement === node) scrollElement = null;
			}
		};
	};

	$: if (scrollElement && parsedContent !== undefined) {
		queueMicrotask(updateScrollMask);
	}

	const handlePointerMove = (event: PointerEvent) => {
		if (event.pointerType !== 'mouse' || !cardElement || prefersReducedMotion()) return;
		const rect = cardElement.getBoundingClientRect();
		if (!rect.width || !rect.height) return;
		const rx = (event.clientX - rect.left) / rect.width;
		const ry = (event.clientY - rect.top) / rect.height;
		pointerInside = true;
		spotX = Math.max(0, Math.min(100, rx * 100));
		spotY = Math.max(0, Math.min(100, ry * 100));
		parallaxX = (rx - 0.5) * -10;
		parallaxY = (ry - 0.5) * -10;
	};

	const handlePointerLeave = () => {
		pointerInside = false;
		parallaxX = 0;
		parallaxY = 0;
	};
</script>

{#if show}
	<!-- svelte-ignore a11y-click-events-have-key-events -->
	<!-- svelte-ignore a11y-no-static-element-interactions -->
	<!-- svelte-ignore a11y-no-noninteractive-element-interactions -->
	<div
		use:portalOverlay
		role="dialog"
		aria-modal="true"
		aria-labelledby="splash-notice-title"
		tabindex="-1"
		in:splashBackdrop={{ isOut: false }}
		out:splashBackdrop={{ isOut: true }}
		class="splash-backdrop fixed inset-0 z-[10000] flex items-center justify-center overflow-y-auto overscroll-contain bg-black/[0.28] p-4 sm:p-6 md:p-8 dark:bg-black/[0.62]"
		on:mousedown|stopPropagation={close}
		on:pointerdown|stopPropagation
	>
		<div
			bind:this={cardElement}
			in:splashCard={{ isOut: false }}
			out:splashCard={{ isOut: true }}
			style="--spot-x: {spotX}%; --spot-y: {spotY}%; --px: {parallaxX.toFixed(
				2
			)}px; --py: {parallaxY.toFixed(2)}px;"
			class="splash-card relative my-auto w-full overflow-hidden rounded-[1.75rem] border border-black/[0.08] bg-white/[0.94] text-base-900 backdrop-blur-2xl shadow-[inset_0_1px_0_rgba(255,255,255,0.92),0_32px_90px_-24px_rgba(15,23,42,0.24),0_8px_24px_-12px_rgba(15,23,42,0.1)] dark:border-white/[0.11] dark:bg-[#111214]/[0.94] dark:text-base-50 dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.09),0_40px_110px_-22px_rgba(0,0,0,0.78),0_12px_32px_-12px_rgba(0,0,0,0.5)] {hasVisual
				? 'max-w-[54rem]'
				: 'max-w-[31rem]'}"
			on:mousedown|stopPropagation
			on:pointermove={handlePointerMove}
			on:pointerleave={handlePointerLeave}
		>
			<!-- Top hairline specular highlight -->
			<div
				class="pointer-events-none absolute inset-x-0 top-0 z-20 h-px bg-linear-to-r from-transparent via-black/15 to-transparent dark:via-white/25"
			></div>

			<!-- Ultra-subtle ambient specular spotlight following mouse -->
			<div
				class="splash-spotlight pointer-events-none absolute inset-0 z-10 transition-opacity duration-500 {pointerInside
					? 'opacity-100'
					: 'opacity-0'}"
			></div>

			{#if !hasVisual}
				<!-- Whisper-soft monochrome top glow for text-only announcements -->
				<div
					class="pointer-events-none absolute inset-x-0 -top-24 h-48 bg-[radial-gradient(ellipse_70%_60%_at_50%_0%,rgba(15,23,42,0.06),transparent_72%)] dark:bg-[radial-gradient(ellipse_70%_60%_at_50%_0%,rgba(255,255,255,0.07),transparent_72%)]"
				></div>
			{/if}

			<!-- High-contrast frosted close button -->
			<button
				type="button"
				aria-label={$i18n.t('Close')}
				on:click={close}
				class="group/close absolute right-3.5 top-3.5 z-30 inline-flex size-8 items-center justify-center rounded-full border transition-all duration-200 active:scale-95 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-base-900 dark:focus-visible:outline-white {hasVisual
					? 'border-white/20 bg-black/42 text-white/90 backdrop-blur-xl shadow-[0_4px_16px_rgba(0,0,0,0.26)] hover:bg-black/62 hover:text-white'
					: 'border-black/[0.06] bg-black/[0.03] text-base-500 backdrop-blur-md hover:bg-black/[0.07] hover:text-base-900 dark:border-white/[0.08] dark:bg-white/[0.05] dark:text-base-400 dark:hover:bg-white/[0.11] dark:hover:text-white'}"
			>
				<svg
					xmlns="http://www.w3.org/2000/svg"
					viewBox="0 0 20 20"
					fill="currentColor"
					class="size-4 transition-transform duration-200 group-hover/close:rotate-90"
				>
					<path
						d="M6.28 5.22a.75.75 0 0 0-1.06 1.06L8.94 10l-3.72 3.72a.75.75 0 1 0 1.06 1.06L10 11.06l3.72 3.72a.75.75 0 1 0 1.06-1.06L11.06 10l3.72-3.72a.75.75 0 1 0-1.06-1.06L10 8.94 6.28 5.22Z"
					/>
				</svg>
			</button>

			<div
				class={hasVisual
					? 'flex max-h-[86dvh] flex-col lg:grid lg:min-h-[25rem] lg:max-h-[min(80dvh,33rem)] lg:grid-cols-12'
					: 'flex max-h-[82dvh] flex-col'}
			>
				<!-- Copy pane: flex-col justify-center + flex-initial scroll area eliminates dead whitespace for short notices while keeping smooth scrolling for long notices -->
				<div
					class="relative z-10 flex min-h-0 flex-col justify-center bg-linear-to-b from-white/95 via-white/90 to-base-50/85 dark:from-[#151619]/96 dark:via-[#121316]/94 dark:to-[#0f1013]/96 {hasVisual
						? 'order-2 px-6 py-6 sm:px-8 sm:py-7 lg:order-1 lg:col-span-5 lg:max-h-[min(80dvh,33rem)] lg:px-8 lg:py-8'
						: 'max-h-[82dvh] px-6 py-7 sm:px-8 sm:py-8'}"
				>
					<!-- Main Title -->
					<h2
						id="splash-notice-title"
						class="splash-stagger splash-stagger-1 shrink-0 pr-8 text-[1.5rem] font-semibold leading-[1.2] tracking-[-0.03em] text-base-950 sm:text-[1.72rem] dark:text-white {hasVisual
							? 'lg:pr-0'
							: ''}"
					>
						{sanitizedTitle !== '' ? sanitizedTitle : $i18n.t('Splash Notice')}
					</h2>

					{#if parsedContent}
						<!-- Subtle editorial anchor rule -->
						<div
							class="splash-stagger splash-stagger-1 mt-3.5 h-[2px] w-8 shrink-0 rounded-full bg-base-950/15 dark:bg-white/20"
						></div>

						<!-- Adaptive Scrollable Markdown Content -->
						<div
							use:observeScroll
							on:scroll={updateScrollMask}
							class="splash-stagger splash-stagger-2 splash-scroll mt-4 flex-initial min-h-0 overflow-y-auto pr-1 tracking-[-0.005em] text-base-700 dark:text-base-200 {isShortCopy
								? 'text-[0.95rem] leading-[1.78]'
								: 'text-[0.875rem] leading-[1.72]'}"
							class:mask-top={canScrollUp && !canScrollDown}
							class:mask-bottom={!canScrollUp && canScrollDown}
							class:mask-both={canScrollUp && canScrollDown}
						>
							<div class="splash-markdown pb-1">
								{@html parsedContent}
							</div>
						</div>
					{/if}

					<!-- Footer CTA -->
					<div class="splash-stagger splash-stagger-3 mt-6 shrink-0 pt-1">
						<button
							type="button"
							on:click={close}
							class="splash-cta group/cta relative inline-flex w-full items-center justify-center gap-2 overflow-hidden rounded-full bg-base-950 px-5 py-2.5 text-[0.84rem] font-medium text-white shadow-[inset_0_1px_0_rgba(255,255,255,0.14),0_10px_26px_-10px_rgba(0,0,0,0.45)] transition-all duration-200 hover:-translate-y-px hover:bg-base-800 active:translate-y-0 active:scale-[0.985] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-base-900 dark:bg-white dark:text-base-950 dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.8),0_10px_26px_-10px_rgba(255,255,255,0.28)] dark:hover:bg-base-100 dark:focus-visible:outline-white"
						>
							<span class="splash-cta-sheen pointer-events-none absolute inset-0"></span>
							<span class="relative">{$i18n.t('Experience Now')}</span>
							<svg
								xmlns="http://www.w3.org/2000/svg"
								viewBox="0 0 16 16"
								fill="currentColor"
								class="relative size-3.5 transition-transform duration-200 group-hover/cta:translate-x-0.5"
							>
								<path
									fill-rule="evenodd"
									d="M2 8a.75.75 0 0 1 .75-.75h8.69L8.22 4.03a.75.75 0 0 1 1.06-1.06l4.5 4.5a.75.75 0 0 1 0 1.06l-4.5 4.5a.75.75 0 0 1-1.06-1.06l3.22-3.22H2.75A.75.75 0 0 1 2 8Z"
									clip-rule="evenodd"
								/>
							</svg>
						</button>
					</div>
				</div>

				<!-- Visual Media Stage (shown only when mediaUrl is valid) -->
				{#if hasVisual}
					<div
						class="splash-visual relative order-1 aspect-[16/10] max-h-[38dvh] w-full shrink-0 overflow-hidden bg-base-100 lg:order-2 lg:col-span-7 lg:aspect-auto lg:h-full lg:min-h-[25rem] lg:max-h-none dark:bg-base-900"
					>
						<!-- Loading shimmer skeleton -->
						{#if !mediaLoaded}
							<div class="splash-skeleton absolute inset-0 bg-base-100 dark:bg-base-900"></div>
						{/if}

						<!-- Parallax image wrapper -->
						<div class="splash-parallax absolute -inset-2">
							<img
								use:trackImageLoad
								src={sanitizedMediaUrl}
								alt={$i18n.t('Splash Notice Visual')}
								class="splash-image h-full w-full object-cover"
								class:is-loaded={mediaLoaded}
								on:load={() => {
									mediaLoaded = true;
								}}
								on:error={() => {
									mediaFailed = true;
								}}
							/>
						</div>

						<!-- Subtle edge integration & specular inner frame -->
						<div
							class="pointer-events-none absolute inset-0 ring-1 ring-inset ring-black/[0.05] dark:ring-white/[0.07]"
						></div>
						<div
							class="pointer-events-none absolute inset-y-0 left-0 hidden w-px bg-black/[0.06] lg:block dark:bg-white/[0.08]"
						></div>
						<div
							class="pointer-events-none absolute inset-x-0 bottom-0 h-px bg-black/[0.06] lg:hidden dark:bg-white/[0.08]"
						></div>
						<!-- Subtle corner vignette to guarantee close button legibility -->
						<div
							class="pointer-events-none absolute right-0 top-0 h-20 w-24 bg-[radial-gradient(circle_at_top_right,rgba(0,0,0,0.28),transparent_72%)]"
						></div>
					</div>
				{/if}
			</div>
		</div>
	</div>
{/if}

<style>
	.splash-spotlight {
		background: radial-gradient(
			420px circle at var(--spot-x) var(--spot-y),
			rgba(15, 23, 42, 0.035),
			transparent 65%
		);
	}

	:global(.dark) .splash-spotlight {
		background: radial-gradient(
			460px circle at var(--spot-x) var(--spot-y),
			rgba(255, 255, 255, 0.045),
			transparent 65%
		);
	}

	/* Staggered choreographed reveal */
	.splash-stagger {
		opacity: 0;
		transform: translate3d(0, 12px, 0);
		animation: splash-reveal 460ms cubic-bezier(0.16, 1, 0.3, 1) forwards;
	}

	.splash-stagger-1 {
		animation-delay: 90ms;
	}

	.splash-stagger-2 {
		animation-delay: 155ms;
	}

	.splash-stagger-3 {
		animation-delay: 220ms;
	}

	/* Parallax wrapper */
	.splash-parallax {
		transform: translate3d(var(--px, 0px), var(--py, 0px), 0);
		transition: transform 320ms cubic-bezier(0.22, 1, 0.36, 1);
		will-change: transform;
	}

	/* Cinematic image settle */
	.splash-image {
		opacity: 0;
		transform: scale(1.065);
		transition:
			opacity 520ms cubic-bezier(0.16, 1, 0.3, 1),
			transform 780ms cubic-bezier(0.16, 1, 0.3, 1);
	}

	.splash-image.is-loaded {
		opacity: 1;
		transform: scale(1);
	}

	/* Skeleton shimmer while image loads */
	.splash-skeleton::after {
		content: '';
		position: absolute;
		inset: 0;
		background: linear-gradient(
			105deg,
			transparent 30%,
			rgba(255, 255, 255, 0.4) 50%,
			transparent 70%
		);
		animation: splash-shimmer 1.6s ease-in-out infinite;
	}

	:global(.dark) .splash-skeleton::after {
		background: linear-gradient(
			105deg,
			transparent 30%,
			rgba(255, 255, 255, 0.06) 50%,
			transparent 70%
		);
	}

	/* Single delicate sheen pass on CTA button after entrance */
	.splash-cta-sheen::after {
		content: '';
		position: absolute;
		inset: 0;
		transform: translateX(-120%) skewX(-20deg);
		background: linear-gradient(90deg, transparent, rgba(255, 255, 255, 0.22), transparent);
		animation: splash-sheen 900ms cubic-bezier(0.22, 1, 0.36, 1) 620ms 1 forwards;
	}

	:global(.dark) .splash-cta-sheen::after {
		background: linear-gradient(90deg, transparent, rgba(0, 0, 0, 0.14), transparent);
	}

	/* Dynamic scroll fade masks */
	.splash-scroll {
		scrollbar-width: thin;
		scrollbar-color: rgba(148, 163, 184, 0.28) transparent;
	}

	.splash-scroll.mask-bottom {
		mask-image: linear-gradient(to bottom, #000 0%, #000 calc(100% - 28px), transparent 100%);
		-webkit-mask-image: linear-gradient(
			to bottom,
			#000 0%,
			#000 calc(100% - 28px),
			transparent 100%
		);
	}

	.splash-scroll.mask-top {
		mask-image: linear-gradient(to bottom, transparent 0%, #000 24px, #000 100%);
		-webkit-mask-image: linear-gradient(to bottom, transparent 0%, #000 24px, #000 100%);
	}

	.splash-scroll.mask-both {
		mask-image: linear-gradient(
			to bottom,
			transparent 0%,
			#000 24px,
			#000 calc(100% - 28px),
			transparent 100%
		);
		-webkit-mask-image: linear-gradient(
			to bottom,
			transparent 0%,
			#000 24px,
			#000 calc(100% - 28px),
			transparent 100%
		);
	}

	/* Editorial Markdown typography */
	.splash-markdown :global(h1),
	.splash-markdown :global(h2),
	.splash-markdown :global(h3) {
		color: rgba(10, 10, 12, 0.94);
		font-weight: 600;
		letter-spacing: -0.02em;
		line-height: 1.32;
		margin: 1.1rem 0 0.45rem 0;
	}

	.splash-markdown :global(h1:first-child),
	.splash-markdown :global(h2:first-child),
	.splash-markdown :global(h3:first-child) {
		margin-top: 0;
	}

	.splash-markdown :global(h1) {
		font-size: 1.06rem;
	}

	.splash-markdown :global(h2) {
		font-size: 0.96rem;
	}

	.splash-markdown :global(h3) {
		font-size: 0.875rem;
	}

	.splash-markdown :global(p) {
		margin: 0.65rem 0;
		color: inherit;
	}

	.splash-markdown :global(p:first-child) {
		margin-top: 0;
	}

	.splash-markdown :global(p:last-child) {
		margin-bottom: 0;
	}

	.splash-markdown :global(ul),
	.splash-markdown :global(ol) {
		margin: 0.85rem 0;
		padding-left: 0;
		list-style: none;
	}

	.splash-markdown :global(ul > li) {
		position: relative;
		padding-left: 1.15rem;
		margin: 0.55rem 0;
	}

	.splash-markdown :global(ul > li::before) {
		content: '';
		position: absolute;
		left: 0.1rem;
		top: 0.65em;
		width: 0.3125rem;
		height: 0.3125rem;
		border-radius: 999px;
		background: rgba(15, 23, 42, 0.36);
		box-shadow: 0 0 0 2.5px rgba(15, 23, 42, 0.06);
	}

	.splash-markdown :global(ol) {
		counter-reset: splash-ol;
	}

	.splash-markdown :global(ol > li) {
		position: relative;
		counter-increment: splash-ol;
		padding-left: 1.45rem;
		margin: 0.55rem 0;
	}

	.splash-markdown :global(ol > li::before) {
		content: counter(splash-ol);
		position: absolute;
		left: 0;
		top: 0.24em;
		display: inline-flex;
		align-items: center;
		justify-content: center;
		width: 1.1rem;
		height: 1.1rem;
		border-radius: 999px;
		background: rgba(15, 23, 42, 0.07);
		color: rgba(15, 23, 42, 0.78);
		font-size: 0.6875rem;
		font-weight: 600;
		line-height: 1;
	}

	.splash-markdown :global(li > ul),
	.splash-markdown :global(li > ol) {
		margin: 0.4rem 0 0.2rem;
	}

	/* Refined inline pill links that handle bare URLs cleanly */
	.splash-markdown :global(a) {
		display: inline;
		padding: 0.08rem 0.42rem;
		border-radius: 0.42rem;
		border: 1px solid rgba(15, 23, 42, 0.08);
		background: rgba(15, 23, 42, 0.04);
		color: rgba(10, 10, 12, 0.92);
		font-weight: 500;
		font-size: 0.9em;
		text-decoration: none;
		overflow-wrap: anywhere;
		box-decoration-break: clone;
		-webkit-box-decoration-break: clone;
		transition:
			background-color 150ms ease,
			border-color 150ms ease;
	}

	.splash-markdown :global(a::after) {
		content: ' ↗';
		font-size: 0.8em;
		opacity: 0.48;
	}

	.splash-markdown :global(a:hover) {
		background: rgba(15, 23, 42, 0.08);
		border-color: rgba(15, 23, 42, 0.16);
	}

	.splash-markdown :global(blockquote) {
		position: relative;
		margin: 0.9rem 0 0.2rem;
		padding: 0.7rem 0.95rem 0.7rem 1.05rem;
		border: 1px solid rgba(15, 23, 42, 0.07);
		border-radius: 0.875rem;
		background: linear-gradient(180deg, rgba(15, 23, 42, 0.025), rgba(15, 23, 42, 0.04));
		box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.75);
		font-size: 0.8125rem;
		line-height: 1.65;
		color: rgba(51, 65, 85, 0.88);
	}

	.splash-markdown :global(blockquote::before) {
		content: '';
		position: absolute;
		left: 0.4rem;
		top: 0.6rem;
		bottom: 0.6rem;
		width: 2.5px;
		border-radius: 999px;
		background: rgba(15, 23, 42, 0.22);
	}

	.splash-markdown :global(blockquote p) {
		color: inherit;
	}

	.splash-markdown :global(code) {
		display: inline-block;
		padding: 0.04rem 0.42rem;
		margin: 0 0.08rem;
		border-radius: 0.375rem;
		border: 1px solid rgba(15, 23, 42, 0.09);
		background: rgba(255, 255, 255, 0.85);
		box-shadow: 0 1px 1px rgba(15, 23, 42, 0.04);
		color: rgba(15, 23, 42, 0.88);
		font-size: 0.81em;
		font-weight: 500;
		line-height: 1.5;
		vertical-align: baseline;
		white-space: nowrap;
	}

	.splash-markdown :global(pre) {
		margin: 0.85rem 0;
		padding: 0.85rem 0.95rem;
		border-radius: 0.85rem;
		border: 1px solid rgba(255, 255, 255, 0.06);
		background: #14161a;
		color: #e2e8f0;
		font-size: 0.8125rem;
		overflow-x: auto;
	}

	.splash-markdown :global(pre code) {
		display: inline;
		padding: 0;
		margin: 0;
		border: 0;
		background: transparent;
		box-shadow: none;
		color: inherit;
		font-weight: 400;
		white-space: pre;
	}

	.splash-markdown :global(hr) {
		margin: 0.95rem 0;
		border: 0;
		height: 1px;
		background: linear-gradient(90deg, transparent, rgba(15, 23, 42, 0.12), transparent);
	}

	.splash-markdown :global(strong) {
		font-weight: 600;
		color: rgba(10, 10, 12, 0.96);
	}

	.splash-markdown :global(table) {
		width: 100%;
		margin: 0.85rem 0;
		border-collapse: separate;
		border-spacing: 0;
		overflow: hidden;
		border-radius: 0.75rem;
		border: 1px solid rgba(15, 23, 42, 0.08);
		font-size: 0.8125rem;
	}

	.splash-markdown :global(th),
	.splash-markdown :global(td) {
		padding: 0.58rem 0.75rem;
		text-align: left;
		border-bottom: 1px solid rgba(15, 23, 42, 0.06);
	}

	.splash-markdown :global(tr:last-child td) {
		border-bottom: 0;
	}

	.splash-markdown :global(th) {
		font-size: 0.72rem;
		font-weight: 600;
		letter-spacing: 0.04em;
		text-transform: uppercase;
		color: rgba(51, 65, 85, 0.75);
		background: rgba(15, 23, 42, 0.03);
	}

	:global(.dark) .splash-markdown :global(h1),
	:global(.dark) .splash-markdown :global(h2),
	:global(.dark) .splash-markdown :global(h3),
	:global(.dark) .splash-markdown :global(strong) {
		color: rgba(255, 255, 255, 0.96);
	}

	:global(.dark) .splash-markdown :global(ul > li::before) {
		background: rgba(255, 255, 255, 0.45);
		box-shadow: 0 0 0 2.5px rgba(255, 255, 255, 0.08);
	}

	:global(.dark) .splash-markdown :global(ol > li::before) {
		background: rgba(255, 255, 255, 0.09);
		color: rgba(255, 255, 255, 0.85);
	}

	:global(.dark) .splash-markdown :global(a) {
		border-color: rgba(255, 255, 255, 0.11);
		background: rgba(255, 255, 255, 0.07);
		color: rgba(255, 255, 255, 0.94);
	}

	:global(.dark) .splash-markdown :global(a:hover) {
		background: rgba(255, 255, 255, 0.12);
		border-color: rgba(255, 255, 255, 0.2);
	}

	:global(.dark) .splash-markdown :global(blockquote) {
		border-color: rgba(255, 255, 255, 0.08);
		background: linear-gradient(180deg, rgba(255, 255, 255, 0.045), rgba(255, 255, 255, 0.025));
		box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.06);
		color: rgba(203, 213, 225, 0.9);
	}

	:global(.dark) .splash-markdown :global(blockquote::before) {
		background: rgba(255, 255, 255, 0.28);
	}

	:global(.dark) .splash-markdown :global(code) {
		border-color: rgba(255, 255, 255, 0.11);
		background: rgba(255, 255, 255, 0.07);
		box-shadow: 0 1px 1px rgba(0, 0, 0, 0.22);
		color: rgba(248, 250, 252, 0.92);
	}

	:global(.dark) .splash-markdown :global(hr) {
		background: linear-gradient(90deg, transparent, rgba(255, 255, 255, 0.14), transparent);
	}

	:global(.dark) .splash-markdown :global(table) {
		border-color: rgba(255, 255, 255, 0.09);
	}

	:global(.dark) .splash-markdown :global(th),
	:global(.dark) .splash-markdown :global(td) {
		border-bottom-color: rgba(255, 255, 255, 0.07);
	}

	:global(.dark) .splash-markdown :global(th) {
		color: rgba(226, 232, 240, 0.72);
		background: rgba(255, 255, 255, 0.04);
	}

	@keyframes splash-reveal {
		from {
			opacity: 0;
			transform: translate3d(0, 12px, 0);
		}
		to {
			opacity: 1;
			transform: translate3d(0, 0, 0);
		}
	}

	@keyframes splash-shimmer {
		0% {
			transform: translateX(-100%);
		}
		100% {
			transform: translateX(100%);
		}
	}

	@keyframes splash-sheen {
		0% {
			transform: translateX(-120%) skewX(-20deg);
		}
		100% {
			transform: translateX(220%) skewX(-20deg);
		}
	}

	@media (prefers-reduced-motion: reduce) {
		.splash-stagger {
			opacity: 1;
			transform: none;
			animation: none;
		}

		.splash-cta-sheen::after,
		.splash-skeleton::after {
			animation: none;
		}

		.splash-parallax,
		.splash-image {
			transform: none;
			transition: opacity 150ms ease;
		}
	}
</style>
