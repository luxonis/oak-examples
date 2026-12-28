import { Streams, type Topic } from '@luxonis/depthai-viewer-common';
import { Alert, Badge, Button, Card } from '@luxonis/ui-components';
import { useMemo } from 'react';
import { AppShell, LoadingState, Steps } from './AppShell.tsx';
import { PortList } from './PortList.tsx';
import { useSetupState } from './useSetupState.ts';

const LABEL_SUFFIX = ' label';

function byPortName(a: Topic, b: Topic) {
	return a.name.localeCompare(b.name);
}

const CHECK_STEPS = [
	'Each video names its port and sensor in the top-left corner.',
	'Cover a lens with your hand to find its camera: that video goes dark.',
	'Hold up a page of text: it reads normally in an upright, unmirrored camera. A module mounted upside down shows it rotated.',
	'Turn the power off before you move or swap a camera module, then start the app again.',
];

function App() {
	const { state, send } = useSetupState();

	return (
		<AppShell
			title="FFC Setup"
			status={
				state?.device ? (
					<Badge
						intent="gray"
						label={`${state.device.product} (${state.device.platform})`}
					/>
				) : null
			}
			streams={
				state && !state.device ? (
					<LoadingState
						title="Waiting for a device"
						subtitle={
							state.address
								? `Looking for the device at ${state.address}. Check that it is turned on and connected.`
								: 'Connect an OAK device. The app opens the first one it finds.'
						}
					/>
				) : state ? (
					<CameraStreams
						streams={state.streams}
						failed={state.pipelineError !== null}
						empty={state.ports.every((port) => !port.camera?.streamable)}
					/>
				) : (
					<LoadingState title="Connecting to the camera" />
				)
			}
		>
			{state?.device ? (
				<>
					{state.pipelineError ? (
						<Alert
							intent="error"
							title="The cameras are not streaming"
							description={state.pipelineError}
							actions={
								<Button
									size="sm"
									variant="outline"
									intent="error"
									label={state.waitingForRetry ? 'Try again' : 'Reconnecting…'}
									disabled={!state.waitingForRetry}
									onClick={() => send('Retry Pipeline')}
								/>
							}
						/>
					) : null}
					<PortList
						ports={state.ports}
						streams={state.streams}
						failed={state.pipelineError !== null}
					/>
					<Card title="Check each camera" variant="outline" intent="white">
						<Steps items={CHECK_STEPS} />
					</Card>
				</>
			) : null}
		</AppShell>
	);
}

function CameraStreams({
	streams,
	failed,
	empty,
}: { streams: string[]; failed: boolean; empty: boolean }) {
	const cameraTopics = useMemo(
		() => streams.filter((name) => !name.endsWith(LABEL_SUFFIX)),
		[streams],
	);
	// Each label belongs to its camera's panel only.
	const topicGroups = useMemo(
		() =>
			Object.fromEntries(
				streams.map((name) => [
					name,
					name.endsWith(LABEL_SUFFIX)
						? name.slice(0, -LABEL_SUFFIX.length)
						: name,
				]),
			),
		[streams],
	);
	if (empty) {
		return (
			<LoadingState
				title="No cameras to stream"
				subtitle="Turn the power off, connect a camera module to a port and start the app again."
			/>
		);
	}
	if (failed) {
		return <LoadingState title="Waiting for the cameras to start" />;
	}
	if (cameraTopics.length === 0) {
		return <LoadingState title="Starting the cameras" />;
	}
	// Remount when the camera set changes so the new topics open.
	return (
		<Streams
			key={cameraTopics.join(',')}
			defaultTopics={cameraTopics}
			topicGroups={topicGroups}
			topicSortingFunction={byPortName}
			numberOfColumns={cameraTopics.length > 2 ? 2 : cameraTopics.length}
			hideToolbar
		/>
	);
}

export default App;
