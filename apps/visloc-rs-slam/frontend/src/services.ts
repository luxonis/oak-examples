import type {
	DAIConnection,
	DAIResponse,
	DAIService,
} from '@luxonis/depthai-viewer-common';

export const SLAM_SERVICES = [
	'Map State',
	'Save Map',
	'Load Map',
	'Start Mapping',
	'Delete Map',
] as const;

export type SlamService = (typeof SLAM_SERVICES)[number];

export type SavedMap = {
	name: string;
	saved: string;
	images: number;
	landmarks: number;
};

export type SaveOutcome = {
	id: number;
	name: string;
	pending: boolean;
	ok?: boolean;
	error?: string | null;
	images?: number | null;
	landmarks?: number | null;
	seconds?: number;
};

export type MapState = {
	ok: boolean;
	message?: string;
	mode: 'mapping' | 'localization';
	map: string | null;
	phase: 'starting' | 'running' | 'restarting';
	next: { mode: string; map: string | null } | null;
	notice: string | null;
	live: {
		status?: string;
		tracking?: boolean;
		keyframes?: number | null;
		landmarks?: number | null;
		loop_pairs?: number | null;
		fixes?: number | null;
		attempts?: number | null;
		save?: SaveOutcome | null;
		failure?: string | null;
	};
	maps: SavedMap[];
};

export type ServiceReply = { ok: boolean; message?: string; exists?: boolean };

function decodePayload(response: unknown): unknown {
	let payload = response;
	if (
		typeof payload === 'object' &&
		payload !== null &&
		Object.hasOwn(payload, 'data')
	) {
		payload = (payload as { data: unknown }).data;
	}
	if (typeof payload === 'string') {
		return JSON.parse(payload);
	}
	if (payload instanceof DataView) {
		return JSON.parse(new TextDecoder().decode(payload));
	}
	if (payload instanceof ArrayBuffer) {
		return JSON.parse(new TextDecoder('utf-8').decode(payload));
	}
	if (ArrayBuffer.isView(payload)) {
		return JSON.parse(
			new TextDecoder('utf-8').decode(
				new Uint8Array(payload.buffer, payload.byteOffset, payload.byteLength),
			),
		);
	}
	return payload;
}

/** Calls a backend service; resolves with its JSON reply. */
export function callSlamService<T extends ServiceReply>(
	connection: DAIConnection | null,
	service: SlamService,
	body: Record<string, unknown> = {},
): Promise<T> {
	return new Promise((resolve, reject) => {
		if (!connection) {
			reject(new Error('Not connected to the device.'));
			return;
		}
		const parse = (response: DAIResponse<unknown>) => {
			try {
				resolve(decodePayload(response) as T);
			} catch (error) {
				reject(error);
			}
		};
		connection
			.postToService(
				service as unknown as DAIService,
				body,
				parse,
				(response) =>
					reject(new Error(String(response?.error ?? 'No response.'))),
			)
			.catch(reject);
	});
}
