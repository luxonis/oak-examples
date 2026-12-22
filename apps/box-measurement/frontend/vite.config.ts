import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

export default defineConfig({
	base: '',
	plugins: [react()],
	optimizeDeps: {
		exclude: ['@luxonis/depthai-viewer-common'],
		include: [
			'@luxonis/depthai-pipeline-lib',
			'@luxonis/ui-utils',
			'lodash',
			'react-dnd',
			'shallowequal',
			'zustand',
		],
	},
	define: {
		global: {},
	},
	worker: {
		format: 'es',
	},
	build: {
		rollupOptions: {
			maxParallelFileOps: 8,
			output: {
				format: 'esm',
			},
		},
	},
});
