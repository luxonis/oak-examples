import { Button, Card, NormalText, SubLabel } from '@luxonis/ui-components';
import { useEffect, useRef } from 'react';
import { AXIS_COLORS } from './Chart.tsx';
import type { CalibrationResult, Matrix, Rig, Vec3 } from './api.ts';

const VIEWS = {
	Reset: [Math.PI - 0.6, -0.45],
	Top: [Math.PI, -Math.PI / 2 + 0.001],
	Front: [0, 0],
	Side: [Math.PI / 2, 0],
} as const;
type ViewName = keyof typeof VIEWS;

interface View {
	yaw: number;
	pitch: number;
	distance: number;
	pan: [number, number];
}

const home = (name: ViewName): View => ({
	yaw: VIEWS[name][0],
	pitch: VIEWS[name][1],
	distance: 2.2,
	pan: [0, 0],
});

/** Poses are 4x4 in the reference camera frame, cm. */
interface Scene {
	cameras: { name: string; pose: Matrix; aspect: number }[];
	imus: { name: string; pose: Matrix; dashed: boolean }[];
}

function sceneOf(rig: Rig, result: CalibrationResult | null): Scene {
	const imus: Scene['imus'] = [];
	if (rig.imu) imus.push({ name: 'IMU', pose: rig.imu, dashed: false });
	// After flashing, the stored pose is the new one.
	if (result && !result.flashed) {
		const pose = result.rotation.map((row, i) => [
			...row,
			result.translationCm[i],
		]);
		imus.push({ name: 'IMU new', pose: [...pose, [0, 0, 0, 1]], dashed: true });
	}
	return {
		cameras: rig.cameras.map((c) => ({
			name: c.name,
			pose: c.pose,
			aspect: c.height / c.width,
		})),
		imus,
	};
}

const apply = (m: Matrix, p: Vec3) =>
	[0, 1, 2].map(
		(i) => m[i][0] * p[0] + m[i][1] * p[1] + m[i][2] * p[2] + m[i][3],
	) as Vec3;

const square = (pose: Matrix, w: number, h: number, z: number) =>
	[
		[-w, -h],
		[w, -h],
		[w, h],
		[-w, h],
	].map(([x, y]) => apply(pose, [x, y, z]));

