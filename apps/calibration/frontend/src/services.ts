import type {
	DAIConnection,
	DAIResponse,
	DAIService,
} from '@luxonis/depthai-viewer-common';

export type CalibrationService =
	| 'Get Calibration State'
	| 'Check Calibration'
	| 'Recalibrate'
	| 'Cancel Calibration'
	| 'Apply Calibration'
	| 'Flash Calibration'
	| 'Discard Calibration'
	| 'Select Cameras'
	| 'Select Group'
	| 'Set Camera Poses'
	| 'Restore Calibration'
	| 'Retry Pipeline';

export function postToCalibrationService(
	connection: DAIConnection | null,
	service: CalibrationService,
	body: Record<string, unknown>,
	onResponse: (payload: unknown) => void = () => {},
) {
	void connection?.postToService(
		service as unknown as DAIService,
		body,
		(response: DAIResponse<unknown>) => onResponse(decodePayload(response)),
		() => {},
	);
}

function decodePayload(response: unknown): unknown {
	let payload = response;
	if (
		typeof payload === 'object' &&
		payload !== null &&
		Object.hasOwn(payload, 'data')
	) {
		payload = (payload as { data: unknown }).data;
	}
	try {
		if (typeof payload === 'string') {
			return JSON.parse(payload);
		}
		if (payload instanceof ArrayBuffer) {
			return JSON.parse(new TextDecoder().decode(payload));
		}
		if (ArrayBuffer.isView(payload)) {
			return JSON.parse(
				new TextDecoder().decode(
					new Uint8Array(
						payload.buffer,
						payload.byteOffset,
						payload.byteLength,
					),
				),
			);
		}
	} catch (error) {
		console.error('[Calibration] Failed to parse service response:', error);
		return null;
	}
	return payload;
}
