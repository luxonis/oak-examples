import { Button, Card, NormalText, SubLabel } from '@luxonis/ui-components';
import { useEffect, useRef, useState } from 'react';
import type { Matrix, Rig3D, Vec3 } from './api.ts';

const AXIS_COLORS = [
	'--lux-destructive',
	'--lux-success',
	'--lux-primary',
] as const;

const VIEWS = {
	Reset: [Math.PI - 0.55, -0.4],
	Top: [Math.PI, -Math.PI / 2 + 0.001],
	Front: [0, 0],
	Side: [Math.PI / 2, 0],
} as const;
type ViewName = keyof typeof VIEWS;
const RIG_MODES = ['New calibration', 'Stored EEPROM', 'Overlay'] as const;
type RigMode = (typeof RIG_MODES)[number];

interface ViewState {
	yaw: number;
	pitch: number;
	distance: number;
	pan: [number, number];
}

const home = (name: ViewName): ViewState => ({
	yaw: VIEWS[name][0],
	pitch: VIEWS[name][1],
	distance: 2.2,
	pan: [0, 0],
});

interface CameraFrame {
	name: string;
	pose: Matrix;
	aspect: number;
	dashed: boolean;
}

interface Scene {
	cameras: CameraFrame[];
	links: { a: Vec3; b: Vec3; label: string; dashed: boolean }[];
}

const apply = (m: Matrix, p: Vec3): Vec3 => [
	m[0][0] * p[0] + m[0][1] * p[1] + m[0][2] * p[2] + m[0][3],
	m[1][0] * p[0] + m[1][1] * p[1] + m[1][2] * p[2] + m[1][3],
	m[2][0] * p[0] + m[2][1] * p[1] + m[2][2] * p[2] + m[2][3],
];

const dist = (a: Vec3, b: Vec3) =>
	Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);

function sceneOf(base: Rig3D | null, calibrated: Rig3D | null): Scene {
	const cameras: CameraFrame[] = (base?.cameras ?? []).map((c) => ({
		name: c.name,
		pose: c.pose,
		aspect: c.height / Math.max(c.width, 1),
		dashed: false,
	}));
	const links: Scene['links'] = [];

	const addLinks = (rig: Rig3D, dashed: boolean) => {
		if (rig.cameras.length < 2) return;
		const ref =
			rig.cameras.find((c) => c.socket === rig.reference) ?? rig.cameras[0];
		const oRef = apply(ref.pose, [0, 0, 0]);
		for (const c of rig.cameras) {
			if (c.socket === ref.socket) continue;
			const oC = apply(c.pose, [0, 0, 0]);
			const d = dist(oRef, oC);
			if (d > 0.05) {
				links.push({
					a: oRef,
					b: oC,
					label: `${d.toFixed(1)} cm`,
					dashed,
				});
			}
		}
	};

	if (base) addLinks(base, false);

	if (calibrated) {
		for (const c of calibrated.cameras) {
			cameras.push({
				name: `${c.name} (new)`,
				pose: c.pose,
				aspect: c.height / Math.max(c.width, 1),
				dashed: true,
			});
		}
		addLinks(calibrated, true);
	}
	return { cameras, links };
}

const square = (pose: Matrix, w: number, h: number, z: number) =>
	[
		[-w, -h],
		[w, -h],
		[w, h],
		[-w, h],
	].map(([x, y]) => apply(pose, [x, y, z]));

