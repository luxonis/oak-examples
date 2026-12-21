import {
	Alert,
	Badge,
	Button,
	Card,
	Flex,
	Header,
	Input,
	Label,
	NormalText,
	Progress,
	SubLabel,
	Switch,
} from '@luxonis/ui-components';
import { type ReactNode, useId, useState } from 'react';
import {
	type Action,
	type CalibrationResult,
	type CalibrationStatus,
	type DeviceInfo,
	type ImuState,
	type Matrix,
	type Step,
	type Vec3,
	norm,
} from './api.ts';

export type Act = (action: Action, tagCm?: number) => void;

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

const STEPS: [Step, string][] = [
	['poses', 'Poses'],
	['motion', 'Target'],
	['results', 'Flash'],
];

export function StepBadges({ step }: { step: Step }) {
	const current = STEPS.findIndex(([key]) => key === step);
	return (
		<ol className="imu-step-badges" aria-label="Steps">
			{STEPS.map(([key, name], i) => (
				<li key={key} aria-current={i === current ? 'step' : undefined}>
					<Badge
						variant={i === current ? 'filled' : 'light'}
						intent={i < current ? 'success' : i === current ? 'active' : 'gray'}
						label={`${i + 1} ${name}`}
					/>
				</li>
			))}
		</ol>
	);
}

export function PoseCard({ state, act }: { state: ImuState; act: Act }) {
	const { pose } = state;
	return (
		<Panel title={`Pose ${pose.index} of ${pose.count}`}>
			<SubLabel text="Six still poses calibrate the accelerometer scale and bias and the gyroscope bias." />
			<Progress
				aria-label="Poses captured"
				value={((pose.index - 1) / pose.count) * 100}
			/>
			<NormalText text={pose.instruction} />
			{pose.capturing ? (
				<div className="flex flex-col gap-1">
					<Label
						color="success"
						text={`Capturing ${Math.round(pose.progress * 100)}%, hold still.`}
					/>
					<Progress
						aria-label="Capture progress"
						value={pose.progress * 100}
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
							color={pose.orientationError ? 'warning' : 'success'}
							text={pose.orientationError ?? 'Orientation matches the guide.'}
						/>
					)}
				</div>
			)}
			<div className="flex gap-2">
				<Button
					className="flex-1"
					onClick={() => act('capture')}
					disabled={pose.capturing || !state.imuReady}
				>
					{pose.problems.length ? 'Start again' : 'Capture'}
				</Button>
				<Button
					className="flex-1"
					variant="outline"
					intent="gray"
					onClick={() => act('back')}
					disabled={pose.capturing || pose.index === 1}
				>
					Back
				</Button>
			</div>
			{pose.problems.map((p) => (
				<Alert key={p} intent="error" variant="light" description={p} />
			))}
			{state.message && (
				<Alert intent="error" variant="light" description={state.message} />
			)}
		</Panel>
	);
}

/** Seconds into the recording at which each instruction ends. */
const MOVES: [number, string, string][] = [
	[2, 'Hold still', '2 s'],
	[
		62,
		'Tilt around all axes and shift in all directions, target in view',
		'1 min',
	],
	[64, 'Hold still', '2 s'],
	[Number.POSITIVE_INFINITY, 'Press Stop', ''],
];
const TAG_KEY = 'imu-calibration-tag-cm';

const clock = (seconds: number) =>
	`${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, '0')}`;

