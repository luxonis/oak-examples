import {
	Alert,
	Button,
	Card,
	Checkbox,
	ExternalLink,
	SubLabel,
} from '@luxonis/ui-components';
import { useEffect, useState } from 'react';
import type { CalibrationService } from './services.ts';
import type { CalibrationState } from './types.ts';
import { DOCS } from './useDocsReachable.ts';

type CameraSelectionProps = {
	state: CalibrationState;
	send: (service: CalibrationService, body?: Record<string, unknown>) => void;
	docsReachable: boolean;
};

export function CameraSelection({
	state,
	send,
	docsReachable,
}: CameraSelectionProps) {
	const calibratable = state.cameras.filter((camera) => camera.hasIntrinsics);
	const tof = state.cameras.filter((camera) => camera.kind === 'tof');
	const [selection, setSelection] = useState(state.selection);
	const selectionKey = state.selection.join(',');

	// biome-ignore lint/correctness/useExhaustiveDependencies: reset the draft only when the device selection changes.
	useEffect(() => setSelection(state.selection), [selectionKey]);

	const changed = selection.join(',') !== selectionKey;
	const toggle = (socket: string, checked: boolean) =>
		setSelection((current) =>
			calibratable
				.map((camera) => camera.socket)
				.filter((name) => (name === socket ? checked : current.includes(name))),
		);

	return (
		<Card title="Cameras" variant="outline" intent="white">
			<div className="calibration-card">
				{calibratable.length > 2 ? (
					<fieldset className="calibration-fieldset">
						<legend>
							<SubLabel text="Cameras to calibrate together" />
						</legend>
						{calibratable.map((camera) => (
							<Checkbox
								key={camera.socket}
								label={`${camera.socket} (${camera.sensor}, ${camera.kind})`}
								checked={selection.includes(camera.socket)}
								onChange={(checked) => toggle(camera.socket, checked)}
							/>
						))}
						<div className="calibration-actions">
							<Button
								size="sm"
								label="Use these cameras"
								disabled={!changed || selection.length < 2}
								onClick={() => send('Select Cameras', { cameras: selection })}
							/>
						</div>
					</fieldset>
				) : null}
				{state.groups.length > 1 ? (
					<fieldset className="calibration-fieldset">
						<legend>
							<SubLabel text="Camera groups are calibrated one at a time" />
						</legend>
						<div className="calibration-actions">
							{state.groups.map((group, index) => (
								<Button
									key={group.join('-')}
									size="sm"
									variant={index === state.activeGroup ? 'filled' : 'outline'}
									aria-pressed={index === state.activeGroup}
									label={group.join(' + ')}
									onClick={() => send('Select Group', { index })}
								/>
							))}
						</div>
					</fieldset>
				) : null}
				{state.unchanged.length > 0 ? (
					<SubLabel
						text={`${state.unchanged.join(', ')} share no view with the other cameras, so their calibration stays unchanged.`}
					/>
				) : null}
				{tof.length > 0 ? (
					<Alert
						intent="gray"
						description={`This app calibrates color and mono cameras. The ToF sensor (${tof
							.map((camera) => camera.socket)
							.join(
								', ',
							)}) keeps its factory calibration; recalibrating it needs a calibration board.`}
						actions={
							docsReachable ? (
								<ExternalLink
									to={DOCS.manualCalibration}
									label="ToF calibration guide"
									newTab
									iconProps={{ color: 'inherit' }}
								/>
							) : null
						}
					/>
				) : null}
			</div>
		</Card>
	);
}
