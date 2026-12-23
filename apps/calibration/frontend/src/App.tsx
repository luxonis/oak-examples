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
import { useEffect, useMemo, useRef } from 'react';
import { AppShell, LoadingState } from './AppShell.tsx';
import { CalibrationCard } from './CalibrationCard.tsx';
import { CameraSelection } from './CameraSelection.tsx';
import { useNotifications } from './Notifications.tsx';
import { PoseEditor } from './PoseEditor.tsx';
import { RestoreCard } from './RestoreCard.tsx';
import type { CalibrationState } from './types.ts';
import { useCalibrationState } from './useCalibrationState.ts';
import { DOCS, useDocsReachable } from './useDocsReachable.ts';

function App() {
	const { state, send } = useCalibrationState();
	const docsReachable = useDocsReachable();
	useNoticeToasts(state);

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
		>
			{state ? (
				<Controls state={state} send={send} docsReachable={docsReachable} />
			) : null}
		</AppShell>
	);
}

function Controls({
	state,
	send,
	docsReachable,
}: {
	state: CalibrationState;
	send: ReturnType<typeof useCalibrationState>['send'];
	docsReachable: boolean;
}) {
	const calibratableCameras = state.cameras
		.filter((camera) => camera.hasIntrinsics)
		.map((camera) => camera.socket);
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
					title="The camera could not start"
					description={state.pipelineError}
					actions={
						<Button
							size="sm"
							variant="outline"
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
				<PoseEditor
					cameras={calibratableCameras}
					stored={state.storedPoses}
					initialReference={state.poseReference}
					required
					send={send}
				/>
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
					// A save changes the stored poses; start the editor from the new ones.
					key={JSON.stringify(state.storedPoses)}
					cameras={calibratableCameras}
					stored={state.storedPoses}
					initialReference={state.poseReference}
					send={send}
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

function ReenterPoses(
	props: Omit<Parameters<typeof PoseEditor>[0], 'required'>,
) {
	return (
		<Accordion type="single" collapsible>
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
