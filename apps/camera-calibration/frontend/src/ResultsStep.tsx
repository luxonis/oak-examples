import { useDaiConnection } from '@luxonis/depthai-viewer-common';
import {
	Accordion,
	AccordionContent,
	AccordionItem,
	AccordionTrigger,
	Alert,
	Button,
	Card,
	NormalText,
	Progress,
	SubLabel,
} from '@luxonis/ui-components';
import { type ReactNode, useEffect, useState } from 'react';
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

function ErrorComparison({
	value,
	stored,
}: { value: number; stored: number | null }) {
	const difference = stored === null ? null : value - stored;
	return (
		<div className="cam-error-comparison">
			<div className="cam-error-value">
				<strong>{px(value)}</strong> <span>px</span>
			</div>
			<div className="cam-error-baseline">
				<span>
					Stored <b>{stored === null ? 'unavailable' : `${px(stored)} px`}</b>
				</span>
				{difference !== null && (
					<span
						className="cam-error-change"
						data-trend={difference <= 0 ? 'lower' : 'higher'}
					>
						{Math.abs(difference) < 0.005
							? 'No change'
							: `${Math.abs(difference).toFixed(2)} px ${difference < 0 ? 'lower' : 'higher'}`}
					</span>
				)}
			</div>
		</div>
	);
}

function MetricCard({
	title,
	detail,
	children,
	value,
	stored,
}: {
	title: string;
	detail?: string;
	children: ReactNode;
	value: number;
	stored: number | null;
}) {
	return (
		<article className="cam-metric-card">
			<div>
				<h3>{title}</h3>
				{detail && <p>{detail}</p>}
			</div>
			<ErrorComparison value={value} stored={stored} />
			<div className="cam-metric-detail">{children}</div>
		</article>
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
			<Panel title="Camera reprojection error">
				<p className="cam-section-description">
					How closely the new calibration fits the observed ChArUco corners.
					Lower is better.
				</p>
				<div className="cam-metric-grid">
					{r.cameras.map((c) => (
						<MetricCard
							key={c.socket}
							title={c.name}
							detail={c.socket}
							value={c.rmsNew}
							stored={c.rmsOld}
						>
							<span>
								<b>{c.views}</b> views
							</span>
							<span>
								<b>{Math.round(c.coverage * 100)}%</b> coverage
							</span>
							<span>
								{c.source === 'reused' ? 'Reused intrinsics' : 'Calibrated'} /{' '}
								{c.model}
							</span>
						</MetricCard>
					))}
				</div>
			</Panel>

			{r.stereo && (
				<Panel title="Stereo alignment">
					<div className="cam-stereo-summary">
						<div>
							<h3>
								{name(r.stereo.left)} / {name(r.stereo.right)}
							</h3>
							<p className="cam-section-description">
								Vertical error between matching points after rectification.
								Lower is better.
							</p>
						</div>
						<ErrorComparison
							value={r.stereo.epipolarNew}
							stored={r.stereo.epipolarOld}
						/>
					</div>
					{rectPng && (
						<figure className="cam-rectified-figure">
							<img
								src={`data:image/png;base64,${rectPng}`}
								alt="Rectified stereo pair with horizontal guide lines"
								className="cam-rectified-img"
							/>
							<figcaption className="cam-section-description">
								Matching features should sit on the same green line.
							</figcaption>
						</figure>
					)}
				</Panel>
			)}

			{r.pairs.length > 0 && (
				<Panel title="Camera pairs">
					<p className="cam-section-description">
						Reprojection error between each connected pair, with the measured
						distance between cameras.
					</p>
					<div className="cam-metric-grid">
						{r.pairs.map((p) => (
							<MetricCard
								key={`${p.from}-${p.to}`}
								title={`${name(p.from)} → ${name(p.to)}`}
								value={p.newPx}
								stored={p.oldPx}
							>
								<span>
									<b>{p.views}</b> shared views
								</span>
								<span>
									Baseline <b>{cm(p.baselineCm)}</b>
								</span>
								<span>
									Specification <b>{cm(p.specBaselineCm)}</b>
								</span>
							</MetricCard>
						))}
					</div>
				</Panel>
			)}
		</div>
	);
}

export function CalibrationSaveControls({
	state,
	act,
}: { state: CalibrationState; act: Act }) {
	return (
		<>
			{state.problems.map((p) => (
				<Alert key={p} intent="error" variant="light" description={p} />
			))}
			{state.message && (
				<Alert
					intent={state.messageOk ? 'success' : 'error'}
					variant="light"
					description={state.message}
				/>
			)}
			<Button
				disabled={
					state.problems.length > 0 || state.flashed || state.savingCalibration
				}
				onClick={() => act('flash')}
			>
				{state.savingCalibration
					? state.dryRun
						? 'Saving calibration…'
						: 'Flashing calibration…'
					: state.flashed
						? state.dryRun
							? 'Calibration JSON saved'
							: 'Flashed to EEPROM'
						: state.dryRun
							? 'Save calibration JSON'
							: 'Flash to device'}
			</Button>
		</>
	);
}

export function ResultsSide({
	state,
	act,
	onVerifyDepth,
}: {
	state: CalibrationState;
	act: Act;
	onVerifyDepth: () => void;
}) {
	const r = state.cameraResult;
	if (!r) return null;
	const checks = comparisons(r);
	const better = checks.filter(([n, o]) => o !== null && n <= o).length;
	const blocked = state.problems.length > 0;

	return (
		<Panel title="Review & Flash">
			<div className="cam-review-summary">
				<h3>
					{blocked
						? 'Calibration needs attention'
						: r.warnings.length
							? 'Ready with warnings'
							: 'All checks passed'}
				</h3>
				<p className="cam-section-description">
					{checks.length
						? `${better} of ${checks.length} error measurements improved or matched stored EEPROM.`
						: 'Review the measured errors and camera geometry.'}
				</p>
			</div>

			{r.warnings.map((w) => (
				<Alert key={w} intent="warning" variant="light" description={w} />
			))}

			{r.stereo && (
				<Button variant="outline" intent="active" onClick={onVerifyDepth}>
					Verify live depth
				</Button>
			)}

			<CalibrationSaveControls state={state} act={act} />

			<div className="flex gap-2">
				{state.canRecapture && (
					<Button
						className="flex-1"
						variant="outline"
						intent="gray"
						disabled={state.savingCalibration}
						onClick={() => act('recapture')}
					>
						Capture more
					</Button>
				)}
				<Button
					className="flex-1"
					variant="outline"
					intent="gray"
					disabled={state.savingCalibration}
					onClick={() => act('reset')}
				>
					Start over
				</Button>
			</div>

			<Accordion type="single" collapsible className="cam-result-files">
				<AccordionItem value="files">
					<AccordionTrigger>Session files</AccordionTrigger>
					<AccordionContent>
						{[
							['Dataset', state.datasetPath],
							['Report', state.reportPath],
							['Calibration JSON', state.calibPath],
							['EEPROM backup', state.backupPath],
						].map(
							([label, path]) =>
								path && (
									<p key={label} className="cam-path">
										<b>{label}</b>
										<br />
										{path}
									</p>
								),
						)}
					</AccordionContent>
				</AccordionItem>
			</Accordion>
		</Panel>
	);
}
