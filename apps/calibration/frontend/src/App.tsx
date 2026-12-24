import { Streams, type Topic } from '@luxonis/depthai-viewer-common';
import {
	Accordion,
	AccordionContent,
	AccordionItem,
	AccordionTrigger,
	Alert,
	Badge,
	Button,
	Card,
	ExternalLink,
	SubLabel,
} from '@luxonis/ui-components';
import { useEffect, useMemo, useRef, useState } from 'react';
import { AppShell, LoadingState } from './AppShell.tsx';
import { CalibrationCard } from './CalibrationCard.tsx';
import { CameraSelection } from './CameraSelection.tsx';
import { useNotifications } from './Notifications.tsx';
import { PoseEditor } from './PoseEditor.tsx';
import { RestoreCard } from './RestoreCard.tsx';
import { SensorView } from './sensorView/SensorView.tsx';
import type { CalibrationState } from './types.ts';
import { useCalibrationState } from './useCalibrationState.ts';
import { DOCS, useDocsReachable } from './useDocsReachable.ts';
import { type PoseDraft, usePoseDraft } from './usePoseDraft.ts';

const NO_POSES = {};

function App() {
	const { state, send } = useCalibrationState();
	const docsReachable = useDocsReachable();
	useNoticeToasts(state);
	const calibratableCameras = useStable(
		(state?.cameras ?? [])
			.filter((camera) => camera.hasIntrinsics)
			.map((camera) => camera.socket),
	);
	const intrinsics = useStable(
		Object.fromEntries(
			(state?.cameras ?? []).map((camera) => [
				camera.socket,
				camera.intrinsics,
			]),
		),
	);
	const poses = usePoseDraft(
		calibratableCameras,
		state?.storedPoses ?? NO_POSES,
		state?.poseReference ?? null,
	);
	const [reenteringPoses, setReenteringPoses] = useState(false);
	// FFC rigs show the poses being entered in 3D, under the streams where there is room.
	const showSensorView =
		state?.device.isFfc === true &&
		calibratableCameras.length > 1 &&
		(state.needsPoses || reenteringPoses);

	return (
		<AppShell
			title="Calibration"
			status={
				state ? (
					<Badge
						intent="gray"
						label={`${state.device.product} (${state.device.platform})`}
					/>
				) : null
			}
			streams={
				state ? (
					<CameraStreams
						streams={state.streams}
						failed={state.pipelineError !== null}
					/>
				) : (
					<LoadingState title="Connecting to the camera" />
				)
			}
			below={
				state && showSensorView ? (
					<SensorView poses={poses} intrinsics={intrinsics} />
				) : undefined
			}
		>
			{state ? (
				<Controls
					state={state}
					send={send}
					docsReachable={docsReachable}
					poses={poses}
					reenteringPoses={reenteringPoses}
					onReenteringPosesChange={setReenteringPoses}
				/>
			) : null}
		</AppShell>
	);
}

function Controls({
	state,
	send,
	docsReachable,
	poses,
	reenteringPoses,
	onReenteringPosesChange,
}: {
	state: CalibrationState;
	send: ReturnType<typeof useCalibrationState>['send'];
	docsReachable: boolean;
	poses: PoseDraft;
	reenteringPoses: boolean;
	onReenteringPosesChange: (open: boolean) => void;
}) {
	const calibratableCameras = poses.cameras;
	const canCalibrate =
		state.groups.length > 0 && !state.needsPoses && !state.pipelineError;
	const showCameras =
		calibratableCameras.length > 2 ||
		state.groups.length > 1 ||
		state.unchanged.length > 0 ||
		state.cameras.some((camera) => camera.kind === 'tof');

	return (
		<>
			{state.pipelineError ? (
				<Alert
					intent="error"
					title="The camera is not running"
					description={state.pipelineError}
					actions={
						<Button
							size="sm"
							variant="outline"
							intent="error"
							label="Try again"
							onClick={() => send('Retry Pipeline')}
						/>
					}
				/>
			) : null}
			{state.unsupportedReason && !state.needsPoses ? (
				<Alert
					intent="warning"
					title="Calibration is not available"
					description={state.unsupportedReason}
				/>
			) : null}
			{state.needsPoses ? (
				<PoseEditor poses={poses} required send={send} />
			) : null}
			{/* Choose the cameras first, then calibrate them. */}
			{showCameras ? (
				<CameraSelection
					state={state}
					send={send}
					docsReachable={docsReachable}
				/>
			) : null}
			{canCalibrate ? <CalibrationCard state={state} send={send} /> : null}
			{state.device.isFfc &&
			!state.needsPoses &&
			calibratableCameras.length > 1 ? (
				<ReenterPoses
					poses={poses}
					send={send}
					open={reenteringPoses}
					onOpenChange={onReenteringPosesChange}
				/>
			) : null}
			<RestoreCard
				history={state.history}
				send={send}
				disabled={state.run !== null}
			/>
			<DocsCard reachable={docsReachable} isFfc={state.device.isFfc} />
		</>
	);
}

