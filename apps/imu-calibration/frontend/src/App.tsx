import { Streams, useDaiConnection } from '@luxonis/depthai-viewer-common';
import { Label, Switch } from '@luxonis/ui-components';
import { useEffect, useRef, useState } from 'react';
import { AppShell, LoadingState } from './AppShell.tsx';
import { Chart, type Series } from './Chart.tsx';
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

	return (
		<AppShell
			title="IMU Calibration"
			streams={
				state ? (
					<Streams defaultTopics={['Camera']} allowedTopics={['Camera']} />
				) : (
					<LoadingState
						title={connected ? 'Waiting for the device' : 'Connecting'}
					/>
				)
			}
			below={
				stored && (
					<Charts
						rows={rows}
						stored={stored}
						preview={preview}
						magnetometer={state.device.magnetometer}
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
						<PoseCard state={state} act={act} />
					)}
					<LiveCheckCard
						stored={liveCheck(stored)}
						preview={preview && liveCheck(preview)}
						flashed={state.result?.flashed ?? false}
					/>
					<DeviceCard device={state.device} />
				</>
			)}
		</AppShell>
	);
}

function Charts({
	rows,
	stored,
	preview,
	magnetometer,
}: {
	rows: Sample[];
	stored: Calibrated;
	preview: Calibrated | null;
	magnetometer: boolean;
}) {
	const [showStored, setShowStored] = useState(true);
	const [showNew, setShowNew] = useState(true);

	const series = (key: 'accel' | 'gyro'): Series[] => {
		const out: Series[] = [];
		if (showStored || !preview) {
			out.push({ values: stored[key], dashed: preview !== null });
		}
		if (preview && showNew) out.push({ values: preview[key] });
		return out;
	};

	return (
		<>
			{preview && (
				<div className="flex flex-wrap items-center gap-x-6 gap-y-2">
					<span className="flex items-center gap-2">
						<Label id="show-stored" text="Stored calibration (dashed)" />
						<Switch
							aria-labelledby="show-stored"
							value={showStored}
							onChange={setShowStored}
							showActiveLabelOnly
						/>
					</span>
					<span className="flex items-center gap-2">
						<Label id="show-new" text="New calibration (solid)" />
						<Switch
							aria-labelledby="show-new"
							value={showNew}
							onChange={setShowNew}
							showActiveLabelOnly
						/>
					</span>
				</div>
			)}
			<div className="grid auto-rows-[220px] grid-cols-[repeat(auto-fit,minmax(220px,1fr))] gap-4">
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
					series={[{ values: rows.map((r) => r.mag) }]}
					window={WINDOW}
					minSpan={5}
					placeholder={magnetometer ? undefined : 'No magnetometer on this IMU'}
				/>
			</div>
		</>
	);
}

export default App;
