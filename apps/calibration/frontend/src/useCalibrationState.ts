import { useDaiConnection } from '@luxonis/depthai-viewer-common';
import { useCallback, useEffect, useState } from 'react';
import {
	type CalibrationService,
	postToCalibrationService,
} from './services.ts';
import type { CalibrationState } from './types.ts';

const POLL_INTERVAL_MS = 500;

function isCalibrationState(payload: unknown): payload is CalibrationState {
	return typeof payload === 'object' && payload !== null && 'device' in payload;
}

export function useCalibrationState() {
	const connection = useDaiConnection();
	const [state, setState] = useState<CalibrationState | null>(null);

	const refresh = useCallback(() => {
		postToCalibrationService(
			connection.daiConnection,
			'Get Calibration State',
			{},
			(payload) => {
				if (isCalibrationState(payload)) {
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
		(service: CalibrationService, body: Record<string, unknown> = {}) => {
			postToCalibrationService(
				connection.daiConnection,
				service,
				body,
				refresh,
			);
		},
		[connection.daiConnection, refresh],
	);

	return { state, send, connected: connection.connected };
}
