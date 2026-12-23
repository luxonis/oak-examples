import { Badge, Card, NormalText, SubLabel } from '@luxonis/ui-components';
import type { Port, PortCamera } from './types.ts';

const KIND_LABELS: Record<PortCamera['kind'], string> = {
	color: 'Color',
	mono: 'Mono',
	tof: 'ToF',
	thermal: 'Thermal',
	other: 'Other',
};

type PortListProps = {
	ports: Port[];
	streams: string[];
	failed: boolean;
};

export function PortList({ ports, streams, failed }: PortListProps) {
	const used = ports.filter((port) => port.camera !== null).length;

	return (
		<Card
			title="Camera ports"
			subtitle={`${used} of ${ports.length} ${ports.length === 1 ? 'port' : 'ports'} in use`}
			variant="outline"
			intent="white"
		>
			<ul className="port-list">
				{ports.map((port) => (
					<li key={port.socket} className="port-row">
						<div className="port-heading">
							<NormalText text={port.socket} weight="bold" />
							<PortStatus
								camera={port.camera}
								active={streams.includes(port.socket)}
								failed={failed}
							/>
						</div>
						{port.camera ? (
							<CameraDetails camera={port.camera} />
						) : (
							<SubLabel text="No camera module detected." />
						)}
					</li>
				))}
			</ul>
		</Card>
	);
}

type PortStatusProps = {
	camera: PortCamera | null;
	active: boolean;
	failed: boolean;
};

function PortStatus({ camera, active, failed }: PortStatusProps) {
	if (!camera) {
		return <Badge intent="gray" label="Empty" />;
	}
	if (!camera.streamable) {
		return <Badge intent="warning" label="Not supported" />;
	}
	if (failed) {
		return <Badge intent="error" label="Failed" />;
	}
	return active ? (
		<Badge intent="success" label="Streaming" />
	) : (
		<Badge intent="gray" label="Starting" />
	);
}

function CameraDetails({ camera }: { camera: PortCamera }) {
	const megapixels = (camera.width * camera.height) / 1e6;
	return (
		<>
			<NormalText
				text={`${camera.sensor}, ${KIND_LABELS[camera.kind].toLowerCase()}${camera.module ? ` (${camera.module})` : ''}`}
			/>
			<SubLabel
				text={`${camera.width} × ${camera.height} (${megapixels >= 1 ? megapixels.toFixed(0) : megapixels.toFixed(1)} MP), ${camera.autofocus ? 'autofocus' : 'fixed focus'}${camera.port ? `, board port ${camera.port}` : ''}`}
			/>
			{camera.streamable ? (
				<SubLabel
					text={`Preview ${camera.preview.width} × ${camera.preview.height} at ${camera.preview.fps} FPS`}
				/>
			) : (
				<SubLabel
					text={`This app does not stream ${KIND_LABELS[camera.kind]} sensors yet.`}
				/>
			)}
		</>
	);
}
