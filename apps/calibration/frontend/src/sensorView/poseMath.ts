import * as THREE from 'three';

/**
 * Camera poses as the pose editor enters them: each camera relative to its parent camera,
 * in the parent's frame (X right, Y down, Z forward), in centimeters, with ZYX Euler angles
 * in degrees. The backend uses the same convention (`camera_poses.euler_to_rotation`).
 */
export type PoseFields = Record<
	'parent' | 'x' | 'y' | 'z' | 'roll' | 'pitch' | 'yaw',
	string
>;
export type Vector = { x: number; y: number; z: number };
export type RotationRows = number[][];

export type ScenePose = {
	matrix: THREE.Matrix4;
	/** False when the scene shows the camera at a placeholder position. */
	measured: boolean;
};

/** Spacing of the placeholder row for cameras without a position yet. */
const PLACEHOLDER_SPACING_CM = 8;
const DECIMALS = 2;

function degrees(value: number) {
	return THREE.MathUtils.radToDeg(value);
}

function rotationMatrix(fields: PoseFields) {
	const angles = [fields.roll, fields.pitch, fields.yaw];
	if (angles.some((angle) => angle.trim() === '')) {
		return null;
	}
	const [roll, pitch, yaw] = angles.map(Number);
	if (![roll, pitch, yaw].every(Number.isFinite)) {
		return null;
	}
	return new THREE.Matrix4().makeRotationFromEuler(
		new THREE.Euler(
			THREE.MathUtils.degToRad(roll),
			THREE.MathUtils.degToRad(pitch),
			THREE.MathUtils.degToRad(yaw),
			'ZYX',
		),
	);
}

function translation(fields: PoseFields): Vector | null {
	const values = [fields.x, fields.y, fields.z];
	if (values.some((value) => value.trim() === '')) {
		return null;
	}
	const [x, y, z] = values.map(Number);
	if (![x, y, z].every(Number.isFinite) || Math.hypot(x, y, z) === 0) {
		return null;
	}
	return { x, y, z };
}

/**
 * Pose of every camera in the reference camera's frame. A camera whose position is not
 * entered yet, or whose chain does not reach the reference, sits in a row next to the
 * reference so it can still be selected and dragged into place.
 */
export function scenePoses(
	cameras: string[],
	reference: string,
	draft: Record<string, PoseFields>,
) {
	const poses = new Map<string, ScenePose>([
		[reference, { matrix: new THREE.Matrix4(), measured: true }],
	]);
	const referenceIndex = cameras.indexOf(reference);
	const placeholder = (camera: string) =>
		new THREE.Vector3(
			(cameras.indexOf(camera) - referenceIndex) * PLACEHOLDER_SPACING_CM,
			0,
			0,
		);
	const resolve = (camera: string, visiting: Set<string>): ScenePose => {
		const known = poses.get(camera);
		if (known) {
			return known;
		}
		const fields = draft[camera];
		const parent =
			fields && !visiting.has(fields.parent)
				? resolve(fields.parent, new Set([...visiting, camera]))
				: null;
		const rotation = fields ? rotationMatrix(fields) : null;
		const offset = fields ? translation(fields) : null;
		const pose: ScenePose =
			parent && rotation
				? {
						matrix: parent.matrix
							.clone()
							.multiply(
								rotation.setPosition(
									offset?.x ?? 0,
									offset?.y ?? 0,
									offset?.z ?? 0,
								),
							),
						measured: parent.measured && offset !== null,
					}
				: { matrix: new THREE.Matrix4(), measured: false };
		if (!pose.measured) {
			pose.matrix.setPosition(placeholder(camera));
		}
		poses.set(camera, pose);
		return pose;
	};
	for (const camera of cameras) {
		resolve(camera, new Set());
	}
	return poses;
}

function format(value: number) {
	// Adding 0 turns -0 into 0.
	return String(Number(value.toFixed(DECIMALS)) + 0);
}

/** Fields for a camera dragged to `position` in the reference frame. */
export function translationInParent(position: Vector, parent: THREE.Matrix4) {
	const local = new THREE.Vector3(
		position.x,
		position.y,
		position.z,
	).applyMatrix4(parent.clone().invert());
	return { x: format(local.x), y: format(local.y), z: format(local.z) };
}

/** Fields for a camera rotated to `rotation` in the reference frame. */
export function rotationInParent(
	rotation: RotationRows,
	parent: THREE.Matrix4,
) {
	const local = new THREE.Matrix4()
		.extractRotation(parent)
		.invert()
		.multiply(rowsToMatrix(rotation));
	const euler = new THREE.Euler().setFromRotationMatrix(local, 'ZYX');
	return {
		roll: format(degrees(euler.x)),
		pitch: format(degrees(euler.y)),
		yaw: format(degrees(euler.z)),
	};
}

export function matrixToRows(matrix: THREE.Matrix4): RotationRows {
	const e = matrix.elements;
	return [
		[e[0], e[4], e[8]],
		[e[1], e[5], e[9]],
		[e[2], e[6], e[10]],
	];
}

export function rowsToMatrix(rows: RotationRows) {
	return new THREE.Matrix4().set(
		rows[0][0],
		rows[0][1],
		rows[0][2],
		0,
		rows[1][0],
		rows[1][1],
		rows[1][2],
		0,
		rows[2][0],
		rows[2][1],
		rows[2][2],
		0,
		0,
		0,
		0,
		1,
	);
}
