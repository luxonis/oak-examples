import type { DAIConnection, DAIService } from '@luxonis/depthai-viewer-common';

export type Matrix = number[][];
export type Vec3 = [number, number, number];

export type Phase = 'setup' | 'capture' | 'processing' | 'results';
export type View = 'Live' | '3D view';
export type CalibMode = 'full' | 'extrinsics_only';
export type TargetMode = 'screen' | 'printed';

export interface RigCamera {
	socket: string;
	name: string;
	pose: Matrix;
	width: number;
	height: number;
}

export interface Rig3D {
	reference: string | null;
	cameras: RigCamera[];
}

export interface DeviceInfo {
	name: string;
	id: string;
	platform: string;
	productName: string;
	boardName: string;
	boardRev: string;
	cameraCount: number;
	eepromCalibrated: boolean;
	rig: Rig3D;
}

export interface StoredIntrinsics {
	available: boolean;
	source: string | null;
	width: number;
	height: number;
	model: string | null;
	lensPosition: number | null;
}

export interface BoardCamera {
	name: string;
	type: 'color' | 'mono';
	hfov: number;
	extrinsics?: {
		to_cam: string;
		specTranslation: { x: number; y: number; z: number };
		rotation?: { r: number; p: number; y: number };
	};
	enabled: boolean;
	connected: boolean;
	model: 'perspective' | 'fisheye';
	sensorName: string;
	size: [number, number];
	hasAutofocus: boolean;
	lensPosition: number;
	storedIntrinsics: StoredIntrinsics;
}

export interface BoardConfig {
	name: string;
	revision?: string;
	cameras: Record<string, BoardCamera>;
	stereo_config?: { left_cam: string; right_cam: string };
}

export interface CharucoSpec {
	squaresX: number;
	squaresY: number;
	squareCm: number;
	markerCm: number;
	dictionary: string;
	legacyPattern: boolean;
}

export interface TargetConfig {
	mode: TargetMode;
	presetId: string;
	boardFixed: boolean;
	charuco: CharucoSpec;
}

export interface TargetPreset {
	id: string;
	squaresX: number;
	squaresY: number;
	defaultSquareCm: number;
	kind: TargetMode;
	label: string;
	dictionary: string;
	legacyPattern: boolean;
}

export interface AfCameraState {
	status: 'idle' | 'measuring' | 'locked';
	livePosition: number | null;
	lockedPosition: number | null;
}

export interface SavedDataset {
	name: string;
	path: string;
	sets: number;
	boardName: string;
	mode: CalibMode;
	createdAt: string;
}

export type PoseBucket = 'frontal' | 'left' | 'right' | 'up' | 'down';

export interface PairState {
	key: string;
	a: string;
	b: string;
	shared: number;
	need: number;
	coverageA: number;
	coverageB: number;
	ok: boolean;
}

export interface CaptureState {
	sets: number;
	auto: boolean;
	ready: boolean;
	canProcess: boolean;
	saving: boolean;
	manualPending: boolean;
	moving?: boolean;
	grid: number;
	guidance: { text: string; camera: string | null };
	cameras: Record<
		string,
		{ coverage: number; detected: boolean; sets: number; corners?: number }
	>;
	pairs: PairState[];
	view: string | null;
	poses: Record<PoseBucket, { have: number; need: number }>;
}

export interface CameraResult {
	cameras: {
		socket: string;
		name: string;
		source: 'calibrated' | 'reused';
		model: string;
		size: [number, number];
		views: number;
		coverage: number;
		rmsNew: number;
		rmsOld: number | null;
	}[];
	pairs: {
		from: string;
		to: string;
		views: number;
		newPx: number;
		oldPx: number | null;
		baselineCm: number | null;
		specBaselineCm: number | null;
	}[];
	stereo: {
		left: string;
		right: string;
		epipolarNew: number;
		epipolarOld: number | null;
	} | null;
	problems: string[];
	warnings: string[];
}

export interface CalibrationState {
	session: number;
	phase: Phase;
	message: string;
	messageOk: boolean;
	device: DeviceInfo;
	boardNames: string[];
	boardSource: string;
	board: BoardConfig;
	boardProblems: string[];
	mode: CalibMode;
	target: TargetConfig;
	presets: TargetPreset[];
	dictionaries: string[];
	af: Record<string, AfCameraState>;
	datasets: SavedDataset[];
	capture: CaptureState | null;
	processing: { progress: number; stage: string } | null;
	cameraResult: CameraResult | null;
	hasRectifiedPreview: boolean;
	newRig: Rig3D | null;
	datasetPath: string | null;
	reportPath: string | null;
	calibPath: string | null;
	problems: string[];
	dryRun: boolean;
	flashed: boolean;
	savingCalibration: boolean;
	canRecapture: boolean;
	backupPath: string | null;
}

export type Act = (action: string, payload?: Record<string, unknown>) => void;

export function callService<T>(
	daiConnection: DAIConnection | null,
	name: string,
	payload: Record<string, unknown>,
	onReply?: (reply: T) => void,
): void {
	if (!daiConnection) return;
	daiConnection.postToService(name as DAIService, payload, (reply: unknown) => {
		if (reply && typeof reply === 'object') {
			onReply?.(reply as T);
		}
	});
}
