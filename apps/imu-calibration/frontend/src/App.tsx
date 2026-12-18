import { Streams, useDaiConnection } from '@luxonis/depthai-viewer-common';
import { Card } from '@luxonis/ui-components';
import { useEffect, useRef, useState } from 'react';
import { AppShell, LoadingState, Steps } from './AppShell.tsx';
import { Chart } from './Chart.tsx';
import {
	type Action,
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
	ChartsCard,
	DeviceCard,
	type LiveCheck,
	LiveCheckCard,
	PoseCard,
	ResultsCard,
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

	const act = (action: Action) =>
		callService(daiConnection, 'IMU Action', { action });

	const stored = state && calibrated(rows, state.device.calibration);
	const preview = state?.result ? calibrated(rows, state.result) : null;
	const traces: Trace[] = [];
	if (stored && (showStored || !preview)) {
		traces.push({ ...stored, dashed: preview !== null });
	}
	if (preview && showNew) traces.push(preview);

	return (
		<AppShell
			title="IMU Calibration"
			fitContent
			streams={
				stored ? (
					<div className="imu-viewer">
						<div className="imu-camera">
							<Streams defaultTopics={['Camera']} allowedTopics={['Camera']} />
						</div>
						<Charts
							traces={traces}
							mag={rows.map((r) => r.mag)}
							magnetometer={state.device.magnetometer}
						/>
					</div>
				) : (
					<LoadingState
						title={connected ? 'Waiting for the device' : 'Connecting'}
					/>
				)
			}
		>
			{stored && (
				<>
					{state.result ? (
						<ResultsCard
							result={state.result}
							device={state.device}
							message={state.message}
							act={act}
						/>
					) : (
						<>
							<Card title="How to use" variant="outline" intent="white">
								<Steps
									items={[
										'Match the photo, above all in pose 1.',
										'Press Capture and hold the device still.',
										'After pose 6, review the results and flash.',
									]}
								/>
							</Card>
							<PoseCard state={state} act={act} />
						</>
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

function Charts({
	traces,
	mag,
	magnetometer,
}: {
	traces: Trace[];
	mag: Vec3[];
	magnetometer: boolean;
}) {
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
			<Chart
				title="Magnetometer"
				unit="µT"
				series={[{ values: mag }]}
				window={WINDOW}
				minSpan={5}
				placeholder={magnetometer ? undefined : 'No magnetometer on this IMU'}
			/>
		</>
	);
}

export default App;
