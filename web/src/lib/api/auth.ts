import { pairAuth } from '$lib/api/rest';

export async function pairWithCode(code: string): Promise<{ ok: boolean; token?: string }> {
	return pairAuth(code.trim());
}

export function isAuthenticated(): boolean {
	// Session is httpOnly cookie — presence inferred by successful API calls
	return true;
}
