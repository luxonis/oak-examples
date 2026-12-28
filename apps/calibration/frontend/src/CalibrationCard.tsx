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
import { Steps } from './AppShell.tsx';
import type { CalibrationService } from './services.ts';
import type {
	CalibrationResult,
	CalibrationState,
	Failure,
	QualityClass,
	Run,
} from './types.ts';

type CalibrationCardProps = {
	state: CalibrationState;
	send: (service: CalibrationService, body?: Record<string, unknown>) => void;
};

const QUALITY: Record<
	QualityClass,
	{ label: string; intent: 'success' | 'warning' | 'error' }
> = {
	good: { label: 'Good', intent: 'success' },
	can_be_improved: { label: 'Can be improved', intent: 'warning' },
	needs_recalibration: { label: 'Needs recalibration', intent: 'error' },
};

export function CalibrationCard({ state, send }: CalibrationCardProps) {
	const group = state.groups[state.activeGroup] ?? [];
	const busy = state.run !== null;

	return (
		<Card title="Dynamic calibration" variant="outline" intent="white">
			<div className="calibration-card">
				<NormalText text={`Calibrating ${group.join(' + ')}.`} />
				<Steps items={steps(state.device.isFfc)} />
				{state.posesPending ? (
					<Alert
						intent="warning"
						description="The camera poses you entered are not calibrated yet. Run Recalibrate to refine them. It cannot correct the distances between the cameras, so make sure you measured those."
					/>
				) : null}
				{state.run ? (
					<RunProgress
						run={state.run}
						onCancel={() => send('Cancel Calibration')}
					/>
				) : null}
				{state.failure && !busy ? (
					<FailureNotice
						failure={state.failure}
						isFfc={state.device.isFfc}
						send={send}
					/>
				) : null}
				{state.result && !busy ? <ResultSummary result={state.result} /> : null}
				{state.hasPendingCalibration && !busy ? (
					<PendingCalibrationActions applied={state.applied} send={send} />
				) : null}
				{!busy ? (
					<div className="calibration-actions">
						<Button
							variant="outline"
							label="Check calibration"
							onClick={() => send('Check Calibration', { force: false })}
						/>
						<Button
							label="Recalibrate"
							onClick={() => send('Recalibrate', { force: false })}
						/>
					</div>
				) : null}
			</div>
		</Card>
	);
}

function RunProgress({ run, onCancel }: { run: Run; onCancel: () => void }) {
	const title =
		run.kind === 'quality' ? 'Checking calibration' : 'Recalibrating';
	if (run.phase === 'solving') {
		return (
			<div className="calibration-progress" aria-live="polite">
				<Label text={`${title}: computing…`} weight="medium" />
			</div>
		);
	}
	return (
		<div className="calibration-progress" aria-live="polite">
			<Label text={`${title}: collecting images`} weight="medium" />
			<ProgressRow label="Images" value={run.dataAcquired} />
			<ProgressRow label="Scene coverage" value={run.coverageAcquired} />
			<div>
				<Button variant="outline" size="sm" label="Cancel" onClick={onCancel} />
			</div>
		</div>
	);
}

function ProgressRow({ label, value }: { label: string; value: number }) {
	const percent = Math.min(100, Math.round(value));
	return (
		<div className="calibration-progress-row">
			<SubLabel text={`${label}: ${percent}%`} />
			<Progress
				value={percent}
				max={100}
				color={percent >= 100 ? 'success' : 'primary'}
			/>
		</div>
	);
}

// Dynamic Calibration needs the cameras to move over a static scene. On an FFC
// rig that means moving the whole rig, so the cameras keep their relative poses.
function steps(isFfc: boolean) {
	return isFfc
		? [
				'Point the cameras at a static, well-lit scene with plenty of texture.',
				'Move the rig slowly, keeping all cameras together, until the green area covers the whole image.',
				'Check the calibration first; recalibrate if it needs it.',
			]
		: [
				'Point the camera at a static, well-lit scene with plenty of texture.',
				'Move the camera slowly until the green area covers the whole image.',
				'Check the calibration first; recalibrate if it needs it.',
			];
}

const REJECTED_HINT =
	'The estimated camera positions differed too much from the current calibration. Move to a different well-lit, detailed, static scene and try again.';
const FAILED_HINT =
	'Try again. If it keeps failing, move to a different scene.';

const FAILURE_HINTS: Record<
	'camera' | 'rig',
	Record<Failure['code'], string>
