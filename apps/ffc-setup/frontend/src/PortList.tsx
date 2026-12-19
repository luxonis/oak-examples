import { Badge, Card, NormalText, SubLabel } from '@luxonis/ui-components';
import type { Port, PortCamera } from './types.ts';

const KIND_LABELS: Record<PortCamera['kind'], string> = {
	color: 'Color',
	mono: 'Mono',
	tof: 'ToF',
	thermal: 'Thermal',
	other: 'Other',
};

export function PortList({ ports }: { ports: Port[] }) {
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
							{port.camera ? (
								<Badge
									intent={port.camera.streamable ? 'success' : 'warning'}
									label={port.camera.streamable ? 'Streaming' : 'Not streamed'}
								/>
							) : (
								<Badge intent="gray" label="Empty" />
							)}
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

function CameraDetails({ camera }: { camera: PortCamera }) {
	const megapixels = (camera.width * camera.height) / 1e6;
	return (
		<>
			<NormalText
				text={`${camera.sensor}, ${KIND_LABELS[camera.kind].toLowerCase()}${camera.module ? ` (${camera.module})` : ''}`}
			/>
			<SubLabel
				text={`${camera.width} × ${camera.height} (${megapixels >= 1 ? megapixels.toFixed(0) : megapixels.toFixed(1)} MP), ${camera.autofocus ? 'autofocus' : 'fixed focus'}, board port ${camera.port}`}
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
