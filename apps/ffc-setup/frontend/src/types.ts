export type PortCamera = {
	port: string;
	sensor: string;
	module: string | null;
	kind: 'color' | 'mono' | 'tof' | 'thermal' | 'other';
	width: number;
	height: number;
	autofocus: boolean;
	streamable: boolean;
	preview: { width: number; height: number; fps: number };
};

export type Port = {
	socket: string;
	camera: PortCamera | null;
};

export type SetupState = {
	device: { id: string; product: string; platform: string };
	ports: Port[];
	streams: string[];
	pipelineError: string | null;
	waitingForRetry: boolean;
};
