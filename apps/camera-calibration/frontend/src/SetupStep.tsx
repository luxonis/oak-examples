import { Streams, useDaiConnection } from '@luxonis/depthai-viewer-common';
import {
	Accordion,
	AccordionContent,
	AccordionItem,
	AccordionTrigger,
	Alert,
	Badge,
	Button,
	Card,
	Input,
	Label,
	Select,
	SubLabel,
	Switch,
} from '@luxonis/ui-components';
import { useEffect, useState } from 'react';
import {
	type Act,
	type AfCameraState,
	type BoardCamera,
	type BoardConfig,
	type CalibMode,
	type CalibrationState,
	type TargetConfig,
	type TargetMode,
	callService,
} from './api.ts';
import { Field, Panel } from './panels.tsx';

const SIZE_KEY = 'camera-calibration-square-cm-';
const NONE_LINK = '__none__';

const MODELS = ['perspective', 'fisheye'].map((value) => ({
	value,
	component: value,
}));

const CALIB_MODES: { value: CalibMode; component: string }[] = [
	{ value: 'full', component: 'Full (intrinsics + extrinsics)' },
	{ value: 'extrinsics_only', component: 'Extrinsics only (reuse intrinsics)' },
];

const TARGET_MODES: { value: TargetMode; component: string }[] = [
	{ value: 'screen', component: 'Laptop / monitor screen' },
	{ value: 'printed', component: 'Printed / external board' },
];

export function SetupMain({
	state,
	act,
}: {
	state: CalibrationState;
	act: Act;
}) {
	const [expanded, setExpanded] = useState(false);
	const enabledTopics = Object.entries(state.board.cameras)
		.filter(([, cam]) => cam.enabled && cam.connected)
		.map(([socket]) => socket);

	return (
		<div className="cam-setup-main" data-expanded={expanded}>
			{!expanded && enabledTopics.length > 0 && (
				<div className="cam-setup-streams">
					<Streams
						defaultTopics={enabledTopics}
						allowedTopics={enabledTopics}
					/>
				</div>
			)}
			<div className="cam-setup-board">
				<Card
					title="Cameras & Board Geometry"
					actions={
						<Button
							size="sm"
							variant="outline"
							intent="active"
							aria-pressed={expanded}
							onClick={() => setExpanded(!expanded)}
						>
							{expanded ? 'Show previews' : 'Expand configuration'}
						</Button>
					}
					headerClassName="cam-board-header"
					variant="outline"
					intent="white"
					contentClassName="flex flex-col gap-3"
				>
					<SubLabel text="Use the detected geometry for a stock OAK. For a custom rig, enable the cameras you want to calibrate, link cameras with overlapping views, and leave one camera as None (root). Use the rig’s specifications for field of view and offsets." />
					<BoardCameras
						key={`${state.board.name}-${state.boardSource}`}
						board={state.board}
						af={state.af}
						mode={state.mode}
						act={act}
					/>
				</Card>
			</div>
		</div>
	);
}

function afBadge(af?: AfCameraState): {
	intent: 'success' | 'warning' | 'gray';
	text: string;
} {
	if (!af) return { intent: 'gray', text: 'Idle' };
	if (af.status === 'measuring') {
		return {
			intent: 'warning',
			text: `Focusing (${af.livePosition ?? '-'})`,
		};
	}
	if (af.status === 'locked') {
		return {
			intent: 'success',
			text: `Locked ${af.lockedPosition ?? af.livePosition ?? ''}`,
		};
	}
	return {
		intent: 'gray',
		text: af.livePosition !== null ? `Live ${af.livePosition}` : 'Idle',
	};
}

