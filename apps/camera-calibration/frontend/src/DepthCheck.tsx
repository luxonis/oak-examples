import { useDaiConnection } from '@luxonis/depthai-viewer-common';
import { Button, Input, Progress } from '@luxonis/ui-components';
import {
	type PointerEvent,
	type ReactNode,
	useEffect,
	useId,
	useRef,
	useState,
} from 'react';
import { callService } from './api.ts';
import { Panel } from './panels.tsx';

type Point = [number, number];
type Roi = [number, number, number, number];
const DEPTH_VIEWS = {
	overlay: 'Overlay',
	camera: 'Camera',
	depth: 'Depth map',
} as const;
type DepthView = keyof typeof DEPTH_VIEWS;
type Preview = {
	jpeg?: string;
	frame?: string;
	size?: [number, number];
	medianCm?: number | null;
	validFraction?: number;
	error?: string;
};

const DEPTH_FRAME_MS = 1000 / 30;
const DEPTH_REPLY_MS = 1250;

const clamp = (x: number, min: number, max: number) =>
	Math.min(max, Math.max(min, x));

function pointer(e: PointerEvent<HTMLButtonElement>): Point {
	const r = e.currentTarget.getBoundingClientRect();
	return [
		clamp((e.clientX - r.left) / r.width, 0, 1),
		clamp((e.clientY - r.top) / r.height, 0, 1),
	];
}

function centered([x, y]: Point): Roi {
	const left = clamp(x - 0.1, 0, 0.8);
	const top = clamp(y - 0.1, 0, 0.8);
	return [left, top, left + 0.2, top + 0.2];
}

function selection(a: Point, b: Point): Roi {
	if (Math.abs(a[0] - b[0]) < 0.02 || Math.abs(a[1] - b[1]) < 0.02)
		return centered(b);
	return [
		Math.min(a[0], b[0]),
		Math.min(a[1], b[1]),
		Math.max(a[0], b[0]),
		Math.max(a[1], b[1]),
	];
}

export function useDepthCheck(report: string | null) {
	const { connected, daiConnection } = useDaiConnection();
	const [roi, setRoi] = useState<Roi>([0.35, 0.35, 0.65, 0.65]);
	const [draft, setDraft] = useState<Roi | null>(null);
	const [view, setView] = useState<DepthView>('overlay');
	const [result, setResult] = useState<{
		report: string;
		roi: Roi;
		view: DepthView;
		data: Preview;
	} | null>(null);

	useEffect(() => {
		if (!connected || report === null) return;
		let stale = false;
		let timer: number;
		let request = 0;
		let lastFrame: string | undefined;
		const load = () => {
			const current = ++request;
			const sentAt = performance.now();
			timer = window.setTimeout(load, DEPTH_REPLY_MS);
			callService<Preview>(
				daiConnection,
				'Depth Verification',
				{ roi, view, lastFrame },
				(data) => {
					if (stale || current !== request) return;
					window.clearTimeout(timer);
					if (data.jpeg || !data.frame || data.frame !== lastFrame) {
						setResult({ report, roi, view, data });
					}
					lastFrame = data.frame;
					timer = window.setTimeout(
						load,
						Math.max(0, DEPTH_FRAME_MS - (performance.now() - sentAt)),
					);
				},
			);
		};
		load();
		return () => {
			stale = true;
			window.clearTimeout(timer);
		};
	}, [connected, daiConnection, report, roi, view]);

	const data = connected && result?.report === report ? result.data : null;
	const current =
		data && !draft && result?.roi === roi && result.view === view ? data : null;
	return {
		connected,
		roi,
		setRoi,
		draft,
		setDraft,
		view,
		setView,
		data,
		current,
	};
}

type DepthCheckState = ReturnType<typeof useDepthCheck>;

