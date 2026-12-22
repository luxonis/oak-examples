import { Streams, useDaiConnection } from '@luxonis/depthai-viewer-common';
import {
	Alert,
	Badge,
	Button,
	Label,
	Progress,
	SubLabel,
	Switch,
} from '@luxonis/ui-components';
import { useEffect, useState } from 'react';
import { type Act, type CalibrationState, callService } from './api.ts';
import { Panel } from './panels.tsx';

const percent = (v: number) => `${Math.round(v * 100)}%`;

export function CaptureMain({ state }: { state: CalibrationState }) {
	const { daiConnection } = useDaiConnection();
	const [customPreview, setCustomPreview] = useState<{
		key: string;
		png?: string;
		error?: string;
	} | null>(null);
	const enabledTopics = Object.entries(state.board.cameras)
		.filter(([, cam]) => cam.enabled && cam.connected)
		.map(([socket]) => socket);

	const isScreen = state.target.mode === 'screen';
	const isCustom = state.target.presetId === 'custom';
	const { squareCm, markerCm, ...pattern } = state.target.charuco;
	const previewRequest = JSON.stringify({
		...pattern,
		squareCm: 1,
		markerCm: Number((markerCm / squareCm).toPrecision(12)),
		widthPx: 1800,
	});

	useEffect(() => {
		if (!isScreen || !isCustom) return;
		let stale = false;
		callService<{ png?: string; error?: string }>(
			daiConnection,
			'Board Preview',
			JSON.parse(previewRequest),
			(reply) => {
				if (!stale) setCustomPreview({ key: previewRequest, ...reply });
			},
		);
		return () => {
			stale = true;
		};
	}, [isScreen, isCustom, previewRequest, daiConnection]);

	const streams = (
		<Streams defaultTopics={enabledTopics} allowedTopics={enabledTopics} />
	);

	if (isScreen) {
		const preview =
			customPreview?.key === previewRequest ? customPreview : null;
		const targetSrc = isCustom
			? preview?.png
				? `data:image/png;base64,${preview.png}`
				: null
			: `targets/${state.target.presetId}.webp`;
		return (
			<div className="cam-screen-capture">
				<div className="cam-target-stage">
					{targetSrc ? (
						<img
							src={targetSrc}
							alt={`ChArUco calibration target (${state.target.presetId})`}
						/>
					) : (
						<SubLabel text={preview?.error ?? 'Rendering target...'} />
					)}
				</div>
				<div className="cam-streams-strip">{streams}</div>
			</div>
		);
	}

	return <div className="cam-capture-streams">{streams}</div>;
}

