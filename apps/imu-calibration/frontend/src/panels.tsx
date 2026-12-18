import {
	Alert,
	Button,
	Card,
	Flex,
	Label,
	NormalText,
	Progress,
	SubLabel,
	Switch,
} from '@luxonis/ui-components';
import { type ReactNode, useId } from 'react';
import {
	type Action,
	type CalibrationResult,
	type CalibrationStatus,
	type DeviceInfo,
	type ImuState,
	type Matrix,
	type Vec3,
	norm,
} from './api.ts';

const GRAVITY = 9.80665;

export interface LiveCheck {
	gravity: Vec3 | null;
	gyro: Vec3 | null;
}

const fmt = (v: number, digits = 4) => (v >= 0 ? '+' : '') + v.toFixed(digits);

function Panel({ title, children }: { title: string; children: ReactNode }) {
	return (
		<Card
			title={title}
			variant="outline"
			intent="white"
			contentClassName="flex flex-col gap-3"
		>
			{children}
		</Card>
	);
}

function MatrixView({ label, matrix }: { label: string; matrix: Matrix }) {
	return (
		<div className="flex flex-col gap-1">
			<Label text={label} />
			<SubLabel
				font="monospace"
				className="whitespace-pre rounded-md bg-muted px-3 py-2"
			>
				{matrix.map((row) => row.map((v) => fmt(v)).join('  ')).join('\n')}
			</SubLabel>
		</div>
	);
}

export function PoseCard({
	state,
	act,
}: { state: ImuState; act: (action: Action) => void }) {
	const { pose, phase } = state;
	const capturing = phase === 'capturing';
	return (
		<Panel title={`Pose ${pose.index} of ${pose.count}`}>
			<Progress
				aria-label="Poses captured"
				value={((pose.index - 1) / pose.count) * 100}
			/>
			<img
				src={`poses/${pose.index}.webp`}
				alt={`Pose ${pose.index}`}
				className="w-full rounded-md border border-border"
			/>
			<NormalText text={pose.instruction} />
			{capturing ? (
				<div className="flex flex-col gap-1">
					<Label
						color="success"
						text={`Capturing ${Math.round(state.progress * 100)}%, hold still.`}
					/>
					<Progress
						aria-label="Capture progress"
						value={state.progress * 100}
						color="success"
					/>
				</div>
			) : !state.imuReady ? (
				<Label text="Waiting for IMU data..." />
			) : (
				<div className="flex flex-col">
					<Label
						color={state.still ? 'success' : 'warning'}
						text={state.still ? 'Device is still.' : 'Device is moving.'}
					/>
					{pose.index > 1 && (
						<Label
							color={state.orientationError ? 'warning' : 'success'}
							text={state.orientationError ?? 'Orientation matches the guide.'}
						/>
					)}
				</div>
			)}
			<div className="flex gap-2">
				<Button
					className="flex-1"
					onClick={() => act('capture')}
					disabled={capturing || !state.imuReady}
				>
					Capture
				</Button>
				<Button
					className="flex-1"
					variant="outline"
					intent="gray"
					onClick={() => act('back')}
					disabled={capturing || pose.index === 1}
				>
					Back
				</Button>
			</div>
			{state.message && (
				<Alert intent="error" variant="light" description={state.message} />
			)}
		</Panel>
	);
}

/** Keyed by `specMatch`. The poses are only checked against each other, so a wrong first pose passes the fit. */
const ROTATION_WARNING: Record<string, string> = {
	true: '',
	false:
		'The rotation differs from the board design. Did you start in pose 1 as in the photo?',
	null: 'The rotation could not be checked against the board design. Make sure pose 1 matched the photo.',
};

export function ResultsCard({
	result,
	device,
	message,
	act,
}: {
	result: CalibrationResult;
	device: DeviceInfo;
	message: string;
	act: (action: Action) => void;
}) {
	const rotationWarning = ROTATION_WARNING[String(result.specMatch)];
	const flash = () => {
		const question = `Flash the new IMU calibration to ${device.name}?`;
		if (window.confirm([rotationWarning, question].join(' ').trim())) {
			act('flash');
		}
	};
	return (
		<Panel title="Results">
			{result.problems.length ? (
				result.problems.map((p) => (
					<Alert key={p} intent="error" variant="light" description={p} />
				))
			) : (
				<Alert
					intent="success"
					variant="light"
					description={`The fit is good. Tilt the device to any angle: the new |g| should stay at ${GRAVITY.toFixed(2)} m/s².`}
				/>
			)}
			{rotationWarning && (
				<Alert intent="warning" variant="light" description={rotationWarning} />
			)}
			<MatrixView
				label={`IMU → ${device.socket} rotation${
					result.specMatch ? ' (matches depthai-boards)' : ''
				}`}
				matrix={result.rotation}
			/>
			<MatrixView
				label="Accelerometer [Q|b], b in m/s²"
				matrix={result.accelerometer}
			/>
			<MatrixView
				label="Gyroscope bias b, rad/s"
				matrix={[result.gyroscope.map((row) => row[3])]}
			/>
			<Label
				text={`Pose tilt vs guide: ${result.poseTilts
					.map((t) => `${t.toFixed(1)}°`)
					.join(', ')}`}
			/>
			<div className="flex gap-2">
				<Button
					className="flex-1"
					onClick={flash}
					disabled={result.flashed || result.problems.length > 0}
				>
					{result.flashed ? 'Flashed' : 'Flash to device'}
				</Button>
				<Button
					className="flex-1"
					variant="outline"
					intent="gray"
					onClick={() => act('redo')}
				>
					Redo
				</Button>
			</div>
			{message && (
				<Alert
					intent={result.flashed ? 'success' : 'error'}
					variant="light"
					bodyClassName="break-all"
					description={message}
				/>
			)}
		</Panel>
	);
}

