import { useDaiConnection } from '@luxonis/depthai-viewer-common';
import { LogoSvg } from '@luxonis/ui-components';
import { useEffect, useState } from 'react';
import { AppShell, LoadingState } from './AppShell.tsx';
import { CaptureMain, CaptureSide } from './CaptureStep.tsx';
import {
	ProcessingMain,
	ProcessingSide,
	ResultsMain,
	ResultsSide,
} from './ResultsStep.tsx';
import { RigView } from './RigView.tsx';
import { SetupMain, SetupSide } from './SetupStep.tsx';
import {
	type Act,
	type CalibrationState,
	type View,
	callService,
} from './api.ts';
import { DeviceCard, StepBadges, ViewSwitch } from './panels.tsx';

const POLL_MS = 150;

function App() {
	const { connected, daiConnection } = useDaiConnection();
	const [state, setState] = useState<CalibrationState | null>(null);
	const [view, setView] = useState<View>('Live');
	const [showTarget, setShowTarget] = useState(false);
	const targetVisible =
		state?.target.mode === 'screen' && showTarget && view === 'Live';

	useEffect(() => {
		if (!connected) return;
		const poll = () => {
			callService<CalibrationState>(
				daiConnection,
				'Camera Calib State',
				{},
				(s) => setState(s),
			);
		};
		poll();
		const id = window.setInterval(poll, POLL_MS);
		return () => window.clearInterval(id);
	}, [connected, daiConnection]);

	const act: Act = (action, payload = {}) =>
		callService(daiConnection, 'Camera Calib Action', { action, ...payload });

	return (
		<AppShell
			title="Camera Calibration"
			fitContent
			status={
				<>
					<LogoSvg className="cam-logo" color="var(--lux-primary)" size={36} />
					{state && (
						<div className="cam-status">
							<StepBadges phase={state.phase} />
							<ViewSwitch view={view} setView={setView} />
						</div>
					)}
				</>
			}
			streams={
				<MainArea
					state={state}
					view={view}
					connected={connected}
					act={act}
					targetVisible={targetVisible}
				/>
			}
		>
			{state && (
				<>
					{state.phase === 'setup' && (
						<SetupSide
							state={state}
							act={act}
							targetVisible={targetVisible}
							onToggleTarget={() => {
								setView('Live');
								setShowTarget(!targetVisible);
							}}
						/>
					)}
					{state.phase === 'capture' && <CaptureSide state={state} act={act} />}
					{state.phase === 'processing' && (
						<ProcessingSide state={state} act={act} />
					)}
					{state.phase === 'results' && <ResultsSide state={state} act={act} />}
					<DeviceCard device={state.device} />
				</>
			)}
		</AppShell>
	);
}

function MainArea({
	state,
	view,
	connected,
	act,
	targetVisible,
}: {
	state: CalibrationState | null;
	view: View;
	connected: boolean;
	act: Act;
	targetVisible: boolean;
}) {
	if (!state) {
		return (
			<LoadingState
				title={connected ? 'Waiting for the device' : 'Connecting'}
			/>
		);
	}
	if (view === '3D view') {
		return (
			<RigView
				stored={state.device.rig}
				calibrated={state.newRig}
				flashed={state.flashed}
			/>
		);
	}
	if (state.phase === 'capture' || (state.phase === 'setup' && targetVisible)) {
		return <CaptureMain state={state} />;
	}
	if (state.phase === 'setup') return <SetupMain state={state} act={act} />;
	if (state.phase === 'processing') return <ProcessingMain state={state} />;
	return <ResultsMain state={state} />;
}

export default App;
