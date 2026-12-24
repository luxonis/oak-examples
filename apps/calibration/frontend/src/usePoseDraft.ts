import { useState } from 'react';
import type { PoseFields } from './sensorView/poseMath.ts';
import type { CameraPose } from './types.ts';

export type Draft = Record<string, PoseFields>;

function createDraft(
	cameras: string[],
	reference: string,
	stored: Record<string, CameraPose>,
): Draft {
	return Object.fromEntries(
		cameras
			.filter((camera) => camera !== reference)
			.map((camera) => {
				const pose = stored[camera];
				if (pose && pose.parent !== camera && cameras.includes(pose.parent)) {
					return [
						camera,
						{
							parent: pose.parent,
							x: String(pose.translation.x),
							y: String(pose.translation.y),
							z: String(pose.translation.z),
							roll: String(pose.rotation.roll),
							pitch: String(pose.rotation.pitch),
							yaw: String(pose.rotation.yaw),
						},
					];
				}
				return [
					camera,
					{
						parent: reference,
						x: '',
						y: '0',
						z: '0',
						roll: '0',
						pitch: '0',
						yaw: '0',
					},
				];
			}),
	);
}

function initialReference(cameras: string[], reference: string | null) {
	return reference && cameras.includes(reference) ? reference : cameras[0];
}

/**
 * The camera poses being entered, shared by the pose editor and the sensor view.
 * Starts again from the device's poses whenever they change, such as after a save.
 */
export function usePoseDraft(
	cameras: string[],
	stored: Record<string, CameraPose>,
	storedReference: string | null,
) {
	const source = JSON.stringify([cameras, stored, storedReference]);
	const [currentSource, setCurrentSource] = useState(source);
	const [reference, setReference] = useState(() =>
		initialReference(cameras, storedReference),
	);
	const [draft, setDraft] = useState(() =>
		createDraft(cameras, reference, stored),
	);
	const [selected, setSelected] = useState<string | null>(null);

	if (source !== currentSource) {
		const nextReference = initialReference(cameras, storedReference);
		setCurrentSource(source);
		setReference(nextReference);
		setDraft(createDraft(cameras, nextReference, stored));
	}

	return {
		cameras,
		stored,
		storedReference,
		reference,
		draft,
		selected,
		select: setSelected,
		changeReference: (camera: string) => {
			setReference(camera);
			setDraft(createDraft(cameras, camera, stored));
		},
		update: (camera: string, fields: Partial<PoseFields>) =>
			setDraft((current) => ({
				...current,
				[camera]: { ...current[camera], ...fields },
			})),
	};
}

export type PoseDraft = ReturnType<typeof usePoseDraft>;
