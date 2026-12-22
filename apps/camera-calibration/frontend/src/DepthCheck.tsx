import { useDaiConnection } from '@luxonis/depthai-viewer-common';
import { type PointerEvent, useEffect, useRef, useState } from 'react';
import { callService } from './api.ts';
import { Panel } from './panels.tsx';

type Point = [number, number];
type Roi = [number, number, number, number];
type Preview = {
	jpeg?: string;
	medianCm?: number | null;
	validFraction?: number;
	error?: string;
};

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

export function DepthCheck() {
	const { connected, daiConnection } = useDaiConnection();
	const [roi, setRoi] = useState<Roi>([0.35, 0.35, 0.65, 0.65]);
	const [draft, setDraft] = useState<Roi | null>(null);
	const [result, setResult] = useState<{ roi: Roi; data: Preview } | null>(
		null,
	);
	const [reference, setReference] = useState('');
	const start = useRef<Point | null>(null);

	useEffect(() => {
		if (!connected) return;
		let stale = false;
		let pending = false;
		const load = () => {
			if (pending) return;
			pending = true;
			callService<Preview>(
				daiConnection,
				'Depth Verification',
				{ roi },
				(data) => {
					pending = false;
					if (!stale) setResult({ roi, data });
				},
			);
		};
		load();
		const timer = window.setInterval(load, 700);
		return () => {
			stale = true;
			window.clearInterval(timer);
		};
	}, [connected, daiConnection, roi]);

	const data = result?.data;
	const current = connected && !draft && result?.roi === roi ? data : null;
	const measured = current?.medianCm;
	const expected = Number(reference);
	const [x0, y0, x1, y1] = draft ?? roi;

	return (
		<div className="cam-results-main">
			<Panel title="Live depth verification">
				<p className="cam-section-description">
					Aim at a textured object. Drag a box on the live image to measure its
					distance using the new stereo calibration.
				</p>
				<div className="cam-depth-metrics">
					<div>
						<p>Median depth in selection</p>
						<div className="cam-error-value">
							<strong>{measured == null ? '—' : measured.toFixed(1)}</strong>{' '}
							<span>cm</span>
						</div>
					</div>
					<div>
						<p>Valid depth pixels</p>
						<b>
							{current?.validFraction === undefined
								? '—'
								: `${Math.round(current.validFraction * 100)}%`}
						</b>
					</div>
					<label>
						<span>Known distance (cm)</span>
						<input
							type="number"
							min="0"
							step="any"
							value={reference}
							onChange={(e) => setReference(e.target.value)}
							placeholder="Optional"
						/>
					</label>
					{measured != null && expected > 0 && (
						<div>
							<p>Difference</p>
							<b>{(measured - expected).toFixed(1)} cm</b>
						</div>
					)}
				</div>
				{data?.jpeg && (
					<button
						className="cam-depth-image"
						type="button"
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
								e.key === 'ArrowLeft'
									? -0.02
									: e.key === 'ArrowRight'
										? 0.02
										: 0;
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
							alt="Rectified camera preview with depth in color"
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
				)}
				<p className="cam-section-description">
					{!connected
						? 'Waiting for the device…'
						: (data?.error ??
							(current?.medianCm === null
								? 'Too few valid measurements in this area. Try a textured surface visible to both cameras.'
								: data?.jpeg
									? 'Areas with no valid depth remain grayscale.'
									: 'Waiting for the first stereo frame…'))}
				</p>
			</Panel>
		</div>
	);
}
