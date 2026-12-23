import {
	Alert,
	Button,
	Card,
	Input,
	Label,
	Select,
	SubLabel,
} from '@luxonis/ui-components';
import { useId, useState } from 'react';
import { Steps } from './AppShell.tsx';
import type { CalibrationService } from './services.ts';
import type { CameraPose } from './types.ts';

type PoseEditorProps = {
	cameras: string[];
	/** Poses already stored on the device; cameras without one start empty. */
	stored: Record<string, CameraPose>;
	initialReference: string | null;
	required: boolean;
	send: (service: CalibrationService, body?: Record<string, unknown>) => void;
};

type Draft = Record<
	string,
	Record<'parent' | 'x' | 'y' | 'z' | 'roll' | 'pitch' | 'yaw', string>
>;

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

export function PoseEditor({
	cameras,
	stored,
	initialReference,
	required,
	send,
}: PoseEditorProps) {
	const [reference, setReference] = useState(() =>
		initialReference && cameras.includes(initialReference)
			? initialReference
			: cameras[0],
	);
	const [draft, setDraft] = useState(() =>
		createDraft(cameras, reference, stored),
	);
	const [error, setError] = useState<string | null>(null);
	const unlinked = cameras.filter(
		(camera) => !stored[camera] && camera !== initialReference,
	);

	const changeReference = (camera: string) => {
		setReference(camera);
		setDraft(createDraft(cameras, camera, stored));
	};
	const update = (camera: string, field: keyof Draft[string], value: string) =>
		setDraft((current) => ({
			...current,
			[camera]: { ...current[camera], [field]: value },
		}));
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
								? `${LIST_FORMAT.format(unlinked)} ${unlinked.length === 1 ? 'is' : 'are'} not linked to the other cameras yet. Enter ${unlinked.length === 1 ? 'its' : 'their'} approximate pose so Dynamic Calibration knows which cameras overlap.`
								: 'The cameras on this FFC board are not calibrated to each other yet. Enter their approximate poses so Dynamic Calibration knows which cameras overlap.'
						}
					/>
				) : null}
				<Steps
					items={[
						'Pick a reference camera.',
						'For every other camera, enter its position relative to another camera in centimeters, as seen from that camera. Cameras that are already linked start from the poses stored on the device.',
						'Enter its rotation in degrees. Rough values are enough; Dynamic Calibration solves the exact poses.',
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
						onChange={changeReference}
					/>
				</div>
				{Object.entries(draft).map(([camera, fields]) => (
					<fieldset key={camera} className="calibration-fieldset">
						<legend>
							<Label text={camera} weight="medium" />
						</legend>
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
								onChange={(value) => update(camera, 'parent', value)}
							/>
						</div>
						<div className="pose-grid">
							{TRANSLATION_FIELDS.map(([field, label]) => (
								<PoseInput
									key={field}
									label={`${label}, cm`}
									placeholder={field === 'x' ? 'e.g. 7.5' : undefined}
									value={fields[field]}
									onChange={(value) => update(camera, field, value)}
								/>
							))}
							{ROTATION_FIELDS.map(([field, label]) => (
								<PoseInput
									key={field}
									label={`${label}, °`}
									value={fields[field]}
									onChange={(value) => update(camera, field, value)}
								/>
							))}
						</div>
					</fieldset>
				))}
				{error ? <Alert intent="error" description={error} /> : null}
				<div className="calibration-actions">
					<Button label="Save poses" onClick={save} />
				</div>
			</div>
		</Card>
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
