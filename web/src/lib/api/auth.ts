import { pairAuth } from '$lib/api/rest';

export async function pairWithCode(code: string): Promise<boolean> {
	const result = await pairAuth(code.trim());
	return result.ok;
}

export function isAuthenticated(): boolean {
	// Session is httpOnly cookie — presence inferred by successful API calls
	return true;
}