> = {
	camera: {
		insufficient_coverage:
			'Move the camera so the green area covers more of the image, then try again.',
		timed_out:
			'Point the camera at a scene with more texture and move it slowly, then try again.',
		rejected: REJECTED_HINT,
		failed: FAILED_HINT,
	},
	rig: {
		insufficient_coverage:
			'Move the rig, keeping all cameras together, so the green area covers more of the image, then try again.',
		timed_out:
			'Point the cameras at a scene with more texture and move the rig slowly, keeping all cameras together, then try again.',
		rejected: REJECTED_HINT,
		failed: FAILED_HINT,
	},
};

function describeFailure(failure: Failure, isFfc: boolean) {
	const hint = FAILURE_HINTS[isFfc ? 'rig' : 'camera'][failure.code];
	if (failure.code === 'rejected') {
		return hint;
	}
	const message = failure.message.trim();
	return `${/[.!?]$/.test(message) ? message : `${message}.`} ${hint}`;
}

function FailureNotice({
	failure,
	isFfc,
	send,
}: {
	failure: Failure;
	isFfc: boolean;
	send: CalibrationCardProps['send'];
}) {
	const intent = failure.code === 'rejected' ? 'error' : 'warning';
	return (
		<Alert
			intent={intent}
			title={
				failure.code === 'rejected'
					? 'Calibration rejected'
					: 'Calibration did not finish'
			}
			description={describeFailure(failure, isFfc)}
			// Buttons under the text: beside it, they squeezed the text into a narrow column.
			bodyClassName="flex-col items-start"
			actions={
				failure.canForce ? (
					<div className="calibration-actions">
						<Button
							variant="outline"
							intent={intent}
							size="sm"
							label="Force check"
							onClick={() => send('Check Calibration', { force: true })}
						/>
						<Button
							variant="outline"
							intent={intent}
							size="sm"
							label="Force recalibration"
							onClick={() => send('Recalibrate', { force: true })}
						/>
					</div>
				) : null
			}
		/>
	);
}

function ResultSummary({ result }: { result: CalibrationResult }) {
	const quality = QUALITY[result.quality];
	const isRecalibration = result.kind === 'recalibration';
	return (
		<div className="calibration-result">
			<div className="calibration-result-header">
				<Label
					text={
						isRecalibration
							? 'Change from current calibration'
							: 'Current calibration'
					}
					weight="medium"
				/>
				<Badge
					intent={quality.intent}
					label={
						isRecalibration ? describeChange(result.quality) : quality.label
					}
				/>
			</div>
			{!isRecalibration && result.improvements.length > 0 ? (
				<SubLabel text={describeImprovements(result.improvements)} />
			) : null}
			<dl className="calibration-metrics">
				<dt>
					<SubLabel text="Sampson error" />
				</dt>
				<dd>
					<NormalText
						text={`${result.sampsonErrorCurrent.toFixed(3)} px now, ${result.sampsonErrorNew.toFixed(3)} px recalibrated`}
					/>
				</dd>
				{result.pairs.map((pair) => (
					<RotationMetric key={pair.cameras.join('-')} pair={pair} />
				))}
			</dl>
		</div>
	);
}

function RotationMetric({
	pair,
}: { pair: CalibrationResult['pairs'][number] }) {
	const { x, y, z } = pair.rotation;
	return (
		<>
			<dt>
				<SubLabel text={`Rotation change ${pair.cameras.join(' to ')}`} />
			</dt>
			<dd>
				<NormalText
					text={`x ${x.toFixed(3)}°, y ${y.toFixed(3)}°, z ${z.toFixed(3)}°`}
				/>
			</dd>
		</>
	);
}

function describeChange(quality: QualityClass) {
	if (quality === 'good') return 'Small change';
	if (quality === 'can_be_improved') return 'Noticeable change';
	return 'Significant change';
}

function describeImprovements(improvements: CalibrationResult['improvements']) {
	const areas = improvements.map((area) =>
		area === 'fill_rate' ? 'depth fill rate' : 'depth accuracy',
	);
	return `Recalibrating can improve ${areas.join(' and ')}.`;
}

function PendingCalibrationActions({
	applied,
	send,
}: {
	applied: boolean;
	send: CalibrationCardProps['send'];
}) {
	return (
		<Alert
			intent="active"
			title={applied ? 'New calibration in use' : 'New calibration ready'}
			description={
				applied
					? 'The new calibration is used by the streams but is not saved. Save it to keep it after the camera restarts.'
					: 'Save it to the device, or try it on the streams first.'
			}
			actions={
				<div className="calibration-actions">
					<Button
						size="sm"
						label="Save to device"
						onClick={() => send('Flash Calibration')}
					/>
					{applied ? null : (
						<Button
							variant="outline"
							size="sm"
							label="Try without saving"
							onClick={() => send('Apply Calibration')}
						/>
					)}
					<Button
						variant="ghost"
						size="sm"
						label="Discard"
						onClick={() => send('Discard Calibration')}
					/>
				</div>
			}
		/>
	);
}