export function DepthCheckMain({ depth }: { depth: DepthCheckState }) {
	const { connected, data, draft, roi, setDraft, setRoi } = depth;
	const start = useRef<Point | null>(null);
	const [x0, y0, x1, y1] = draft ?? roi;
	const [width, height] = data?.size ?? [640, 400];
	const ratio = width / height;

	return (
		<div className="cam-depth-stage">
			{data?.jpeg ? (
				<button
					className="cam-depth-image"
					type="button"
					style={{ aspectRatio: ratio, width: `min(100%, ${ratio * 100}cqh)` }}
					aria-label="Depth measurement area. Drag to select, or move the area with the arrow keys."
					onPointerDown={(e) => {
						if (e.button !== 0) return;
						start.current = pointer(e);
						setDraft(centered(start.current));
						e.currentTarget.setPointerCapture(e.pointerId);
					}}
					onPointerMove={(e) => {
						if (start.current) setDraft(selection(start.current, pointer(e)));
					}}
					onPointerUp={(e) => {
						if (start.current) setRoi(selection(start.current, pointer(e)));
						start.current = null;
						setDraft(null);
					}}
					onPointerCancel={() => {
						start.current = null;
						setDraft(null);
					}}
					onKeyDown={(e) => {
						const dx =
							e.key === 'ArrowLeft' ? -0.02 : e.key === 'ArrowRight' ? 0.02 : 0;
						const dy =
							e.key === 'ArrowUp' ? -0.02 : e.key === 'ArrowDown' ? 0.02 : 0;
						if (!dx && !dy) return;
						e.preventDefault();
						const w = roi[2] - roi[0];
						const h = roi[3] - roi[1];
						const x = clamp(roi[0] + dx, 0, 1 - w);
						const y = clamp(roi[1] + dy, 0, 1 - h);
						setRoi([x, y, x + w, y + h]);
					}}
				>
					<img
						src={`data:image/jpeg;base64,${data.jpeg}`}
						alt="Rectified stereo preview"
						draggable={false}
					/>
					<span
						className="cam-depth-roi"
						style={{
							left: `${x0 * 100}%`,
							top: `${y0 * 100}%`,
							width: `${(x1 - x0) * 100}%`,
							height: `${(y1 - y0) * 100}%`,
						}}
					/>
				</button>
			) : (
				<output>
					{connected
						? (data?.error ?? 'Waiting for stereo frames…')
						: 'Waiting for the device…'}
				</output>
			)}
		</div>
	);
}

export function DepthCheckSide({
	depth,
	onBack,
	children,
}: { depth: DepthCheckState; onBack: () => void; children: ReactNode }) {
	const { current, view, setView } = depth;
	const [reference, setReference] = useState('');
	const referenceId = useId();
	const measured = current?.medianCm;
	const quality =
		current?.validFraction === undefined
			? null
			: Math.round(current.validFraction * 100);
	const expected = Number(reference);
	const difference =
		measured != null && Number.isFinite(expected) && expected > 0
			? measured - expected
			: null;

	return (
		<Panel title="Depth verification">
			<div className="cam-depth-metrics">
				<dl>
					<dt>Median depth</dt>
					<dd className="cam-error-value">
						<strong>{measured == null ? '—' : measured.toFixed(1)}</strong>{' '}
						<span>cm</span>
					</dd>
				</dl>
				<dl className="cam-depth-valid">
					<dt>Valid depth pixels</dt>
					<dd>{quality === null ? '—' : `${quality}%`}</dd>
				</dl>
				{quality !== null && (
					<Progress aria-label="Valid depth pixels" value={quality} />
				)}
			</div>
			<p className="cam-section-description">
				{measured === null
					? 'Too few valid measurements. Select a textured object visible to both cameras.'
					: 'Drag a box over an object to measure it with the new stereo calibration.'}
			</p>
			<label className="cam-depth-reference" htmlFor={referenceId}>
				<span>Known distance (cm)</span>
				<Input
					id={referenceId}
					type="number"
					min={0}
					step="any"
					value={reference}
					onChange={(e) => setReference(e.target.value)}
					placeholder="Optional"
				/>
			</label>
			{difference !== null && (
				<dl className="cam-depth-valid">
					<dt>Difference</dt>
					<dd>
						{difference > 0 ? '+' : ''}
						{difference.toFixed(1)} cm
					</dd>
				</dl>
			)}
			<div className="cam-depth-views" aria-label="Depth preview">
				{(Object.keys(DEPTH_VIEWS) as DepthView[]).map((option) => (
					<Button
						key={option}
						variant={view === option ? 'filled' : 'outline'}
						intent={view === option ? 'active' : 'gray'}
						aria-pressed={view === option}
						onClick={() => setView(option)}
					>
						{DEPTH_VIEWS[option]}
					</Button>
				))}
			</div>
			{view !== 'camera' && (
				<p className="cam-section-description">
					Yellow is nearer and purple is farther.{' '}
					{view === 'overlay'
						? 'Grayscale areas have no valid depth.'
						: 'Dark areas have no valid depth.'}
				</p>
			)}
			{children}
			<Button variant="outline" intent="gray" onClick={onBack}>
				Back to results
			</Button>
		</Panel>
	);
}
