type Session = { state: string; qr_code: string | null };
const success = new Set(['connected', 'confirmed', 'success']);
const failure = new Set([
	'expired',
	'error',
	'failed',
	'cancelled',
	'logged_out',
	'disabled',
	'degraded',
	'unavailable'
]);

export const isLoginFinished = (state?: string): boolean =>
	success.has(state ?? '') || failure.has(state ?? '');

export const loginView = (session: Session | null): 'success' | 'failure' | 'scan' | 'loading' => {
	if (success.has(session?.state ?? '')) return 'success';
	if (failure.has(session?.state ?? '')) return 'failure';
	return session?.qr_code ? 'scan' : 'loading';
};
