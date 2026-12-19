import { useDaiConnection } from '@luxonis/depthai-viewer-common';
import { useCallback, useEffect, useState } from 'react';
import { type SetupService, postToSetupService } from './services.ts';
import type { SetupState } from './types.ts';

const POLL_INTERVAL_MS = 1000;

function isSetupState(payload: unknown): payload is SetupState {
	return typeof payload === 'object' && payload !== null && 'ports' in payload;
}

export function useSetupState() {
	const connection = useDaiConnection();
	const [state, setState] = useState<SetupState | null>(null);

	const refresh = useCallback(() => {
		postToSetupService(
			connection.daiConnection,
			'Get Setup State',
			{},
			(payload) => {
				if (isSetupState(payload)) {
					setState(payload);
				}
			},
		);
	}, [connection.daiConnection]);

	useEffect(() => {
		if (!connection.connected) {
			return;
		}
		refresh();
		const interval = window.setInterval(refresh, POLL_INTERVAL_MS);
		return () => window.clearInterval(interval);
	}, [connection.connected, refresh]);

	const send = useCallback(
		(service: SetupService) => {
			postToSetupService(connection.daiConnection, service, {}, refresh);
		},
		[connection.daiConnection, refresh],
	);

	return { state, send };
}
