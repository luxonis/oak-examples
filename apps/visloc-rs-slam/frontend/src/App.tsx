import { Streams, useDaiConnection } from '@luxonis/depthai-viewer-common';
import { Alert, Badge, Card, Flex, SubLabel } from '@luxonis/ui-components';
import { useCallback, useEffect, useMemo, useState } from 'react';
import { AppShell, Steps } from './AppShell.tsx';
import { MapControls } from './MapControls.tsx';
import { type MapState, callSlamService } from './services.ts';

const TOPICS = [
	'Tracked image',
	'Tracked features',
	'Trajectories and landmarks',
];

function modeLabel(state: MapState | null) {
	if (!state) return 'Connecting';
	if (state.phase === 'restarting') {
		return state.next?.mode === 'localization'
			? `Restarting: localization in ${state.next.map}`
			: 'Restarting: mapping';
	}
	if (state.mode === 'localization') return `Localization in ${state.map}`;
	return state.map ? `Mapping, saved as ${state.map} on stop` : 'Mapping';
}

function App() {
	const connection = useDaiConnection();
	const [state, setState] = useState<MapState | null>(null);
	const topicGroups = useMemo(() => ({ images: 'Images', '3d': '3D' }), []);

	const refresh = useCallback(() => {
		if (!connection.connected) return;
		callSlamService<MapState>(connection.daiConnection, 'Map State')
			.then((reply) => {
				if (reply.ok) setState(reply);
			})
			.catch(() => {});
	}, [connection.connected, connection.daiConnection]);

	useEffect(() => {
		refresh();
		const interval = window.setInterval(refresh, 1000);
		return () => window.clearInterval(interval);
	}, [refresh]);

	const live = state?.live;
	const restarting = state?.phase !== 'running';

	return (
		<AppShell
			title="visloc-rs SLAM"
			status={
				<Badge
					intent={
						restarting
							? 'warning'
							: state?.mode === 'localization'
								? 'active'
								: 'gray'
					}
					variant="light"
					label={modeLabel(state)}
				/>
			}
			streams={<Streams defaultTopics={TOPICS} topicGroups={topicGroups} />}
		>
			{state?.notice ? (
				<Alert
					intent="error"
					title="Map not loaded"
					description={state.notice}
				/>
			) : null}
			{live?.failure ? (
				<Alert intent="error" title="SLAM stopped" description={live.failure} />
			) : null}

			<Card title="Status" variant="outline" intent="white">
				<Flex direction="column" gap="xs">
					<SubLabel text={live?.status ?? 'Waiting for the device'} />
					{state?.mode === 'mapping' && live?.keyframes != null ? (
						<SubLabel
							text={`${live.keyframes} keyframes, ${live.landmarks ?? 0} landmarks, ${live.loop_pairs ?? 0} loop pairs`}
						/>
					) : null}
				</Flex>
			</Card>

			<MapControls state={state} refresh={refresh} />

			<Card title="How to use" variant="outline" intent="white">
				<Steps
					items={[
						'Keep the device still for a second after start, then move it slowly through the area.',
						'Save the map under a name; mapping continues.',
						'Load a saved map: the app restarts and localizes in it.',
						'Back to mapping starts a new map.',
					]}
				/>
			</Card>
		</AppShell>
	);
}

export default App;
