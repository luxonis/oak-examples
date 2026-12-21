import {
	Accordion,
	AccordionContent,
	AccordionItem,
	AccordionTrigger,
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
	Select,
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

export type Act = (action: Action, tagCm?: number, target?: string) => void;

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
						intent={i <= current ? 'active' : 'gray'}
						label={name}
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
const SIZE_KEY = 'imu-calibration-size-cm-';

/** "charuco_24inch_13x7" -> "ChArUco 13x7, 24 inch monitor" */
function targetName(target: string) {
	if (target === 'aprilgrid') return 'AprilGrid 6x6, monitor';
	const [, size, squares] =
		target.match(/^charuco_(?:(\d+)inch_)?(\w+)$/) ?? [];
	return `ChArUco ${squares}, ${size ? `${size} inch monitor` : 'printed'}`;
}

const clock = (seconds: number) =>
	`${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, '0')}`;

export function TargetCard({
	motion,
	message,
	act,
}: { motion: ImuState['motion']; message: string; act: Act }) {
	const targetId = useId();
	const [tag, setTag] = useState(
		() =>
			localStorage.getItem(SIZE_KEY + motion.target) ??
			String(motion.tagCm ?? ''),
	);
	const tagCm = Number(tag);
	const charuco = motion.target !== 'aprilgrid';
	const tagValid = tagCm > 0;
	// solving comes before recorded: a recording is being solved once it has stopped.
	const phase = motion.recording
		? 'recording'
		: motion.solving
			? 'solving'
			: motion.recorded
				? 'recorded'
				: 'idle';
	const now = MOVES.findIndex(([until]) => motion.seconds < until);
	const changeTag = (value: string) => {
		setTag(value);
		localStorage.setItem(SIZE_KEY + motion.target, value);
	};
	return (
		<Panel title="Target">
			<div className="flex flex-col gap-1">
				<label htmlFor={targetId}>
					<Label text="Target" />
				</label>
				<Select
					id={targetId}
					items={motion.targets.map((value) => ({
						value,
						component: targetName(value),
					}))}
					value={motion.target}
					disabled={phase !== 'idle'}
					onChange={(target) => act('target', undefined, target)}
				/>
			</div>
			<div className="flex flex-col gap-1">
				<Label text={charuco ? 'Square size' : 'Target tag size'} />
				<div className="imu-pair">
					<div className="imu-unit">
						<Input
							type="number"
							min="0.1"
							step="any"
							inputMode="decimal"
							aria-label={`${charuco ? 'Square' : 'Tag'} size in centimetres`}
							value={tag}
							disabled={phase === 'recording' || phase === 'solving'}
							onChange={(e) => changeTag(e.target.value)}
						/>
						<SubLabel text="cm" />
					</div>
					<Button
						variant="outline"
						intent="active"
						onClick={() =>
							window.open(`target.html?board=${motion.target}`, '_blank')
						}
					>
						Open target
					</Button>
				</div>
				<SubLabel
					text={
						charuco
							? 'Print it, or show it full screen (F11) on a flat monitor. Measure the edge of one chessboard square.'
							: 'Full screen (F11) on a flat monitor. Measure the outer edge of one black tag.'
					}
				/>
			</div>
			<div className="flex flex-col gap-1">
				<Label text="Camera" />
				<div className="imu-pair">
					<Input aria-label="Camera" value={motion.socket} readOnly disabled />
					{phase === 'recording' ? (
						<Button intent="error" onClick={() => act('stop')}>
							Stop
						</Button>
					) : phase === 'idle' ? (
						<Button disabled={!tagValid} onClick={() => act('start', tagCm)}>
							Start
						</Button>
					) : (
						<Button
							variant="outline"
							intent="active"
							disabled={phase === 'solving'}
							onClick={() => act('record')}
						>
							Record again
						</Button>
					)}
				</div>
			</div>
			{phase === 'recording' && (
				<>
					<div className="flex items-center gap-2">
						<span className="imu-dot" aria-hidden />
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
				</>
			)}
			{(phase === 'idle' || phase === 'recording') && (
				<Label
					color={motion.cornersSeen ? 'success' : 'warning'}
					text={
						!motion.cornersSeen
							? 'Target not in view.'
							: phase === 'recording'
								? `Target in view: ${motion.cornersSeen} corners, ${motion.images} images recorded.`
								: `Target in view: ${motion.cornersSeen} corners.`
					}
				/>
			)}
			{phase === 'solving' && (
				<div className="flex flex-col gap-1">
					<Label text="Calibrating..." />
					<Progress
						aria-label="Calibration progress"
						value={motion.solveProgress * 100}
					/>
				</div>
			)}
			{phase === 'recorded' && (
				<>
					<Alert
						intent="success"
						variant="light"
						description={`${motion.socket}, ${clock(motion.seconds)}, ${motion.images} images with the target`}
					/>
					<Button
						variant="outline"
						intent="active"
						disabled={!tagValid}
						onClick={() => act('calibrate', tagCm)}
					>
						Calibrate again
					</Button>
				</>
			)}
			{message && (
				<Alert intent="error" variant="light" description={message} />
			)}
		</Panel>
	);
}

/** Camera (or the pose photo) with the charts, or the 3D view of the stored calibration. */
export type View = 'Live' | '3D view';

export function ViewSwitch({
	view,
	setView,
}: { view: View; setView: (view: View) => void }) {
	return (
		<fieldset className="imu-view">
			<legend className="sr-only">View</legend>
			{(['Live', '3D view'] as const).map((name) => (
				<Button
					key={name}
					size="sm"
					variant={view === name ? 'filled' : 'outline'}
					intent={view === name ? 'active' : 'gray'}
					aria-pressed={view === name}
					onClick={() => setView(name)}
				>
					{name}
				</Button>
			))}
		</fieldset>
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
		<Panel title="Flash">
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
			<Button
				onClick={flash}
				disabled={result.flashed || result.problems.length > 0}
			>
				Flash
			</Button>
			{message && (
				<Alert
					intent={result.flashed ? 'success' : 'error'}
					variant="light"
					bodyClassName="break-all"
					description={message}
				/>
			)}
			{!result.problems.length && !result.flashed && (
				<SubLabel
					text={`Check before flashing: tilt the device to any angle, the new |g| should stay at ${GRAVITY.toFixed(2)} m/s².`}
				/>
			)}
			<Accordion type="single" collapsible>
				<AccordionItem value="details">
					<AccordionTrigger>
						<Label text="Values to flash" />
					</AccordionTrigger>
					<AccordionContent className="flex flex-col gap-3">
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
					</AccordionContent>
				</AccordionItem>
			</Accordion>
			<Button variant="outline" intent="gray" onClick={() => act('redo')}>
				Start over
			</Button>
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