export function CaptureSide({
	state,
	act,
}: {
	state: CalibrationState;
	act: Act;
}) {
	const cap = state.capture;
	if (!cap) return null;
	const name = (socket: string) => state.board.cameras[socket]?.name ?? socket;
	const cameras = Object.entries(cap.cameras);
	const visible = cameras.filter(([, camera]) => camera.detected);
	const missing = cameras.filter(([, camera]) => !camera.detected);
	const minimum = Math.min(2, cameras.length);
	let heading = 'Next capture';
	let instruction = cap.guidance.text;

	if (cap.saving) {
		heading = `Saving set ${cap.sets + 1}…`;
		instruction = 'Keep the target and device steady until the set is saved.';
	} else if (cap.ready) {
		heading = 'Coverage complete';
		instruction = 'Process calibration when you are ready.';
	} else if (visible.length === 0) {
		heading = 'Show the target';
		instruction = state.target.boardFixed
			? 'Aim the device straight at the target. Start with the entire pattern in view.'
			: 'Hold the printed board in front of the cameras. Start with the entire pattern in view.';
	} else if (visible.length < minimum) {
		heading = 'Bring another camera into view';
		instruction = `${name(visible[0][0])} sees the target. Keep it visible there and aim so ${missing.map(([s]) => name(s)).join(' or ')} can see it too.`;
	} else if (cap.moving || cap.manualPending) {
		heading = 'Hold still';
		instruction = cap.manualPending
			? 'Capture requested. Hold this view steady until the set is saved.'
			: 'The target is visible. Hold this view steady before moving again.';
	} else if (!cap.auto) {
		heading = 'Ready for manual capture';
		instruction =
			'Press Capture now to save this view. Move or tilt for the next set.';
	}

	return (
		<>
			<Panel title="Capture">
				<div className="cam-capture-status">
					<p className="cam-capture-count">
						<b>{cap.sets}</b> {cap.sets === 1 ? 'set saved' : 'sets saved'}
					</p>
					<h3>{heading}</h3>
					<p>{instruction}</p>
				</div>
				<p className="cam-capture-visible">
					{visible.length} of {cameras.length} cameras see the target
				</p>
				<div className="cam-camera-states">
					{cameras.map(([socket, c]) => (
						<div key={socket} className="cam-camera-state">
							<div>
								<b>{name(socket)}</b> <span>{socket}</span>
							</div>
							<span className="cam-detection" data-detected={c.detected}>
								{c.detected
									? c.corners
										? `${c.corners} corners`
										: 'Target detected'
									: 'Out of view'}
							</span>
						</div>
					))}
				</div>

				<div className="flex items-center justify-between gap-2">
					<Label text="Auto capture" />
					<Switch
						aria-label="Auto capture"
						value={cap.auto}
						onChange={(value) => act('set_auto', { value })}
						showActiveLabelOnly
					/>
				</div>

				<Button
					disabled={cap.saving || cap.manualPending}
					onClick={() => act('capture')}
					variant={cap.auto ? 'outline' : 'filled'}
					intent="active"
				>
					{cap.saving
						? 'Saving…'
						: cap.manualPending
							? 'Waiting for steady view…'
							: 'Capture now'}
				</Button>
				<div className="flex gap-2">
					<Button
						variant="outline"
						intent="gray"
						disabled={cap.saving || cap.sets === 0}
						onClick={() => act('undo_set')}
					>
						Undo last
					</Button>
					<Button
						variant="outline"
						intent="gray"
						disabled={cap.saving}
						onClick={() => act('back')}
					>
						Back
					</Button>
				</div>

				{!cap.ready && cap.canProcess && (
					<Alert
						intent="warning"
						variant="light"
						description="Coverage is incomplete. Capture more views for a stronger calibration."
					/>
				)}

				<Button
					variant={cap.ready ? 'filled' : 'outline'}
					intent="active"
					disabled={!cap.canProcess || cap.saving}
					onClick={() => act('process')}
				>
					Process calibration
				</Button>

				{state.message && (
					<Alert
						intent={state.messageOk ? 'success' : 'error'}
						variant="light"
						description={state.message}
					/>
				)}
			</Panel>

			<Panel title="Coverage & angles">
				<p className="cam-section-description">
					Follow the orange cells in the previews. Green cells mark areas
					already covered.
				</p>
				<div className="flex flex-col gap-2">
					{cameras.map(([socket, c]) => (
						<div key={socket} className="cam-coverage-row">
							<span>{name(socket)}</span>
							<Progress
								aria-label={`${name(socket)} coverage`}
								value={c.coverage * 100}
								color={c.coverage >= 0.7 ? 'success' : 'primary'}
							/>
							<b>{percent(c.coverage)}</b>
						</div>
					))}
				</div>
				{cap.pairs.map((p) => (
					<button
						key={p.key}
						type="button"
						className="cam-pair-btn"
						data-active={p.key === cap.view}
						aria-pressed={p.key === cap.view}
						onClick={() =>
							act('set_view', { pair: p.key === cap.view ? null : p.key })
						}
					>
						<span
							className={`cam-dot ${p.ok ? 'cam-dot-ok' : 'cam-dot-warn'}`}
						/>
						<span className="min-w-0 flex-1">
							{name(p.a)} / {name(p.b)}
						</span>
						<b>
							{p.shared}/{p.need} sets
						</b>
					</button>
				))}
				<div className="flex flex-wrap gap-1.5">
					{Object.entries(cap.poses).map(([pose, { have, need }]) => (
						<Badge
							key={pose}
							intent={have >= need ? 'success' : 'gray'}
							variant="light"
						>
							{`${pose} ${have}/${need}`}
						</Badge>
					))}
				</div>
			</Panel>
		</>
	);
}