function drawRig(canvas: HTMLCanvasElement, { cameras, imus }: Scene, v: View) {
	const ctx = canvas.getContext('2d');
	if (!ctx || !canvas.width) return;
	const dpr = globalThis.devicePixelRatio || 1;
	const [width, height] = [canvas.width / dpr, canvas.height / dpr];
	ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
	ctx.clearRect(0, 0, width, height);
	const theme = getComputedStyle(canvas);
	const color = (name: string) => theme.getPropertyValue(name).trim();

	const origins = [...cameras, ...imus].map((f) => apply(f.pose, [0, 0, 0]));
	const lo = [0, 1, 2].map((i) => Math.min(...origins.map((o) => o[i])));
	const hi = [0, 1, 2].map((i) => Math.max(...origins.map((o) => o[i])));
	const center = [0, 1, 2].map((i) => (lo[i] + hi[i]) / 2);
	const extent = Math.max(2, ...[0, 1, 2].map((i) => hi[i] - lo[i]));
	const axis = 0.22 * extent;

	// Camera frame (x right, y down, z forward), turned by yaw and pitch, in perspective.
	const project = (p: Vec3): [number, number] => {
		const [x, y, z] = [0, 1, 2].map((i) => p[i] - center[i]);
		const x1 = Math.cos(v.yaw) * x + Math.sin(v.yaw) * z;
		const z1 = -Math.sin(v.yaw) * x + Math.cos(v.yaw) * z;
		const y2 = Math.cos(v.pitch) * y - Math.sin(v.pitch) * z1;
		const z2 = Math.sin(v.pitch) * y + Math.cos(v.pitch) * z1;
		const span = 0.62 * extent;
		const k =
			(0.9 * Math.min(width, height)) /
			Math.max(v.distance * span - z2, 0.05 * span);
		return [width / 2 + v.pan[0] - x1 * k, height / 2 + v.pan[1] + y2 * k];
	};
	const line = (
		a: Vec3,
		b: Vec3,
		stroke: string,
		lineWidth: number,
		dashed = false,
		arrow = false,
	) => {
		const [p, q] = [project(a), project(b)];
		ctx.strokeStyle = stroke;
		ctx.fillStyle = stroke;
		ctx.lineWidth = lineWidth;
		ctx.setLineDash(dashed ? [5, 4] : []);
		ctx.beginPath();
		ctx.moveTo(...p);
		ctx.lineTo(...q);
		ctx.stroke();
		if (!arrow) return;
		const angle = Math.atan2(q[1] - p[1], q[0] - p[0]);
		ctx.beginPath();
		ctx.moveTo(...q);
		for (const turn of [-0.4, 0.4]) {
			ctx.lineTo(
				q[0] - 8 * Math.cos(angle + turn),
				q[1] - 8 * Math.sin(angle + turn),
			);
		}
		ctx.fill();
	};
	const axes = (pose: Matrix, dashed: boolean) =>
		AXIS_COLORS.forEach((name, a) => {
			const end: Vec3 = [0, 0, 0];
			end[a] = axis;
			line(
				apply(pose, [0, 0, 0]),
				apply(pose, end),
				color(name),
				2.5,
				dashed,
				true,
			);
		});
	const label = (p: Vec3, text: string, small: boolean, dy: number) => {
		const [x, y] = project(p);
		ctx.font = `${small ? '' : '600 '}12px ${theme.fontFamily}`;
		ctx.textBaseline = 'middle';
		ctx.globalAlpha = 0.85;
		ctx.fillStyle = color('--lux-background');
		ctx.fillRect(x + 7, y + dy - 8, ctx.measureText(text).width + 4, 16);
		ctx.globalAlpha = 1;
		ctx.fillStyle = color(
			small ? '--lux-muted-foreground' : '--lux-foreground',
		);
		ctx.fillText(text, x + 9, y + dy);
	};

	const muted = color('--lux-muted-foreground');
	for (const camera of cameras) {
		const origin = apply(camera.pose, [0, 0, 0]);
		const size = 0.6 * axis;
		const corners = square(
			camera.pose,
			0.75 * size,
			0.75 * size * camera.aspect,
			size,
		);
		ctx.globalAlpha = 0.1;
		ctx.fillStyle = color('--lux-primary');
		ctx.beginPath();
		for (const c of corners) ctx.lineTo(...project(c));
		ctx.fill();
		ctx.globalAlpha = 1;
		corners.forEach((c, j) => {
			line(origin, c, muted, 1);
			line(c, corners[(j + 1) % 4], muted, 1);
		});
		axes(camera.pose, false);
	}
	for (const imu of imus) {
		const box = square(imu.pose, 0.15 * axis, 0.15 * axis, 0);
		box.forEach((c, j) =>
			line(c, box[(j + 1) % 4], color('--lux-foreground'), 1.5, imu.dashed),
		);
		axes(imu.pose, imu.dashed);
		// The distance from the camera that holds the extrinsics.
		const origin = apply(imu.pose, [0, 0, 0]);
		line([0, 0, 0], origin, muted, 1, true);
		label(
			origin.map((x) => x / 2) as Vec3,
			`${Math.hypot(...origin).toFixed(1)} cm`,
			true,
			-9,
		);
	}
	for (const camera of cameras) {
		label(apply(camera.pose, [0, 0, 0]), camera.name, false, -9);
	}
	// IMU names go below the point, since an IMU often sits next to a camera.
	for (const imu of imus) {
		label(apply(imu.pose, [0, 0, 0]), imu.name, false, imu.dashed ? 25 : 9);
	}
	ctx.setLineDash([]);
}

