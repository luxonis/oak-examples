import { Button, Card, SubLabel } from '@luxonis/ui-components';
import { useMemo, useState } from 'react';
import type { PoseDraft } from '../usePoseDraft.ts';
import {
	type Intrinsics,
	type SceneCamera,
	SensorScene,
	type TransformMode,
	themeColor,
} from './SensorScene.tsx';
import {
	type RotationRows,
	type Vector,
	matrixToRows,
	rotationInParent,
	scenePoses,
	translationInParent,
} from './poseMath.ts';

const LIST_FORMAT = new Intl.ListFormat('en', { type: 'conjunction' });

const MODES: { mode: TransformMode; label: string }[] = [
	{ mode: 'translate', label: 'Move' },
	{ mode: 'rotate', label: 'Rotate' },
];

function cameraColors() {
	return [
		themeColor('--lux-intent-active-solid'),
		themeColor('--lux-intent-success-solid'),
		themeColor('--lux-intent-warning-solid'),
		themeColor('--lux-intent-error-solid'),
		themeColor('--lux-chart-y'),
		themeColor('--lux-intent-gray-solid'),
	];
}

/** The camera poses being entered, in 3D, with drag handles that fill in the pose editor. */
export function SensorView({
	poses,
	intrinsics,
}: {
	poses: PoseDraft;
	intrinsics: Record<string, Intrinsics | null>;
}) {
	const { cameras, reference, draft, selected } = poses;
	const [mode, setMode] = useState<TransformMode>('translate');
	const colors = useMemo(cameraColors, []);
	const placed = useMemo(
		() => scenePoses(cameras, reference, draft),
		[cameras, reference, draft],
	);
	const sceneCameras = useMemo(
		() =>
			cameras.map((id, index): SceneCamera => {
				const pose = placed.get(id);
				const e = pose?.matrix.elements;
				return {
					id,
					position: e ? { x: e[12], y: e[13], z: e[14] } : { x: 0, y: 0, z: 0 },
					rotation: pose
						? matrixToRows(pose.matrix)
						: [
								[1, 0, 0],
								[0, 1, 0],
								[0, 0, 1],
							],
					intrinsics: intrinsics[id] ?? null,
					measured: pose?.measured ?? false,
					color: colors[index % colors.length],
				};
			}),
		[cameras, placed, intrinsics, colors],
	);
	const editable = selected && draft[selected] ? selected : null;
	const parentPose = (id: string) => placed.get(draft[id].parent)?.matrix;
	const move = (id: string, position: Vector) => {
		const parent = parentPose(id);
		if (parent) poses.update(id, translationInParent(position, parent));
	};
	const rotate = (id: string, rotation: RotationRows) => {
		const parent = parentPose(id);
		if (parent) poses.update(id, rotationInParent(rotation, parent));
	};
	const unplaced = cameras.filter((id) => !placed.get(id)?.measured);

	return (
		<Card title="Sensor view" variant="outline" intent="white">
			<div className="calibration-card">
				<SubLabel text="Select a camera here or in Camera poses, then drag its handles. Its fields update when you let go. The tab on each camera marks its top, and the cone shows what it sees." />
				<SensorScene
					cameras={sceneCameras}
					selectedId={selected}
					onSelect={poses.select}
					editableId={editable}
					transformMode={mode}
					onMove={move}
					onRotate={rotate}
				/>
				<div className="sensor-view-footer">
					<fieldset className="sensor-view-modes" aria-label="Drag handles">
						{MODES.map((item) => (
							<Button
								key={item.mode}
								label={item.label}
								size="sm"
								variant={mode === item.mode ? 'filled' : 'outline'}
								aria-pressed={mode === item.mode}
								disabled={!editable}
								onClick={() => setMode(item.mode)}
							/>
						))}
					</fieldset>
					<SubLabel
						text={
							selected === reference
								? `${reference} is the reference camera, so it stays where it is.`
								: editable
									? `Dragging ${editable} relative to ${draft[editable].parent}.`
									: 'Select a camera to drag it.'
						}
					/>
				</div>
				{unplaced.length > 0 ? (
					<SubLabel
						text={`Cameras without a position wait in a row next to ${reference}: ${LIST_FORMAT.format(unplaced)}. Drag them into place or enter their distances.`}
					/>
				) : null}
			</div>
		</Card>
	);
}
