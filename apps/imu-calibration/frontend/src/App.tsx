import { Streams, useDaiConnection } from '@luxonis/depthai-viewer-common';
import { Card, LogoSvg, NormalText } from '@luxonis/ui-components';
import { useEffect, useRef, useState } from 'react';
import { AppShell, LoadingState } from './AppShell.tsx';
import { Chart } from './Chart.tsx';
import { RigView } from './RigView.tsx';
import {
	type CalibrationResult,
	type ImuState,
	type Sample,
	type StoredCalibration,
	type Vec3,
	applyCalibration,
	callService,
	meanVec,
} from './api.ts';
import {
	type Act,
	ChartsCard,
	DeviceCard,
	type LiveCheck,
	LiveCheckCard,
	PoseCard,
	ResultsCard,
	StepBadges,
	TargetCard,
	type View,
	ViewSwitch,
} from './panels.tsx';

const WINDOW = 250; // graph samples (10 s at 25 Hz), matches the backend buffer
const CHECK_SAMPLES = 25; // 1 s
const POLL_MS = 100;

type Calibration = StoredCalibration | CalibrationResult;

interface Calibrated {
	accel: Vec3[];
	gyro: Vec3[];
}

interface Trace extends Calibrated {
	dashed?: boolean;
}

function calibrated(rows: Sample[], cal: Calibration): Calibrated {
	return {
		accel: rows.map((r) =>
			applyCalibration(cal.rotation, cal.accelerometer, r.accel),
		),
		gyro: rows.map((r) =>
			applyCalibration(cal.rotation, cal.gyroscope, r.gyro),
		),
	};
}

function liveCheck(c: Calibrated): LiveCheck {
	return {
		gravity: meanVec(c.accel.slice(-CHECK_SAMPLES)),
		gyro: meanVec(c.gyro.slice(-CHECK_SAMPLES)),
	};
}

function App() {
	const { connected, daiConnection } = useDaiConnection();
	const [state, setState] = useState<ImuState | null>(null);
	const [rows, setRows] = useState<Sample[]>([]);
	const [showStored, setShowStored] = useState(true);
	const [showNew, setShowNew] = useState(true);
	const [view, setView] = useState<View>('Live');
	const since = useRef(0);
	const session = useRef<number | null>(null);

	useEffect(() => {
		if (!connected) return;
		const id = window.setInterval(() => {
			callService<ImuState>(
				daiConnection,
				'IMU State',
				{ since: since.current },
				(s) => {
					const restarted = s.session !== session.current;
					session.current = s.session;
					since.current = restarted ? 0 : Math.max(since.current, s.seq);
					// Replies can arrive out of order, so keep only samples newer than the buffer.
					setRows((prev) => {
						const kept = restarted ? [] : prev;
						const last = kept.at(-1)?.seq ?? 0;
						return [...kept, ...s.samples.filter((r) => r.seq > last)].slice(
							-WINDOW,
						);
					});
					setState(s);
				},
			);
		}, POLL_MS);
		return () => window.clearInterval(id);
	}, [connected, daiConnection]);

	const act: Act = (action, tagCm, target) =>
		callService(daiConnection, 'IMU Action', { action, tagCm, target });

	const stored = state && calibrated(rows, state.device.calibration);
	const preview = state?.result ? calibrated(rows, state.result) : null;
	const traces: Trace[] = [];
	if (stored && (showStored || !preview)) {
		traces.push({ ...stored, dashed: preview !== null });
	}
	if (preview && showNew) traces.push(preview);
	const step = state?.step;

	return (
		<AppShell
			title="IMU Calibration"
			fitContent
			status={
				<>
					<LogoSvg className="imu-logo" color="var(--lux-primary)" size={36} />
					{step && (
						<div className="imu-status">
							<StepBadges step={step} />
							<ViewSwitch view={view} setView={setView} />
						</div>
					)}
				</>
			}
			streams={
				<MainArea
					state={state}
					view={view}
					traces={traces}
					connected={connected}
				/>
			}
		>
			{stored && (
				<>
					{step === 'poses' && <PoseCard state={state} act={act} />}
					{step === 'motion' && (
						<div className="imu-side-camera">
							<Streams defaultTopics={['Camera']} allowedTopics={['Camera']} />
						</div>
					)}
					{step !== 'poses' && (
						<TargetCard
							key={state.motion.target}
							motion={state.motion}
							message={step === 'motion' ? state.message : ''}
							act={act}
						/>
					)}
					{step === 'results' && state.result && (
						<ResultsCard
							result={state.result}
							device={state.device}
							message={state.message}
							act={act}
						/>
					)}
					<LiveCheckCard
						stored={liveCheck(stored)}
						preview={preview && liveCheck(preview)}
						flashed={state.result?.flashed ?? false}
					/>
					{preview && (
						<ChartsCard
							showStored={showStored}
							setShowStored={setShowStored}
							showNew={showNew}
							setShowNew={setShowNew}
						/>
					)}
					<DeviceCard device={state.device} />
				</>
			)}
		</AppShell>
	);
}

function MainArea({
	state,
	view,
	traces,
	connected,
}: {
	state: ImuState | null;
	view: View;
	traces: Trace[];
	connected: boolean;
}) {
	if (!state) {
		return (
			<LoadingState
				title={connected ? 'Waiting for the device' : 'Connecting'}
			/>
		);
	}
	if (view === '3D view') {
		return <RigView rig={state.device.rig} result={state.result} />;
	}
	const camera = (
		<Streams defaultTopics={['Camera']} allowedTopics={['Camera']} />
	);
	// Show the calibration target in the main area while the live camera preview sits in the sidebar.
	if (state.step === 'motion') {
		const target = state.motion.target;
		const src =
			target === 'aprilgrid' ? 'aprilgrid_6x6.webp' : `targets/${target}.webp`;
		return (
			<div className="imu-target-stage">
				<img src={src} alt={`Calibration target (${target})`} />
			</div>
		);
	}
	return (
		<div className="imu-viewer">
			<div className="imu-camera">
				{state.step === 'poses' ? (
					<div className="imu-pose-pair">
						{camera}
						<Card
							title="Pose guide"
							variant="outline"
							intent="white"
							className="flex min-h-0 min-w-0 flex-col"
							contentClassName="flex min-h-0 flex-1 flex-col gap-2 p-3"
							headerClassName="px-4 py-2"
						>
							<NormalText text={state.pose.instruction} />
							<img
								src={`poses/${state.pose.index}.webp`}
								alt={`Pose ${state.pose.index}: ${state.pose.instruction}`}
								className="imu-pose"
							/>
						</Card>
					</div>
				) : (
					camera
				)}
			</div>
			<Charts traces={traces} />
		</div>
	);
}

function Charts({ traces }: { traces: Trace[] }) {
	const series = (key: 'accel' | 'gyro') =>
		traces.map((t) => ({ values: t[key], dashed: t.dashed }));

	return (
		<>
			<Chart
				title="Accelerometer"
				unit="m/s²"
				series={series('accel')}
				window={WINDOW}
				minSpan={1}
			/>
			<Chart
				title="Gyroscope"
				unit="rad/s"
				series={series('gyro')}
				window={WINDOW}
				minSpan={0.05}
			/>
		</>
	);
}

export default App;