export function TargetCard({ state, act }: { state: ImuState; act: Act }) {
	const { motion } = state;
	const [tag, setTag] = useState(
		() => localStorage.getItem(TAG_KEY) ?? String(motion.tagCm ?? ''),
	);
	const tagCm = Number(tag);
	const tagValid = tagCm > 0;
	const busy = motion.recording || motion.solving;
	const now = MOVES.findIndex(([until]) => motion.seconds < until);
	const changeTag = (value: string) => {
		setTag(value);
		localStorage.setItem(TAG_KEY, value);
	};
	return (
		<Panel title="Target recording">
			<SubLabel
				text={`The ${motion.socket} camera films the target while you move the device. This measures the IMU rotation and position, also for a camera mounted at an angle.`}
			/>
			<div className="flex flex-col gap-1">
				<Label text="Target tag size" />
				<div className="flex gap-2">
					<div className="imu-unit flex-1">
						<Input
							type="number"
							min="0.1"
							step="any"
							inputMode="decimal"
							aria-label="Tag size in centimetres"
							value={tag}
							disabled={busy}
							onChange={(e) => changeTag(e.target.value)}
						/>
						<SubLabel text="cm" />
					</div>
					<Button
						variant="outline"
						intent="gray"
						onClick={() => window.open('target.html', '_blank')}
					>
						Open target
					</Button>
				</div>
				<SubLabel text="Show the target full screen (F11) on a flat monitor and measure the outer edge of one black tag. Do not resize the window afterwards." />
			</div>
			{!motion.recorded && !motion.solving && (
				<Label
					color={motion.tagsSeen ? 'success' : 'warning'}
					text={
						motion.tagsSeen
							? `Target in view: ${motion.tagsSeen} of 36 tags.`
							: 'Target not in view.'
					}
				/>
			)}
			{motion.recording ? (
				<>
					<div className="flex items-center gap-4">
						<Button
							className="flex-1"
							intent="error"
							onClick={() => act('stop')}
						>
							Stop
						</Button>
						<Header text={clock(motion.seconds)} />
					</div>
					<ol className="imu-moves">
						{MOVES.map(([, text, time], i) => (
							<li key={text} aria-current={i === now ? 'step' : undefined}>
								<Badge
									intent={i < now ? 'success' : i === now ? 'active' : 'gray'}
									variant={i === now ? 'filled' : 'light'}
									label={i + 1}
								/>
								<Label color={i === now ? 'normal' : undefined} text={text} />
								<SubLabel text={time} />
							</li>
						))}
					</ol>
					<SubLabel text={`${motion.images} images with the target.`} />
				</>
			) : motion.solving ? (
				<div className="flex flex-col gap-1">
					<Label text="Calibrating..." />
					<Progress
						aria-label="Calibration progress"
						value={motion.solveProgress * 100}
					/>
				</div>
			) : motion.recorded ? (
				<div className="flex gap-2">
					<Button
						className="flex-1"
						disabled={!tagValid}
						onClick={() => act('calibrate', tagCm)}
					>
						Calibrate again
					</Button>
					<Button
						className="flex-1"
						variant="outline"
						intent="gray"
						onClick={() => act('record')}
					>
						Record again
					</Button>
				</div>
			) : (
				<Button disabled={!tagValid} onClick={() => act('start', tagCm)}>
					Start recording
				</Button>
			)}
			{state.message && (
				<Alert intent="error" variant="light" description={state.message} />
			)}
		</Panel>
	);
}

function Stat({
	value,
	label,
	color,
}: { value: string; label: string; color?: 'success' | 'warning' | 'error' }) {
	return (
		<div className="flex flex-col">
			<Header text={value} color={color ?? 'normal'} />
			<SubLabel text={label} />
		</div>
	);
}

const quality = (value: number, good: number, fair: number) =>
	value <= good ? 'success' : value <= fair ? 'warning' : 'error';
const cm = (v: number[]) => v.map((x) => x.toFixed(1)).join(', ');

export function ResultsCard({
	result,
	device,
	message,
	act,
}: {
	result: CalibrationResult;
	device: DeviceInfo;
	message: string;
	act: Act;
}) {
	const flash = () => {
		if (window.confirm(`Flash the new IMU calibration to ${device.name}?`)) {
			act('flash');
		}
	};
	return (
		<Panel title="Result">
			<div className="imu-stats">
				<Stat
					value={`${cm(result.translationCm)} cm`}
					label={`IMU position in ${result.socket}${
						result.designTranslationCm
							? `, design ${cm(result.designTranslationCm)}`
							: ''
					}`}
				/>
				<Stat
					value={`${result.reprojectionPx.toFixed(2)} px`}
					label="Target error"
					color={quality(result.reprojectionPx, 0.5, 1)}
				/>
				<Stat
					value={`${result.timeShiftMs.toFixed(1)} ms`}
					label="Time shift"
				/>
				{result.designAngleDeg !== null && (
					<Stat
						value={`${result.designAngleDeg.toFixed(1)}°`}
						label="Rotation from design"
					/>
				)}
				<Stat
					value={`${result.accelFitError.toFixed(3)} m/s²`}
					label="Accelerometer fit"
					color={quality(result.accelFitError, 0.02, 0.05)}
				/>
				<Stat value={String(result.images)} label="Images" />
			</div>
			{result.problems.map((p) => (
				<Alert key={p} intent="error" variant="light" description={p} />
			))}
			{result.warnings.map((w) => (
				<Alert key={w} intent="warning" variant="light" description={w} />
			))}
			{!result.problems.length && !result.flashed && (
				<Alert
					intent="success"
					variant="light"
					description={`Tilt the device to any angle: the new |g| should stay at ${GRAVITY.toFixed(2)} m/s².`}
				/>
			)}
			<MatrixView
				label={`IMU → ${result.socket} rotation`}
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
					Start over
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
