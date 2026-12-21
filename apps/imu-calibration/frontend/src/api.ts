import type { DAIConnection, DAIService } from '@luxonis/depthai-viewer-common';

export type Matrix = number[][];
export type Vec3 = [number, number, number];

export interface StoredCalibration {
	rotation: Matrix | null;
	accelerometer: Matrix | null;
	gyroscope: Matrix | null;
}

export interface DeviceInfo {
	name: string;
	id: string;
	platform: string;
	productName: string;
	boardName: string;
	boardRev: string;
	imu: string;
	imuFirmware: string;
	extrinsics: 'flashed' | 'missing';
	accelerometer: CalibrationStatus;
	gyroscope: CalibrationStatus;
	socket: string;
	translationCm: number[];
	mountingSource: string;
	calibration: StoredCalibration;
	rig: Rig;
}

/** Stored camera and IMU poses (4x4, cm) in the frame of the recording camera. */
export interface Rig {
	reference: string;
	cameras: { name: string; pose: Matrix; width: number; height: number }[];
	imu: Matrix | null;
}

export type CalibrationStatus = 'missing' | 'default' | 'calibrated';

export interface CalibrationResult {
	socket: string;
	rotation: Matrix;
	translationCm: Vec3;
	/** Board design in the recording camera frame, when depthai-boards was available. */
	designTranslationCm: Vec3 | null;
	designAngleDeg: number | null;
	timeShiftMs: number;
	reprojectionPx: number;
	images: number;
	accelerometer: Matrix;
	gyroscope: Matrix;
	tagCm: number;
	/** Reasons not to flash. */
	problems: string[];
	warnings: string[];
	flashed: boolean;
}

export type Step = 'poses' | 'motion' | 'results';

export interface ImuState {
	/** Changes when the backend restarts. */
	session: number;
	seq: number;
	step: Step;
	imuReady: boolean;
	still: boolean;
	message: string;
	pose: {
		index: number;
		count: number;
		instruction: string;
		capturing: boolean;
		progress: number;
		orientationError: string | null;
		/** The six poses gave a bad fit. */
		problems: string[];
	};
	motion: {
		socket: string;
		/** aprilgrid, or a ChArUco board of DepthAI's calibrate.py such as charuco_11x8. */
		target: string;
		targets: string[];
		cornersSeen: number;
		recording: boolean;
		recorded: boolean;
		seconds: number;
		images: number;
		solving: boolean;
		solveProgress: number;
		tagCm: number | null;
	};
	samples: Sample[];
	device: DeviceInfo;
	result: CalibrationResult | null;
}

/** RAW sample in the sensor-native frame. */
export interface Sample {
	seq: number;
	accel: Vec3;
	gyro: Vec3;
}

export type Action =
	| 'capture'
	| 'back'
	| 'start'
	| 'stop'
	| 'calibrate'
	| 'record'
	| 'redo'
	| 'flash'
	| 'target';

export function callService<T>(
	connection: DAIConnection | null,
	service: 'IMU State' | 'IMU Action',
	body: Record<string, unknown>,
	onResponse: (response: T) => void = () => {},
) {
	void connection?.postToService(
		service as unknown as DAIService,
		body,
		(response) => onResponse(decode(response) as T),
	);
}

function decode(response: unknown): unknown {
	let payload = (response as { data?: unknown })?.data ?? response;
	if (ArrayBuffer.isView(payload) || payload instanceof ArrayBuffer) {
		payload = new TextDecoder().decode(payload);
	}
	return typeof payload === 'string' ? JSON.parse(payload) : payload;
}

/** DepthAI applies stored IMU calibration as Q @ (R @ raw) + b; a missing part acts as identity. */
export function applyCalibration(
	rotation: Matrix | null,
	qb: Matrix | null,
	v: Vec3,
): Vec3 {
	const r = rotation ? (rotation.map((row) => dot(row, v)) as Vec3) : v;
	return qb ? (qb.map((row) => dot(row, r) + row[3]) as Vec3) : r;
}

function dot(row: number[], v: Vec3): number {
	return row[0] * v[0] + row[1] * v[1] + row[2] * v[2];
}

export function meanVec(values: Vec3[]): Vec3 | null {
	if (!values.length) return null;
	const sum = values.reduce<Vec3>(
		(acc, v) => [acc[0] + v[0], acc[1] + v[1], acc[2] + v[2]],
		[0, 0, 0],
	);
	return [
		sum[0] / values.length,
		sum[1] / values.length,
		sum[2] / values.length,
	];
}

export const norm = (v: Vec3) => Math.hypot(v[0], v[1], v[2]);
