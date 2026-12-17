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

function createDraft(cameras: string[], reference: string): Draft {
	return Object.fromEntries(
		cameras
			.filter((camera) => camera !== reference)
			.map((camera) => [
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
			]),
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

export function PoseEditor({ cameras, required, send }: PoseEditorProps) {
	const [reference, setReference] = useState(cameras[0]);
	const [draft, setDraft] = useState(() => createDraft(cameras, cameras[0]));
	const [error, setError] = useState<string | null>(null);

	const changeReference = (camera: string) => {
		setReference(camera);
		setDraft(createDraft(cameras, camera));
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
						description="The cameras on this FFC board are not calibrated to each other yet. Enter their approximate poses so Dynamic Calibration knows which cameras overlap."
					/>
				) : null}
				<Steps
					items={[
						'Pick a reference camera.',
						'For every other camera, enter its position relative to another camera in centimeters, as seen from that camera.',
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
	value,
	onChange,
}: { label: string; value: string; onChange: (value: string) => void }) {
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
				value={value}
				onChange={(event) => onChange(event.target.value)}
			/>
		</div>
	);
}
