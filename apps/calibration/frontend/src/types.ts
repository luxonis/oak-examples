import type { Intrinsics } from './sensorView/SensorScene.tsx';

export type CameraKind = 'color' | 'mono' | 'tof' | 'thermal' | 'other';

export type Camera = {
	socket: string;
	sensor: string;
	kind: CameraKind;
	hasIntrinsics: boolean;
	/** Pinhole intrinsics at the calibrated resolution, or null without intrinsics. */
	intrinsics: Intrinsics | null;
};

export type Run = {
	kind: 'quality' | 'recalibration';
	phase: 'collecting' | 'solving';
	force: boolean;
	dataAcquired: number;
	coverageAcquired: number;
};

export type QualityClass = 'good' | 'can_be_improved' | 'needs_recalibration';

export type PairDifference = {
	cameras: [string, string];
	rotation: { x: number; y: number; z: number };
	magnitude: number;
};

export type CalibrationResult = {
	kind: Run['kind'];
	quality: QualityClass;
	maxRotationDeg: number;
	pairs: PairDifference[];
	improvements: ('fill_rate' | 'accuracy')[];
	sampsonErrorCurrent: number;
	sampsonErrorNew: number;
};

export type Failure = {
	code: 'insufficient_coverage' | 'timed_out' | 'rejected' | 'failed';
	message: string;
	canForce: boolean;
};

export type Notice = {
	id: number;
	kind: 'info' | 'success' | 'error';
	message: string;
};

export type HistoryEntry = {
	id: string;
	label: string;
	createdAt: number;
};

export type CalibrationState = {
	device: { id: string; product: string; platform: string; isFfc: boolean };
	cameras: Camera[];
	selection: string[];
	groups: string[][];
	activeGroup: number;
	unchanged: string[];
	streams: string[];
	hasDepthPreview: boolean;
	unsupportedReason: string | null;
	needsPoses: boolean;
	posesPending: boolean;
	/** The camera most stored poses lead to, or null when none are stored. */
	poseReference: string | null;
	/** Poses already stored on the device, keyed by camera, as the pose editor's starting values. */
	storedPoses: Record<string, CameraPose>;
	run: Run | null;
	result: CalibrationResult | null;
	hasPendingCalibration: boolean;
	applied: boolean;
	failure: Failure | null;
	notice: Notice | null;
	history: HistoryEntry[];
	pipelineError: string | null;
};

export type CameraPose = {
	parent: string;
	translation: { x: number; y: number; z: number };
	rotation: { roll: number; pitch: number; yaw: number };
};