const OVERLAY_SUFFIX = ' overlay';

// Panels in socket order (CAM_A first), with the depth preview after the cameras.
function byTopicName(a: Topic, b: Topic) {
	return a.name.localeCompare(b.name);
}

function CameraStreams({
	streams,
	failed,
}: { streams: string[]; failed: boolean }) {
	const defaultTopics = useMemo(
		() => streams.filter((name) => !name.endsWith(OVERLAY_SUFFIX)),
		[streams],
	);
	// Each overlay (camera name and coverage) belongs to its camera's panel only.
	const topicGroups = useMemo(
		() =>
			Object.fromEntries(
				streams.map((name) => [
					name,
					name.endsWith(OVERLAY_SUFFIX)
						? name.slice(0, -OVERLAY_SUFFIX.length)
						: name,
				]),
			),
		[streams],
	);
	if (failed) {
		return <LoadingState title="Waiting for the camera to start" />;
	}
	if (defaultTopics.length === 0) {
		return <LoadingState title="Starting the cameras" />;
	}
	// Remount when the camera set changes so the new topics open.
	return (
		<Streams
			key={defaultTopics.join(',')}
			defaultTopics={defaultTopics}
			topicGroups={topicGroups}
			topicSortingFunction={byTopicName}
			numberOfColumns={defaultTopics.length > 2 ? 2 : defaultTopics.length}
			hideToolbar
		/>
	);
}

function ReenterPoses({
	open,
	onOpenChange,
	...props
}: Omit<Parameters<typeof PoseEditor>[0], 'required'> & {
	open: boolean;
	onOpenChange: (open: boolean) => void;
}) {
	return (
		<Accordion
			type="single"
			collapsible
			value={open ? 'poses' : ''}
			onValueChange={(value: string) => onOpenChange(value === 'poses')}
		>
			<AccordionItem value="poses">
				<AccordionTrigger>
					Cameras moved? Enter new camera poses
				</AccordionTrigger>
				<AccordionContent>
					<PoseEditor {...props} required={false} />
				</AccordionContent>
			</AccordionItem>
		</Accordion>
	);
}

function DocsCard({
	reachable,
	isFfc,
}: { reachable: boolean; isFfc: boolean }) {
	return (
		<Card title="Calibration guide" variant="outline" intent="white">
			{reachable ? (
				<div className="calibration-actions">
					<ExternalLink
						to={DOCS.dynamicCalibration}
						label="Dynamic Calibration guide"
						newTab
						iconProps={{ color: 'inherit' }}
					/>
					{isFfc ? (
						<ExternalLink
							to={DOCS.ffcCalibration}
							label="FFC calibration guide"
							newTab
							iconProps={{ color: 'inherit' }}
						/>
					) : null}
				</div>
			) : (
				<SubLabel text="This app works offline. Links to the calibration guides appear here when docs.luxonis.com is reachable." />
			)}
		</Card>
	);
}

/**
 * The same value until its content changes. Every state message arrives as new objects,
 * which would otherwise rebuild the sensor view and drop a drag in progress.
 */
function useStable<T>(value: T): T {
	const key = JSON.stringify(value);
	// biome-ignore lint/correctness/useExhaustiveDependencies: The key stands for the value.
	return useMemo(() => value, [key]);
}

function useNoticeToasts(state: CalibrationState | null) {
	const { notify } = useNotifications();
	const shown = useRef<number | null>(null);
	const notice = state?.notice;
	useEffect(() => {
		if (!notice || notice.id === shown.current) {
			return;
		}
		const firstState = shown.current === null;
		shown.current = notice.id;
		if (!firstState) {
			notify(notice.message, { type: notice.kind });
		}
	}, [notice, notify]);
}

export default App;
