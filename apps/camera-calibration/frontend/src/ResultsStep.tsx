import { useDaiConnection } from '@luxonis/depthai-viewer-common';
import {
	Alert,
	Badge,
	Button,
	Card,
	Label,
	NormalText,
	Progress,
	SubLabel,
} from '@luxonis/ui-components';
import { useEffect, useState } from 'react';
import {
	type Act,
	type CalibrationState,
	type CameraResult,
	callService,
} from './api.ts';
import { Panel } from './panels.tsx';

const px = (v: number | null) => (v === null ? 'n/a' : v.toFixed(2));
const cm = (v: number | null) => (v === null ? 'n/a' : `${v.toFixed(2)} cm`);

function comparisons(r: CameraResult): [number, number | null][] {
	return [
		...r.cameras.map((c): [number, number | null] => [c.rmsNew, c.rmsOld]),
		...r.pairs.map((p): [number, number | null] => [p.newPx, p.oldPx]),
		...(r.stereo
			? [
					[r.stereo.epipolarNew, r.stereo.epipolarOld] as [
						number,
						number | null,
					],
				]
			: []),
	].filter(([, old]) => old !== null);
}

function DeltaLabel({
	newVal,
	oldVal,
}: {
	newVal: number;
	oldVal: number | null;
}) {
	if (oldVal === null) return <SubLabel font="monospace" text="n/a" />;
	const d = Number((newVal - oldVal).toFixed(2));
	return (
		<SubLabel
			font="monospace"
			color={d <= 0 ? 'success' : 'warning'}
			text={`${d > 0 ? '+' : ''}${d.toFixed(2)}`}
		/>
	);
}

export function ProcessingMain({ state }: { state: CalibrationState }) {
	const p = state.processing;
	return (
		<div className="cam-processing-main">
			<Card
				title="Calibrating Cameras"
				variant="outline"
				intent="white"
				className="cam-processing-card"
				contentClassName="flex flex-col gap-3"
			>
				<Progress
					aria-label="Calibration progress"
					value={(p?.progress ?? 0) * 100}
				/>
				<NormalText text={p?.stage ?? 'Processing...'} />
			</Card>
		</div>
	);
}

export function ProcessingSide({
	state,
	act,
}: {
	state: CalibrationState;
	act: Act;
}) {
	return (
		<Panel title="Processing">
			<SubLabel text={state.processing?.stage ?? 'Running calibration...'} />
			<Button variant="outline" intent="gray" onClick={() => act('cancel')}>
				Cancel
			</Button>
		</Panel>
	);
}