/** Camera and IMU coordinate frames from the calibration, drawn in 3D: x red, y green, z blue. */
export function RigView({
	rig,
	result,
}: { rig: Rig; result: CalibrationResult | null }) {
	const canvasRef = useRef<HTMLCanvasElement>(null);
	const view = useRef(home('Reset'));
	const scene = useRef(sceneOf(rig, result));
	const drag = useRef<{ x: number; y: number; pan: boolean } | null>(null);
	scene.current = sceneOf(rig, result);
	const redraw = () => {
		if (canvasRef.current) {
			drawRig(canvasRef.current, scene.current, view.current);
		}
	};

	// After every render: the state arrives ten times a second and drawing is cheap.
	useEffect(redraw);

	useEffect(() => {
		const canvas = canvasRef.current;
		if (!canvas) return;
		const resize = new ResizeObserver(() => {
			const { width, height } = canvas.getBoundingClientRect();
			const dpr = globalThis.devicePixelRatio || 1;
			canvas.width = width * dpr;
			canvas.height = height * dpr;
			drawRig(canvas, scene.current, view.current);
		});
		resize.observe(canvas);
		const zoom = (e: WheelEvent) => {
			e.preventDefault();
			const v = view.current;
			v.distance = Math.min(
				20,
				Math.max(0.8, v.distance * Math.exp(e.deltaY * 0.0012)),
			);
			drawRig(canvas, scene.current, v);
		};
		canvas.addEventListener('wheel', zoom, { passive: false });
		return () => {
			resize.disconnect();
			canvas.removeEventListener('wheel', zoom);
		};
	}, []);

	return (
		<Card
			title={
				<span className="flex items-baseline gap-1">
					<NormalText text="Frames" />
					<SubLabel text={`(stored, in ${rig.reference})`} />
				</span>
			}
			variant="outline"
			intent="white"
			className="imu-rig-card flex min-h-0 min-w-0 flex-1 flex-col"
			contentClassName="relative flex min-h-0 flex-1 flex-col p-2"
			headerClassName="px-4 py-2"
			actions={
				<span className="flex gap-1">
					{(Object.keys(VIEWS) as ViewName[]).map((name) => (
						<Button
							key={name}
							size="sm"
							variant="outline"
							intent="gray"
							onClick={() => {
								view.current = home(name);
								redraw();
							}}
						>
							{name}
						</Button>
					))}
				</span>
			}
		>
			<canvas
				ref={canvasRef}
				className="imu-rig min-h-0 w-full flex-1"
				aria-label="3D view of the camera and IMU coordinate frames"
				onPointerDown={(e) => {
					drag.current = {
						x: e.clientX,
						y: e.clientY,
						pan: e.button === 2 || e.shiftKey,
					};
					e.currentTarget.setPointerCapture(e.pointerId);
				}}
				onPointerMove={(e) => {
					const d = drag.current;
					if (!d) return;
					const v = view.current;
					const [dx, dy] = [e.clientX - d.x, e.clientY - d.y];
					[d.x, d.y] = [e.clientX, e.clientY];
					if (d.pan) {
						v.pan = [v.pan[0] + dx, v.pan[1] + dy];
					} else {
						v.yaw -= dx * 0.008;
						v.pitch = Math.max(-1.56, Math.min(1.56, v.pitch - dy * 0.008));
					}
					redraw();
				}}
				onPointerUp={() => {
					drag.current = null;
				}}
				onContextMenu={(e) => e.preventDefault()}
			/>
			<SubLabel
				className="imu-rig-hint"
				text={
					rig.imu || result
						? 'Drag to turn, shift-drag to move, scroll to zoom. x red, y green, z blue.'
						: 'No IMU extrinsics stored on the device yet.'
				}
			/>
		</Card>
	);
}