function BoardCameras({
	board,
	af,
	mode,
	act,
}: {
	board: BoardConfig;
	af: Record<string, AfCameraState>;
	mode: CalibMode;
	act: Act;
}) {
	const edit = (socket: string, patch: Partial<BoardCamera>) =>
		act('set_board', {
			board: {
				...board,
				cameras: {
					...board.cameras,
					[socket]: { ...board.cameras[socket], ...patch },
				},
			},
		});

	const sockets = Object.keys(board.cameras);
	const num = (value: string, apply: (v: number) => void) => {
		const n = Number(value);
		if (value !== '' && Number.isFinite(n)) apply(n);
	};

	return (
		<div className="cam-camera-configs">
			{sockets.map((socket) => {
				const cam = board.cameras[socket];
				const ext = cam.extrinsics;
				const linkItems = [
					{ value: NONE_LINK, component: 'None (root)' },
					...sockets
						.filter((s) => s !== socket)
						.map((s) => ({ value: s, component: s })),
				];
				const setLink = (val: string) => {
					if (val === NONE_LINK) {
						const { extrinsics: _removed, ...rest } = cam;
						act('set_board', {
							board: {
								...board,
								cameras: { ...board.cameras, [socket]: rest },
							},
						});
					} else {
						edit(socket, {
							extrinsics: {
								to_cam: val,
								specTranslation: ext?.specTranslation ?? {
									x: 0,
									y: 0,
									z: 0,
								},
								rotation: ext?.rotation ?? { r: 0, p: 0, y: 0 },
							},
						});
					}
				};
				const setSpec = (axis: 'x' | 'y' | 'z', v: number) =>
					ext &&
					edit(socket, {
						extrinsics: {
							...ext,
							specTranslation: { ...ext.specTranslation, [axis]: v },
						},
					});
				const afInfo = afBadge(af[socket]);
				const stored = cam.storedIntrinsics;

				return (
					<section
						key={socket}
						className="cam-camera-config"
						aria-label={socket}
					>
						<div className="flex flex-wrap items-center justify-between gap-2">
							<div className="flex flex-col">
								<Label text={socket} />
								<SubLabel
									text={
										cam.connected
											? `${cam.sensorName} ${cam.size[0]}×${cam.size[1]}`
											: 'Not connected'
									}
								/>
							</div>
							<Switch
								aria-label={`Calibrate ${socket}`}
								value={cam.enabled}
								disabled={!cam.connected}
								onChange={(enabled) => edit(socket, { enabled })}
								showActiveLabelOnly
							/>
						</div>
						<div className="cam-board-fields">
							<Field label="Camera name">
								<Input
									aria-label={`Name for ${socket}`}
									defaultValue={cam.name}
									onBlur={(e) => edit(socket, { name: e.target.value })}
								/>
							</Field>
							<Field label="Lens model">
								<Select
									items={MODELS}
									value={cam.model}
									onChange={(m) =>
										edit(socket, { model: m as BoardCamera['model'] })
									}
								/>
							</Field>
							<Field label="Link to">
								<Select
									items={linkItems}
									value={ext?.to_cam ?? NONE_LINK}
									onChange={setLink}
								/>
							</Field>
							<Field label="Horizontal field of view (°)">
								<Input
									type="number"
									step="0.5"
									defaultValue={cam.hfov}
									onBlur={(e) =>
										num(e.target.value, (hfov) => edit(socket, { hfov }))
									}
								/>
							</Field>
							{ext &&
								(['x', 'y', 'z'] as const).map((axis) => (
									<Field key={axis} label={`Spec offset ${axis} (cm)`}>
										<Input
											key={ext.to_cam}
											type="number"
											step="0.1"
											defaultValue={ext.specTranslation[axis]}
											onBlur={(e) =>
												num(e.target.value, (v) => setSpec(axis, v))
											}
										/>
									</Field>
								))}
							{cam.hasAutofocus && cam.connected && (
								<Field label="Lens position (0–255)">
									<Input
										key={cam.lensPosition}
										type="number"
										min={0}
										max={255}
										defaultValue={cam.lensPosition}
										onBlur={(e) =>
											num(e.target.value, (lensPosition) =>
												act('lock_af', { socket, lensPosition }),
											)
										}
									/>
								</Field>
							)}
						</div>
						<div className="flex flex-wrap items-center gap-2">
							<SubLabel text="Stored intrinsics" />
							<Badge
								intent={
									mode === 'extrinsics_only'
										? stored.available
											? 'success'
											: 'error'
										: 'gray'
								}
								variant="light"
							>
								{stored.available
									? `${stored.source} (${stored.width}×${stored.height})`
									: 'Missing'}
							</Badge>
							{cam.hasAutofocus && cam.connected && (
								<>
									<SubLabel text="Autofocus" />
									<Badge intent={afInfo.intent} variant="light">
										{afInfo.text}
									</Badge>
									<Button
										size="sm"
										variant="outline"
										intent="active"
										disabled={af[socket]?.status === 'measuring'}
										onClick={() => act('measure_af', { socket })}
									>
										{af[socket]?.status === 'measuring'
											? 'Settling focus…'
											: 'Measure & lock focus'}
									</Button>
								</>
							)}
						</div>
					</section>
				);
			})}
		</div>
	);
}

