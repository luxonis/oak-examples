import {
	Alert,
	Button,
	Card,
	Input,
	Label,
	Select,
	SubLabel,
} from '@luxonis/ui-components';
import { type ReactNode, useEffect, useId, useRef, useState } from 'react';
import { Steps } from './AppShell.tsx';
import type { CalibrationService } from './services.ts';
import type { CameraPose } from './types.ts';
import type { Draft, PoseDraft } from './usePoseDraft.ts';

type PoseEditorProps = {
	poses: PoseDraft;
	required: boolean;
	send: (service: CalibrationService, body?: Record<string, unknown>) => void;
};

const TRANSLATION_FIELDS = [
	['x', 'X (right)'],
	['y', 'Y (down)'],
	['z', 'Z (forward)'],
] as const;
const ROTATION_FIELDS = [
	['roll', 'Roll'],
	['pitch', 'Pitch'],
	['yaw', 'Yaw'],
] as const;

const LIST_FORMAT = new Intl.ListFormat('en', { type: 'conjunction' });

function toPoses(draft: Draft) {
	const poses: Record<string, CameraPose> = {};
	for (const [camera, fields] of Object.entries(draft)) {
		const values = [
			fields.x,
			fields.y,
			fields.z,
			fields.roll,
			fields.pitch,
			fields.yaw,
		].map(Number);
		if (
			values.some(
				(value, index) =>
					!Number.isFinite(value) ||
					(index < 3 && fields[TRANSLATION_FIELDS[index][0]] === ''),
			)
		) {
			return { error: `Enter numbers for every field of ${camera}.` };
		}
		const [x, y, z, roll, pitch, yaw] = values;
		if (Math.hypot(x, y, z) === 0) {
			return {
				error: `${camera} must not sit at the same position as ${fields.parent}.`,
			};
		}
		poses[camera] = {
			parent: fields.parent,
			translation: { x, y, z },
			rotation: { roll, pitch, yaw },
		};
	}
	return { poses };
}

export function PoseEditor({ poses, required, send }: PoseEditorProps) {
	const { cameras, stored, storedReference, reference, draft, selected } =
		poses;
	const [error, setError] = useState<string | null>(null);
	const unlinked = cameras.filter(
		(camera) => !stored[camera] && camera !== storedReference,
	);
	const save = () => {
		const result = toPoses(draft);
		if ('error' in result) {
			setError(result.error ?? null);
			return;
		}
		setError(null);
		send('Set Camera Poses', { reference, poses: result.poses });
	};

	return (
		<Card title="Camera poses" variant="outline" intent="white">
			<div className="calibration-card">
				{required ? (
					<Alert
						intent="warning"
						description={
							Object.keys(stored).length > 0 && unlinked.length > 0
								? `${LIST_FORMAT.format(unlinked)} ${unlinked.length === 1 ? 'is' : 'are'} not linked to the other cameras yet. Enter ${unlinked.length === 1 ? 'its' : 'their'} pose so Dynamic Calibration knows which cameras overlap and how far apart they are.`
								: 'The cameras on this FFC board are not calibrated to each other yet. Enter their poses so Dynamic Calibration knows which cameras overlap and how far apart they are.'
						}
					/>
				) : null}
				<Steps
					items={[
						'Pick a reference camera.',
						'For every other camera, enter its position relative to another camera in centimeters, as seen from that camera, or drag it in the sensor view under the streams. Cameras that are already linked start from the poses stored on the device.',
						'Measure the distance between the lens centers. Dynamic Calibration cannot measure it, and a wrong distance makes every depth value wrong by the same percentage.',
						'Enter the rotation of each camera in degrees. Rough angles are enough; Dynamic Calibration refines them.',
					]}
				/>
				<div className="pose-field">
					<SubLabel text="Reference camera" />
					<Select
						items={cameras.map((camera) => ({
							value: camera,
							component: camera,
						}))}
						value={reference}
						onChange={poses.changeReference}
					/>
				</div>
				{Object.entries(draft).map(([camera, fields]) => (
					<CameraFieldset
						key={camera}
						camera={camera}
						selected={camera === selected}
						onSelect={() => poses.select(camera)}
					>
						{stored[camera] ? null : (
							<SubLabel text="No pose is stored for this camera yet. Enter at least one distance: a camera cannot sit at the position of the camera it is relative to." />
						)}
						<div className="pose-field">
							<SubLabel text="Relative to" />
							<Select
								items={cameras
									.filter((candidate) => candidate !== camera)
									.map((candidate) => ({
										value: candidate,
										component: candidate,
									}))}
								value={fields.parent}
								onChange={(value) => poses.update(camera, { parent: value })}
							/>
						</div>
						<div className="pose-grid">
							{TRANSLATION_FIELDS.map(([field, label]) => (
								<PoseInput
									key={field}
									label={`${label}, cm`}
									placeholder={field === 'x' ? 'e.g. 7.5' : undefined}
									value={fields[field]}
									onChange={(value) => poses.update(camera, { [field]: value })}
								/>
							))}
							{ROTATION_FIELDS.map(([field, label]) => (
								<PoseInput
									key={field}
									label={`${label}, °`}
									value={fields[field]}
									onChange={(value) => poses.update(camera, { [field]: value })}
								/>
							))}
						</div>
					</CameraFieldset>
				))}
				{error ? <Alert intent="error" description={error} /> : null}
				<div className="calibration-actions">
					<Button label="Save poses" onClick={save} />
				</div>
			</div>
		</Card>
	);
}

/** One camera's fields; selecting it in the sensor view scrolls it into view. */
function CameraFieldset({
	camera,
	selected,
	onSelect,
	children,
}: {
	camera: string;
	selected: boolean;
	onSelect: () => void;
	children: ReactNode;
}) {
	const ref = useRef<HTMLFieldSetElement>(null);
	const focused = useRef(false);
	useEffect(() => {
		// Only scroll when the selection came from the sensor view, not from typing here.
		if (selected && !focused.current) {
			ref.current?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
		}
	}, [selected]);
	return (
		<fieldset
			ref={ref}
			className="calibration-fieldset"
			data-selected={selected || undefined}
			onFocus={() => {
				focused.current = true;
				onSelect();
			}}
			onBlur={() => {
				focused.current = false;
			}}
		>
			<legend>
				<Label text={camera} weight="medium" />
			</legend>
			{children}
		</fieldset>
	);
}

function PoseInput({
	label,
	placeholder,
	value,
	onChange,
}: {
	label: string;
	placeholder?: string;
	value: string;
	onChange: (value: string) => void;
}) {
	const id = useId();
	return (
		<div className="pose-field">
			<label htmlFor={id}>
				<SubLabel text={label} />
			</label>
			<Input
				id={id}
				type="number"
				step="any"
				inputMode="decimal"
				placeholder={placeholder}
				value={value}
				onChange={(event) => onChange(event.target.value)}
			/>
		</div>
	);
}
