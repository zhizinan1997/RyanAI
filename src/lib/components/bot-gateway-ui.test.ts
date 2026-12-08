import { readFileSync } from 'node:fs';

import { describe, expect, it } from 'vitest';

import { isLoginFinished, loginView } from './chat/Settings/bot-binding-state';

const componentSource = (relativePath: string) =>
	readFileSync(new URL(relativePath, import.meta.url), 'utf8');

describe('bot gateway UI refresh behavior', () => {
	it('keeps a successful user unbind visible when the follow-up refresh fails', () => {
		const source = componentSource('./chat/Settings/BotBindings.svelte');
		const unbind = source.slice(
			source.indexOf('const unbind = async'),
			source.indexOf('\n\tonMount(load)')
		);
		const logout = unbind.indexOf('await logoutBotGatewayUserConnection');
		const localRemoval = unbind.indexOf(
			'connections = connections.filter((item) => item.channel !== channel)'
		);
		const success = unbind.indexOf("toast.success($i18n.t('{{bot}} bot unbound and disconnected.'");
		const refresh = unbind.indexOf(
			'connections = await getBotGatewayUserConnections(localStorage.token)',
			localRemoval + 1
		);

		expect(logout).toBeGreaterThanOrEqual(0);
		expect(localRemoval).toBeGreaterThan(logout);
		expect(success).toBeGreaterThan(localRemoval);
		expect(refresh).toBeGreaterThan(success);
		expect(unbind.slice(refresh)).toContain('Keep the confirmed local removal');
	});

	it('starts status polling only after the new WeChat session has been accepted', () => {
		const source = componentSource('./chat/Settings/BotBindings.svelte');
		const startLogin = source.slice(
			source.indexOf('const loginWeChat = async'),
			source.indexOf('const unbind = async')
		);
		const post = startLogin.indexOf('await beginBotGatewayUserLogin(');
		const accepted = startLogin.indexOf('loginSession = initial');
		expect(post).toBeGreaterThanOrEqual(0);
		expect(accepted).toBeGreaterThan(post);
		expect(startLogin.indexOf('setInterval(pollLogin')).toBeGreaterThan(accepted);
	});

	it('refreshes admin connection rows alongside operations polling', () => {
		const source = componentSource('./admin/Settings/Integrations.svelte');
		const polling = source.slice(
			source.indexOf('operationsPoll = setInterval'),
			source.indexOf('\n\t});', source.indexOf('operationsPoll = setInterval')) + 5
		);

		expect(polling).toContain('void loadOperations()');
		expect(polling).toContain('void loadBotConnections()');
		expect(source).toContain('if (botConnectionsLoading) return;');
	});
});

describe('WeChat binding states', () => {
	it.each(['connected', 'confirmed', 'success'])('hides obsolete QR codes after %s', (state) => {
		expect(isLoginFinished(state)).toBe(true);
		expect(loginView({ state, qr_code: 'old' })).toBe('success');
	});
	it.each(['expired', 'failed', 'logged_out', 'degraded', 'unavailable', 'disabled'])(
		'offers recovery after %s',
		(state) => {
			expect(isLoginFinished(state)).toBe(true);
			expect(loginView({ state, qr_code: 'old' })).toBe('failure');
		}
	);
	it('shows a spinner before a code arrives and a scan prompt afterwards', () => {
		expect(loginView(null)).toBe('loading');
		expect(isLoginFinished('awaiting_scan')).toBe(false);
		expect(loginView({ state: 'awaiting_scan', qr_code: 'current' })).toBe('scan');
	});
});