export function ResultsMain({ state }: { state: CalibrationState }) {
	const { daiConnection } = useDaiConnection();
	const [rectPng, setRectPng] = useState<string | null>(null);
	const r = state.cameraResult;

	// Re-fetch rectified preview whenever a new report is produced.
	// biome-ignore lint/correctness/useExhaustiveDependencies: reportPath triggers refetch on new calibration
	useEffect(() => {
		if (!state.hasRectifiedPreview) {
			setRectPng(null);
			return;
		}
		let stale = false;
		callService<{ png?: string | null }>(
			daiConnection,
			'Rectified Preview',
			{},
			(reply) => {
				if (!stale) setRectPng(reply.png ?? null);
			},
		);
		return () => {
			stale = true;
		};
	}, [state.hasRectifiedPreview, state.reportPath, daiConnection]);

	if (!r) return null;
	const name = (socket: string) =>
		r.cameras.find((c) => c.socket === socket)?.name ?? socket;

	return (
		<div className="cam-results-main">
			<Card
				title="Cameras"
				variant="outline"
				intent="white"
				contentClassName="flex flex-col gap-2"
			>
				<table className="cam-table">
					<thead>
						<tr>
							{[
								'Camera',
								'Source',
								'Model',
								'Views',
								'Coverage',
								'RMS old (px)',
								'RMS new (px)',
								'Delta',
							].map((h) => (
								<th key={h}>
									<SubLabel text={h} />
								</th>
							))}
						</tr>
					</thead>
					<tbody>
						{r.cameras.map((c) => (
							<tr key={c.socket}>
								<td>
									<Label text={`${c.name} (${c.socket})`} />
								</td>
								<td>
									<Badge
										intent={c.source === 'reused' ? 'gray' : 'active'}
										variant="light"
									>
										{c.source === 'reused' ? 'Reused' : 'Calibrated'}
									</Badge>
								</td>
								<td>
									<SubLabel text={c.model} />
								</td>
								<td>
									<SubLabel font="monospace" text={String(c.views)} />
								</td>
								<td>
									<SubLabel
										font="monospace"
										text={`${Math.round(c.coverage * 100)}%`}
									/>
								</td>
								<td>
									<SubLabel font="monospace" text={px(c.rmsOld)} />
								</td>
								<td>
									<SubLabel font="monospace" text={px(c.rmsNew)} />
								</td>
								<td>
									<DeltaLabel newVal={c.rmsNew} oldVal={c.rmsOld} />
								</td>
							</tr>
						))}
					</tbody>
				</table>
			</Card>

			{r.pairs.length > 0 && (
				<Card
					title="Cross-Camera Reprojection & Baselines"
					variant="outline"
					intent="white"
					contentClassName="flex flex-col gap-2"
				>
					<table className="cam-table">
						<thead>
							<tr>
								{[
									'Pair',
									'Views',
									'Baseline (measured / spec)',
									'Old (px)',
									'New (px)',
									'Delta',
								].map((h) => (
									<th key={h}>
										<SubLabel text={h} />
									</th>
								))}
							</tr>
						</thead>
						<tbody>
							{r.pairs.map((p) => (
								<tr key={`${p.from}-${p.to}`}>
									<td>
										<Label text={`${name(p.from)} -> ${name(p.to)}`} />
									</td>
									<td>
										<SubLabel font="monospace" text={String(p.views)} />
									</td>
									<td>
										<SubLabel
											font="monospace"
											text={`${cm(p.baselineCm)} / ${cm(p.specBaselineCm)}`}
										/>
									</td>
									<td>
										<SubLabel font="monospace" text={px(p.oldPx)} />
									</td>
									<td>
										<SubLabel font="monospace" text={px(p.newPx)} />
									</td>
									<td>
										<DeltaLabel newVal={p.newPx} oldVal={p.oldPx} />
									</td>
								</tr>
							))}
						</tbody>
					</table>
				</Card>
			)}

			{r.stereo && (
				<Card
					title="Stereo Epipolar Verification"
					variant="outline"
					intent="white"
					contentClassName="flex flex-col gap-3"
				>
					<table className="cam-table">
						<thead>
							<tr>
								{['Pair', 'Old (px)', 'New (px)', 'Delta'].map((h) => (
									<th key={h}>
										<SubLabel text={h} />
									</th>
								))}
							</tr>
						</thead>
						<tbody>
							<tr>
								<td>
									<Label
										text={`${name(r.stereo.left)} / ${name(r.stereo.right)}`}
									/>
								</td>
								<td>
									<SubLabel font="monospace" text={px(r.stereo.epipolarOld)} />
								</td>
								<td>
									<SubLabel font="monospace" text={px(r.stereo.epipolarNew)} />
								</td>
								<td>
									<DeltaLabel
										newVal={r.stereo.epipolarNew}
										oldVal={r.stereo.epipolarOld}
									/>
								</td>
							</tr>
						</tbody>
					</table>
					{rectPng && (
						<div className="flex flex-col gap-1">
							<SubLabel text="Rectified stereo pair with horizontal epipolar guide lines — matching features should lie on the same green line." />
							<img
								src={`data:image/png;base64,${rectPng}`}
								alt="Rectified stereo epipolar preview"
								className="cam-rectified-img"
							/>
						</div>
					)}
				</Card>
			)}
		</div>
	);
}

export function ResultsSide({
	state,
	act,
}: {
	state: CalibrationState;
	act: Act;
}) {
	const r = state.cameraResult;
	if (!r) return null;
	const checks = comparisons(r);
	const better = checks.filter(([n, o]) => o !== null && n <= o).length;
	const blocked = state.problems.length > 0;

	return (
		<Panel title="Review & Flash">
			{checks.length > 0 ? (
				<NormalText
					text={`New calibration beats or matches stored EEPROM on ${better} of ${checks.length} checks.`}
				/>
			) : (
				<NormalText text="Calibration complete. Review the metrics and 3D rig before flashing." />
			)}

			{!blocked && r.warnings.length === 0 && (
				<Alert
					intent="success"
					variant="light"
					description="All checks passed."
				/>
			)}

			{state.problems.map((p) => (
				<Alert key={p} intent="error" variant="light" description={p} />
			))}

			{r.warnings.map((w) => (
				<Alert key={w} intent="warning" variant="light" description={w} />
			))}

			{state.message && (
				<Alert
					intent={state.messageOk ? 'success' : 'error'}
					variant="light"
					description={state.message}
				/>
			)}

			<Button disabled={blocked || state.flashed} onClick={() => act('flash')}>
				{state.flashed
					? state.dryRun
						? 'Saved (dry run)'
						: 'Flashed to EEPROM'
					: state.dryRun
						? 'Save calibration (dry run)'
						: 'Flash to device'}
			</Button>

			<div className="flex gap-2">
				<Button
					className="flex-1"
					variant="outline"
					intent="gray"
					onClick={() => act('recapture')}
				>
					Capture more
				</Button>
				<Button
					className="flex-1"
					variant="outline"
					intent="gray"
					onClick={() => act('reset')}
				>
					Start over
				</Button>
			</div>

			{state.datasetPath && (
				<SubLabel
					font="monospace"
					className="cam-path"
					text={`Dataset: ${state.datasetPath}`}
				/>
			)}
			{state.reportPath && (
				<SubLabel
					font="monospace"
					className="cam-path"
					text={`Report: ${state.reportPath}`}
				/>
			)}
			{state.backupPath && (
				<SubLabel
					font="monospace"
					className="cam-path"
					text={`EEPROM backup: ${state.backupPath}`}
				/>
			)}
		</Panel>
	);
}
