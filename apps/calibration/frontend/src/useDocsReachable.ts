import { useEffect, useState } from 'react';

export const DOCS = {
	dynamicCalibration:
		'https://docs.luxonis.com/hardware/platform/depth/dynamic-calibration/',
	manualCalibration:
		'https://docs.luxonis.com/hardware/platform/depth/manual-calibration/',
	ffcCalibration:
		'https://docs.luxonis.com/hardware/platform/deploy/oak4-ffc-getting-started/calibration-specification/',
};

const PROBE_URL = 'https://docs.luxonis.com/favicon.ico';
const PROBE_INTERVAL_MS = 30_000;
const PROBE_TIMEOUT_MS = 5_000;

/** Whether the docs site answers, so links are shown only when they can open. */
export function useDocsReachable() {
	const [reachable, setReachable] = useState(false);

	useEffect(() => {
		let cancelled = false;
		const probe = async () => {
			const controller = new AbortController();
			const timeout = window.setTimeout(
				() => controller.abort(),
				PROBE_TIMEOUT_MS,
			);
			try {
				await fetch(PROBE_URL, {
					mode: 'no-cors',
					cache: 'no-store',
					signal: controller.signal,
				});
				if (!cancelled) setReachable(true);
			} catch {
				if (!cancelled) setReachable(false);
			} finally {
				window.clearTimeout(timeout);
			}
		};
		void probe();
		const interval = window.setInterval(probe, PROBE_INTERVAL_MS);
		window.addEventListener('online', probe);
		window.addEventListener('offline', probe);
		return () => {
			cancelled = true;
			window.clearInterval(interval);
			window.removeEventListener('online', probe);
			window.removeEventListener('offline', probe);
		};
	}, []);

	return reachable;
}
