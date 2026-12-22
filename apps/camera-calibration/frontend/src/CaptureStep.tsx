import { Streams, useDaiConnection } from '@luxonis/depthai-viewer-common';
import {
	Alert,
	Badge,
	Button,
	Label,
	NormalText,
	Progress,
	SubHeader,
	SubLabel,
	Switch,
} from '@luxonis/ui-components';
import { useEffect, useState } from 'react';
import {
	type Act,
	type CalibrationState,
	type PoseBucket,
	callService,
} from './api.ts';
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
	const detected = cameras.filter(([, camera]) => camera.detected).length;

	return (
		<>
			<Panel title="Capture Guidance">
				<SubLabel
					text={
						state.target.boardFixed
							? 'Keep the target fixed and move the device. Start straight on, with the whole pattern visible in the previews.'
							: 'Keep the device fixed and move the printed board. Start straight on, with the whole pattern visible in the previews.'
					}
				/>
				<SubHeader text={cap.guidance.text} />
				<SubLabel
					text={`Target detected in ${detected} of ${cameras.length} cameras. Follow the orange guides to cover new areas, and vary the tilt between captures.`}
				/>

				<div className="flex flex-col gap-2">
					<Label text="Camera coverage" />
					{cameras.map(([socket, c]) => (
						<div key={socket} className="flex items-center gap-2">
							<span
								className={`cam-dot ${c.detected ? 'cam-dot-ok' : 'cam-dot-muted'}`}
								title={c.detected ? 'Target detected' : 'Target not detected'}
							/>
							<div className="w-16 shrink-0">
								<SubLabel text={name(socket)} />
							</div>
							<div className="min-w-0 flex-1">
								<Progress
									aria-label={`${name(socket)} coverage`}
									value={c.coverage * 100}
									color={c.coverage >= 0.7 ? 'success' : 'primary'}
								/>
							</div>
							<SubLabel font="monospace" text={percent(c.coverage)} />
						</div>
					))}
				</div>

				{cap.pairs.length > 0 && (
					<div className="flex flex-col gap-1">
						<Label text="Camera pairs (click to inspect)" />
						{cap.pairs.map((p) => (
							<button
								key={p.key}
								type="button"
								className="cam-pair-btn"
								data-active={p.key === cap.view}
								onClick={() =>
									act('set_view', {
										pair: p.key === cap.view ? null : p.key,
									})
								}
							>
								<span
									className={`cam-dot ${p.ok ? 'cam-dot-ok' : 'cam-dot-warn'}`}
								/>
								<span className="min-w-0 flex-1">
									<NormalText text={`${name(p.a)} <-> ${name(p.b)}`} />
								</span>
								<SubLabel
									font="monospace"
									text={`${Math.min(p.shared, p.need)}/${p.need} (${percent(Math.min(p.coverageA, p.coverageB))})`}
								/>
							</button>
						))}
					</div>
				)}

				<div className="flex flex-col gap-1.5">
					<Label text="Board angles" />
					<div className="flex flex-wrap gap-1.5">
						{(
							Object.entries(cap.poses) as [
								PoseBucket,
								{ have: number; need: number },
							][]
						).map(([pose, { have, need }]) => (
							<Badge
								key={pose}
								intent={have >= need ? 'success' : 'gray'}
								variant="light"
							>
								{`${pose} ${have}/${need}`}
							</Badge>
						))}
					</div>
				</div>
			</Panel>

			<Panel title="Capture Controls">
				<SubLabel
					text={
						cap.auto
							? 'Auto capture saves a set when the view is steady and adds coverage.'
							: 'Press Capture now, then hold still until the captured set count increases.'
					}
				/>
				<div className="flex items-center justify-between gap-2">
					<Label text={`Captured sets: ${cap.sets}`} />
					<div className="flex items-center gap-2">
						<SubLabel text="Auto capture" />
						<Switch
							value={cap.auto}
							onChange={(value) => act('set_auto', { value })}
							showActiveLabelOnly
						/>
					</div>
				</div>

				<div className="flex gap-2">
					<Button
						className="flex-1"
						variant="outline"
						intent="active"
						disabled={cap.saving || cap.manualPending}
						onClick={() => act('capture')}
					>
						{cap.saving
							? 'Saving…'
							: cap.manualPending
								? 'Waiting for steady view…'
								: 'Capture now'}
					</Button>
					<Button
						variant="outline"
						intent="gray"
						disabled={cap.saving || cap.sets === 0}
						onClick={() => act('undo_set')}
					>
						Undo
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
						description="Coverage is still incomplete. Processing now can yield a weaker calibration."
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

				{state.datasetPath && (
					<SubLabel
						font="monospace"
						text={`Saving full-res dataset to ${state.datasetPath}`}
					/>
				)}

				{state.message && (
					<Alert
						intent={state.messageOk ? 'success' : 'error'}
						variant="light"
						description={state.message}
					/>
				)}
			</Panel>
		</>
	);
}