export function SetupSide({
	state,
	act,
	targetVisible,
	onToggleTarget,
}: {
	state: CalibrationState;
	act: Act;
	targetVisible: boolean;
	onToggleTarget: () => void;
}) {
	const { board, boardProblems } = state;
	const boardItems = state.boardNames.map((value) => ({
		value,
		component: value,
	}));
	const enabledAf = Object.entries(board.cameras).filter(
		([, c]) => c.enabled && c.connected && c.hasAutofocus,
	);
	const anyMeasuring = enabledAf.some(
		([s]) => state.af[s]?.status === 'measuring',
	);

	return (
		<>
			<Panel title="Board & Mode">
				<SubLabel text="Start by checking the board config and the connected sockets. If the names or geometry differ from your rig, choose its board config or edit Cameras & Board Geometry." />
				<Field label={`Board config (${state.boardSource})`}>
					<Select
						items={boardItems}
						value={board.name || undefined}
						placeholder="Pick a board config"
						onChange={(name) => act('select_board', { name })}
					/>
				</Field>
				<Field label="Calibration mode">
					<Select
						items={CALIB_MODES}
						value={state.mode}
						onChange={(mode) => act('set_mode', { mode })}
					/>
				</Field>
				{state.mode === 'full' && (
					<SubLabel text="Use Full to measure lens parameters and camera positions. Use Extrinsics only when the cameras already have valid stored intrinsics." />
				)}
				{state.mode === 'extrinsics_only' && (
					<SubLabel text="Reuses stored CBA or device EEPROM intrinsics and calibrates camera extrinsics only. Recommended for FFC modules with pre-calibrated intrinsics." />
				)}
				{enabledAf.length > 0 && (
					<div className="flex flex-col gap-2">
						<SubLabel text="Autofocus check: aim the camera at the target at working distance, wait for focus to settle, and lock it before capture." />
						<Button
							variant="outline"
							intent="active"
							disabled={anyMeasuring}
							onClick={() => act('measure_af')}
						>
							{anyMeasuring
								? 'Waiting for autofocus to settle...'
								: 'Measure & lock all AF cameras'}
						</Button>
					</div>
				)}
				{boardProblems.map((p) => (
					<Alert key={p} intent="error" variant="light" description={p} />
				))}
			</Panel>

			<TargetSetupCard
				key={`${state.session}-${state.target.mode}-${state.target.presetId}`}
				state={state}
				act={act}
				targetVisible={targetVisible}
				onToggleTarget={onToggleTarget}
			/>

			{state.datasets.length > 0 && (
				<Card
					variant="outline"
					intent="white"
					contentClassName="flex flex-col gap-2"
				>
					<Accordion type="single" collapsible>
						<AccordionItem value="datasets">
							<AccordionTrigger>
								<Label text={`Saved datasets (${state.datasets.length})`} />
							</AccordionTrigger>
							<AccordionContent>
								<div className="flex flex-col gap-2 pt-2">
									<SubLabel text="Reprocess a previously captured local dataset for debugging." />
									{state.datasets.map((d) => (
										<div
											key={d.path}
											className="flex items-center justify-between gap-2 rounded-md border border-border px-2 py-1.5"
										>
											<div className="flex min-w-0 flex-col">
												<Label text={d.name} />
												<SubLabel
													text={`${d.sets} sets, ${d.boardName || 'unknown board'}`}
												/>
											</div>
											<Button
												size="sm"
												variant="outline"
												intent="gray"
												onClick={() =>
													act('process_saved', {
														path: d.path,
														useCurrentTarget: false,
													})
												}
											>
												Reprocess
											</Button>
										</div>
									))}
								</div>
							</AccordionContent>
						</AccordionItem>
					</Accordion>
				</Card>
			)}
		</>
	);
}

