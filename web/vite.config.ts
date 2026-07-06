import tailwindcss from '@tailwindcss/vite';
import { sveltekit } from '@sveltejs/kit/vite';
import { SvelteKitPWA } from '@vite-pwa/sveltekit';
import { defineConfig } from 'vite';

export default defineConfig(({ mode }) => ({
	plugins: [
		tailwindcss(),
		sveltekit(),
		SvelteKitPWA({
			strategies: 'injectManifest',
			srcDir: 'src',
			filename: 'service-worker.ts',
			registerType: 'autoUpdate',
			injectRegister: mode === 'production' ? 'auto' : false,
			manifest: {
				name: 'Bark',
				short_name: 'Bark',
				description: 'Personal AI assistant — command surface and artifact viewer',
				start_url: '/',
				scope: '/',
				display: 'standalone',
				theme_color: '#080b0a',
				background_color: '#080b0a',
				icons: [
					{
						src: '/icons/icon-192.svg',
						sizes: '192x192',
						type: 'image/svg+xml'
					},
					{
						src: '/icons/icon-512.svg',
						sizes: '512x512',
						type: 'image/svg+xml'
					},
					{
						src: '/icons/icon-192.png',
						sizes: '192x192',
						type: 'image/png'
					},
					{
						src: '/icons/icon-512.png',
						sizes: '512x512',
						type: 'image/png'
					},
					{
						src: '/icons/icon-maskable-512.png',
						sizes: '512x512',
						type: 'image/png',
						purpose: 'maskable'
					}
				],
				shortcuts: [
					{
						name: 'New thread',
						short_name: 'New',
						url: '/?action=new-thread',
						icons: [{ src: '/icons/icon-192.png', sizes: '192x192' }]
					},
					{
						name: 'Pending approvals',
						short_name: 'Approvals',
						url: '/?action=approvals',
						icons: [{ src: '/icons/icon-192.png', sizes: '192x192' }]
					}
				]
			},
			injectManifest: {
				globPatterns: ['**/*.{js,css,html,ico,png,svg,webp,woff,woff2}']
			},
			devOptions: {
				enabled: false,
				type: 'module'
			}
		})
	],
	server: {
		proxy: {
			'/ws': {
				target: 'ws://localhost:8080',
				ws: true
			},
			'/threads': 'http://localhost:8080',
			'/artifacts': 'http://localhost:8080',
			'/upload': 'http://localhost:8080',
			'/push': 'http://localhost:8080',
			'/auth': 'http://localhost:8080',
			'/files': 'http://localhost:8080',
			'/approval': 'http://localhost:8080',
			'/transcribe': 'http://localhost:8080',
			'/.well-known': 'http://localhost:8080'
		}
	}
}));