export function LiveCheckCard({
	stored,
	preview,
	flashed,
}: { stored: LiveCheck; preview: LiveCheck | null; flashed: boolean }) {
	const columns: [string, LiveCheck][] = [['Stored', stored]];
	if (preview) columns.push([flashed ? 'New (flashed)' : 'New', preview]);
	const rows: [string, string, (c: LiveCheck) => string][] = [
		[
			'|g|, m/s²',
			GRAVITY.toFixed(2),
			(c) => (c.gravity ? norm(c.gravity).toFixed(3) : '-'),
		],
		...(['x', 'y', 'z'] as const).map(
			(axis, i): [string, string, (c: LiveCheck) => string] => [
				`Gyro ${axis}, rad/s`,
				'0',
				(c) => (c.gyro ? fmt(c.gyro[i]) : '-'),
			],
		),
	];
	return (
		<Panel title="Live check">
			<SubLabel text="Mean of the last second. Keep the device still." />
			<table className="w-full text-left">
				<thead>
					<tr>
						<th aria-label="Quantity" />
						{['Target', ...columns.map(([name]) => name)].map((name) => (
							<th key={name}>
								<Label text={name} />
							</th>
						))}
					</tr>
				</thead>
				<tbody>
					{rows.map(([label, target, value]) => (
						<tr key={label}>
							<td>
								<Label text={label} />
							</td>
							<td>
								<Label font="monospace" text={target} />
							</td>
							{columns.map(([name, check]) => (
								<td key={name}>
									<Label font="monospace" color="normal" text={value(check)} />
								</td>
							))}
						</tr>
					))}
				</tbody>
			</table>
		</Panel>
	);
}

function ChartToggle({
	label,
	hint,
	value,
	onChange,
}: {
	label: string;
	hint: string;
	value: boolean;
	onChange: (value: boolean) => void;
}) {
	const id = useId();
	return (
		<Flex direction="row" align="center" justify="between" gap="sm">
			<Flex direction="column">
				<Label id={id} text={label} />
				<SubLabel text={hint} />
			</Flex>
			<Switch
				aria-labelledby={id}
				value={value}
				onChange={onChange}
				showActiveLabelOnly
			/>
		</Flex>
	);
}

export function ChartsCard({
	showStored,
	setShowStored,
	showNew,
	setShowNew,
}: {
	showStored: boolean;
	setShowStored: (value: boolean) => void;
	showNew: boolean;
	setShowNew: (value: boolean) => void;
}) {
	return (
		<Panel title="Charts">
			<ChartToggle
				label="Show stored calibration"
				hint="Dashed lines."
				value={showStored}
				onChange={setShowStored}
			/>
			<ChartToggle
				label="Show new calibration"
				hint="Solid lines."
				value={showNew}
				onChange={setShowNew}
			/>
		</Panel>
	);
}

const STATUS: Record<
	CalibrationStatus | 'flashed',
	{ text: string; color: 'success' | 'warning' | 'error' }
> = {
	flashed: { text: 'In EEPROM', color: 'success' },
	calibrated: { text: 'Calibrated', color: 'success' },
	default: { text: 'Default (uncalibrated)', color: 'warning' },
	missing: { text: 'Missing', color: 'error' },
};

export function DeviceCard({ device }: { device: DeviceInfo }) {
	const rows: [string, ReactNode][] = [
		['Device', device.name],
		['Device ID', device.id],
		['Platform', device.platform],
		['Product', device.productName],
		['Board', `${device.boardName} ${device.boardRev}`],
		['IMU', device.imu],
		['IMU firmware', device.imuFirmware],
		['IMU extrinsics', <Label key="e" {...STATUS[device.extrinsics]} />],
		['Accelerometer', <Label key="a" {...STATUS[device.accelerometer]} />],
		['Gyroscope', <Label key="g" {...STATUS[device.gyroscope]} />],
		['Extrinsics to', device.socket],
		[
			'Translation (cm)',
			device.translationCm.map((v) => v.toFixed(2)).join(', '),
		],
		['Translation source', device.mountingSource],
	];
	return (
		<Panel title="Device and stored calibration">
			<dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1">
				{rows.map(([label, value]) => (
					<div key={label} className="contents">
						<dt>
							<Label text={label} />
						</dt>
						<dd className="break-all">
							{typeof value === 'string' ? (
								<Label color="normal" text={value} />
							) : (
								value
							)}
						</dd>
					</div>
				))}
			</dl>
			{device.calibration.rotation && (
				<MatrixView
					label="Stored IMU rotation"
					matrix={device.calibration.rotation}
				/>
			)}
		</Panel>
	);
}