function TargetSetupCard({
	state,
	act,
	targetVisible,
	onToggleTarget,
}: {
	state: CalibrationState;
	act: Act;
	targetVisible: boolean;
	onToggleTarget: () => void;
}) {
	const { daiConnection } = useDaiConnection();
	const t = state.target;
	const isScreen = t.mode === 'screen';
	const gridSize = `${t.charuco.squaresX}x${t.charuco.squaresY}`;
	const [measurement, setMeasurement] = useState({ gridSize, value: '' });
	const screenSquareSize =
		measurement.gridSize === gridSize ? measurement.value : '';
	const markerScale = isScreen ? t.charuco.squareCm / 100 : 1;
	const markerSize = isScreen
		? Number((t.charuco.markerCm / markerScale).toFixed(2))
		: t.charuco.markerCm;
	const [previewPng, setPreviewPng] = useState<string | null>(null);
	const [previewErr, setPreviewErr] = useState<string | null>(null);

	const modePresets = state.presets.filter((p) => p.kind === t.mode);
	const presetItems = [
		...modePresets.map((p) => ({ value: p.id, component: p.label })),
		{ value: 'custom', component: 'Custom ChArUco board' },
	];

	const updateTarget = (next: TargetConfig) => {
		act('set_target', { target: next });
	};

	const switchMode = (mode: TargetMode) => {
		const first = state.presets.find((p) => p.kind === mode);
		if (first) {
			const remembered = Number(localStorage.getItem(SIZE_KEY + first.id));
			const sq =
				Number.isFinite(remembered) && remembered > 0
					? remembered
					: first.defaultSquareCm;
			updateTarget({
				mode,
				presetId: first.id,
				boardFixed: mode === 'screen',
				charuco: {
					squaresX: first.squaresX,
					squaresY: first.squaresY,
					squareCm: sq,
					markerCm: Number((sq * 0.75).toFixed(4)),
					dictionary: first.dictionary,
					legacyPattern: first.legacyPattern,
				},
			});
		} else {
			updateTarget({
				...t,
				mode,
				boardFixed: mode === 'screen' ? true : t.boardFixed,
			});
		}
	};

	const selectPreset = (presetId: string) => {
		if (presetId === 'custom') {
			updateTarget({ ...t, presetId: 'custom' });
			return;
		}
		const p = state.presets.find((x) => x.id === presetId);
		if (!p) return;
		const remembered = Number(localStorage.getItem(SIZE_KEY + p.id));
		const sq =
			Number.isFinite(remembered) && remembered > 0
				? remembered
				: p.defaultSquareCm;
		updateTarget({
			...t,
			presetId: p.id,
			charuco: {
				squaresX: p.squaresX,
				squaresY: p.squaresY,
				squareCm: sq,
				markerCm: Number((sq * 0.75).toFixed(4)),
				dictionary: p.dictionary,
				legacyPattern: p.legacyPattern,
			},
		});
	};

	const isCustom = t.presetId === 'custom';
	const specKey = JSON.stringify(t.charuco);

	// Render a preview for printed boards.
	// biome-ignore lint/correctness/useExhaustiveDependencies: specKey serializes t.charuco
	useEffect(() => {
		if (isScreen) {
			setPreviewPng(null);
			setPreviewErr(null);
			return;
		}
		let stale = false;
		const id = window.setTimeout(() => {
			callService<{ png?: string; error?: string }>(
				daiConnection,
				'Board Preview',
				{ ...t.charuco, widthPx: 700 },
				(reply) => {
					if (stale) return;
					setPreviewPng(reply.png ?? null);
					setPreviewErr(reply.error ?? null);
				},
			);
		}, 200);
		return () => {
			stale = true;
			window.clearTimeout(id);
		};
	}, [specKey, isScreen, daiConnection]);

	const setPrintedSquareCm = (value: string) => {
		const squareCm = Number(value);
		if (!Number.isFinite(squareCm) || squareCm <= 0) return;
		if (!isCustom) localStorage.setItem(SIZE_KEY + t.presetId, value);
		updateTarget({
			...t,
			charuco: {
				...t.charuco,
				squareCm,
				markerCm: isCustom
					? t.charuco.markerCm
					: Number((squareCm * 0.75).toFixed(4)),
			},
		});
	};

	const squareCm = isScreen ? Number(screenSquareSize) : t.charuco.squareCm;
	const enabledAfMeasuring = Object.entries(state.board.cameras).some(
		([s, c]) =>
			c.enabled && c.hasAutofocus && state.af[s]?.status === 'measuring',
	);
	const canStart =
		state.boardProblems.length === 0 &&
		!enabledAfMeasuring &&
		!previewErr &&
		(!isScreen || targetVisible) &&
		Number.isFinite(squareCm) &&
		squareCm > 0 &&
		t.charuco.markerCm > 0 &&
		t.charuco.markerCm < t.charuco.squareCm;

	return (
		<Panel title="Calibration Target">
			<Field label="Target display">
				<Select
					items={TARGET_MODES}
					value={t.mode}
					onChange={(m) => switchMode(m as TargetMode)}
				/>
			</Field>
			<SubLabel
				text={
					isScreen
						? 'Use the display you will point the device at. Pick a board that fits on that display, then show it and measure a square before starting.'
						: 'Pick the pattern that matches your printed board, then enter its measured square size.'
				}
			/>

			<Field label="ChArUco board">
				<Select
					items={presetItems}
					value={t.presetId}
					onChange={selectPreset}
				/>
			</Field>

			{isScreen && (
				<Button variant="outline" intent="active" onClick={onToggleTarget}>
					{targetVisible ? 'Show camera setup' : 'Show target to measure'}
				</Button>
			)}

			<Field label="Square size">
				<div className="cam-unit">
					{isScreen ? (
						<Input
							type="number"
							min={0.1}
							step="any"
							aria-label="Square size in centimetres"
							value={screenSquareSize}
							disabled={!targetVisible}
							onChange={(e) =>
								setMeasurement({ gridSize, value: e.target.value })
							}
						/>
					) : (
						<Input
							key={`${t.presetId}-${t.charuco.squareCm}`}
							type="number"
							min={0.1}
							step="any"
							aria-label="Square size in centimetres"
							defaultValue={t.charuco.squareCm}
							onBlur={(e) => setPrintedSquareCm(e.target.value)}
						/>
					)}
					<SubLabel text="cm" />
				</div>
				<SubLabel
					text={
						isScreen
							? 'Measure the edge of one black square with a ruler. Keep the same screen, window size, and zoom during capture.'
							: 'Measure one black square on the printed board with a ruler.'
					}
				/>
			</Field>

			{isCustom && (
				<div className="flex flex-col gap-2">
					<div className="cam-grid-2">
						<Field label="Squares X">
							<Input
								type="number"
								min={3}
								step={1}
								defaultValue={t.charuco.squaresX}
								onBlur={(e) => {
									const v = Number(e.target.value);
									if (v >= 3) {
										updateTarget({
											...t,
											charuco: { ...t.charuco, squaresX: Math.round(v) },
										});
									}
								}}
							/>
						</Field>
						<Field label="Squares Y">
							<Input
								type="number"
								min={3}
								step={1}
								defaultValue={t.charuco.squaresY}
								onBlur={(e) => {
									const v = Number(e.target.value);
									if (v >= 3) {
										updateTarget({
											...t,
											charuco: { ...t.charuco, squaresY: Math.round(v) },
										});
									}
								}}
							/>
						</Field>
					</div>
					<Field
						label={isScreen ? 'Marker size (% of square)' : 'Marker size (cm)'}
					>
						<Input
							type="number"
							min={0.1}
							step="any"
							defaultValue={markerSize}
							onBlur={(e) => {
								const v = Number(e.target.value);
								if (v > 0) {
									updateTarget({
										...t,
										charuco: {
											...t.charuco,
											markerCm: v * markerScale,
										},
									});
								}
							}}
						/>
					</Field>
					<Field label="ArUco dictionary">
						<Select
							items={state.dictionaries.map((value) => ({
								value,
								component: value,
							}))}
							value={t.charuco.dictionary}
							onChange={(dictionary) =>
								updateTarget({
									...t,
									charuco: { ...t.charuco, dictionary },
								})
							}
						/>
					</Field>
					<div className="flex items-center justify-between gap-2">
						<SubLabel text="Legacy OpenCV layout (calibrate.py)" />
						<Switch
							value={t.charuco.legacyPattern}
							onChange={(legacyPattern) =>
								updateTarget({
									...t,
									charuco: { ...t.charuco, legacyPattern },
								})
							}
							showActiveLabelOnly
						/>
					</div>
				</div>
			)}

			{t.mode === 'printed' && (
				<div className="flex items-center justify-between gap-2">
					<SubLabel text="Board is fixed, I move the device" />
					<Switch
						value={t.boardFixed}
						onChange={(boardFixed) => updateTarget({ ...t, boardFixed })}
						showActiveLabelOnly
					/>
				</div>
			)}

			{previewPng && (
				<div className="flex flex-col gap-1.5">
					<img
						src={`data:image/png;base64,${previewPng}`}
						alt="ChArUco board preview"
						className="cam-preview-thumb"
					/>
					<a
						href={`data:image/png;base64,${previewPng}`}
						download={`charuco_${t.charuco.squaresX}x${t.charuco.squaresY}.png`}
					>
						<SubLabel color="active" text="Download printable PNG" />
					</a>
				</div>
			)}

			{previewErr && (
				<Alert intent="error" variant="light" description={previewErr} />
			)}

			{state.message && (
				<Alert
					intent={state.messageOk ? 'success' : 'error'}
					variant="light"
					description={state.message}
				/>
			)}

			<Button
				disabled={!canStart}
				onClick={() =>
					act('start_capture', isScreen ? { squareCm } : undefined)
				}
			>
				Start capture
			</Button>
		</Panel>
	);
}