function drawRig(
	canvas: HTMLCanvasElement,
	{ cameras, links }: Scene,
	v: ViewState,
) {
	const ctx = canvas.getContext('2d');
	if (!ctx || !canvas.width) return;
	const dpr = globalThis.devicePixelRatio || 1;
	const [width, height] = [canvas.width / dpr, canvas.height / dpr];
	ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
	ctx.clearRect(0, 0, width, height);
	const theme = getComputedStyle(canvas);
	const color = (name: string) => theme.getPropertyValue(name).trim();

	if (!cameras.length) {
		ctx.font = `13px ${theme.fontFamily}`;
		ctx.fillStyle = color('--lux-muted-foreground');
		ctx.textAlign = 'center';
		ctx.fillText('No camera extrinsics stored yet.', width / 2, height / 2);
		ctx.textAlign = 'start';
		return;
	}

	const origins = cameras.map((f) => apply(f.pose, [0, 0, 0]));
	const lo = [0, 1, 2].map((i) => Math.min(...origins.map((o) => o[i])));
	const hi = [0, 1, 2].map((i) => Math.max(...origins.map((o) => o[i])));
	const center = [0, 1, 2].map((i) => (lo[i] + hi[i]) / 2);
	const extent = Math.max(3, ...[0, 1, 2].map((i) => hi[i] - lo[i]));
	const axis = 0.22 * extent;

	const project = (p: Vec3): [number, number] => {
		const [x, y, z] = [0, 1, 2].map((i) => p[i] - center[i]);
		const x1 = Math.cos(v.yaw) * x + Math.sin(v.yaw) * z;
		const z1 = -Math.sin(v.yaw) * x + Math.cos(v.yaw) * z;
		const y2 = Math.cos(v.pitch) * y - Math.sin(v.pitch) * z1;
		const z2 = Math.sin(v.pitch) * y + Math.cos(v.pitch) * z1;
		const span = 0.65 * extent;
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
	const primary = color('--lux-primary');

	for (const l of links) {
		line(l.a, l.b, l.dashed ? primary : muted, 1.2, l.dashed);
		const mid: Vec3 = [
			(l.a[0] + l.b[0]) / 2,
			(l.a[1] + l.b[1]) / 2,
			(l.a[2] + l.b[2]) / 2,
		];
		label(mid, l.label, true, l.dashed ? 12 : -10);
	}

	for (const camera of cameras) {
		const origin = apply(camera.pose, [0, 0, 0]);
		const size = 0.65 * axis;
		const corners = square(
			camera.pose,
			0.75 * size,
			0.75 * size * camera.aspect,
			size,
		);
		ctx.globalAlpha = camera.dashed ? 0.06 : 0.12;
		ctx.fillStyle = primary;
		ctx.beginPath();
		for (const c of corners) ctx.lineTo(...project(c));
		ctx.fill();
		ctx.globalAlpha = 1;
		corners.forEach((c, j) => {
			line(origin, c, camera.dashed ? primary : muted, 1, camera.dashed);
			line(
				c,
				corners[(j + 1) % 4],
				camera.dashed ? primary : muted,
				1,
				camera.dashed,
			);
		});
		AXIS_COLORS.forEach((name, a) => {
			const end: Vec3 = [0, 0, 0];
			end[a] = axis;
			line(
				origin,
				apply(camera.pose, end),
				color(name),
				2.5,
				camera.dashed,
				true,
			);
		});
	}

	for (const camera of cameras) {
		label(
			apply(camera.pose, [0, 0, 0]),
			camera.name,
			false,
			camera.dashed ? 16 : -10,
		);
	}
	ctx.setLineDash([]);
}

export function RigView({
	stored,
	calibrated,
}: {
	stored: Rig3D;
	calibrated: Rig3D | null;
}) {
	const [selected, setSelected] = useState<RigMode | null>(null);
	const mode = calibrated ? (selected ?? 'New calibration') : 'Stored EEPROM';
	const canvasRef = useRef<HTMLCanvasElement>(null);
	const view = useRef(home('Reset'));
	const scene = useRef<Scene>({ cameras: [], links: [] });
	const drag = useRef<{ x: number; y: number; pan: boolean } | null>(null);
	scene.current = sceneOf(
		mode === 'New calibration' ? calibrated : stored,
		mode === 'Overlay' ? calibrated : null,
	);

	const redraw = () => {
		if (canvasRef.current) {
			drawRig(canvasRef.current, scene.current, view.current);
		}
	};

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
				<div className="flex flex-wrap items-center justify-between gap-2">
					<div className="flex flex-col">
						<NormalText text="3D Camera Rig" />
						<SubLabel
							text={
								mode === 'Overlay'
									? 'Stored EEPROM in solid lines. New calibration in dashed lines.'
									: `${mode} camera positions and optical axes.`
							}
						/>
					</div>
					<div className="flex flex-wrap gap-1">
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
					</div>
				</div>
			}
			variant="outline"
			intent="white"
			className="cam-rig-card flex min-h-0 flex-1 flex-col"
			contentClassName="relative flex min-h-0 flex-1 p-0"
		>
			{calibrated && (
				<div
					className="cam-rig-modes flex flex-wrap gap-1"
					aria-label="Calibration shown in 3D"
				>
					{RIG_MODES.map((option) => (
						<Button
							key={option}
							size="sm"
							aria-pressed={mode === option}
							variant={mode === option ? 'filled' : 'outline'}
							intent={mode === option ? 'active' : 'gray'}
							onClick={() => setSelected(option)}
						>
							{option}
						</Button>
					))}
				</div>
			)}
			<canvas
				ref={canvasRef}
				aria-label={`3D camera rig showing ${mode}`}
				className="cam-rig h-full w-full"
				onPointerDown={(e) => {
					e.currentTarget.setPointerCapture(e.pointerId);
					drag.current = { x: e.clientX, y: e.clientY, pan: e.shiftKey };
				}}
				onPointerMove={(e) => {
					if (!drag.current) return;
					const [dx, dy] = [
						e.clientX - drag.current.x,
						e.clientY - drag.current.y,
					];
					drag.current = { ...drag.current, x: e.clientX, y: e.clientY };
					const v = view.current;
					if (drag.current.pan) {
						v.pan = [v.pan[0] + dx, v.pan[1] + dy];
					} else {
						v.yaw -= dx * 0.01;
						v.pitch = Math.max(
							-Math.PI / 2 + 0.01,
							Math.min(Math.PI / 2 - 0.01, v.pitch + dy * 0.01),
						);
					}
					redraw();
				}}
				onPointerUp={() => {
					drag.current = null;
				}}
			/>
			<div className="cam-rig-hint">
				<SubLabel text="Drag to orbit, shift-drag to pan, scroll to zoom" />
			</div>
		</Card>
	);
}
