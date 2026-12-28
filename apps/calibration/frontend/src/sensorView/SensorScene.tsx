/**
 * 3D view of the camera poses, adapted from the DepthAI Viewer's Sensor View
 * (`FfcCalibrationScene` in luxonis/depthai-web-viewer).
 *
 * The scene uses the reference camera's frame as is: centimeters, X right, Y down, Z forward.
 * Both frames are right-handed, so the rig is drawn without mirroring; the 3D camera's up
 * vector is -Y so that up on screen is up on the rig. The view starts above and behind it.
 */
import { readCanvasColor } from '@luxonis/depthai-viewer-common/visualizer';
import { Button, NormalText } from '@luxonis/ui-components';
import { useEffect, useRef, useState } from 'react';
import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { TransformControls } from 'three/examples/jsm/controls/TransformControls.js';
import {
	type RotationRows,
	type Vector,
	matrixToRows,
	rowsToMatrix,
} from './poseMath.ts';

export type Intrinsics = {
	fx: number;
	fy: number;
	cx: number;
	cy: number;
	width: number;
	height: number;
};

export type SceneCamera = {
	id: string;
	position: Vector;
	rotation: RotationRows;
	intrinsics: Intrinsics | null;
	/** False for a camera shown at a placeholder position; it gets no view cone. */
	measured: boolean;
	color: string;
};

export type TransformMode = 'translate' | 'rotate';

type SensorSceneProps = {
	cameras: SceneCamera[];
	selectedId: string | null;
	onSelect: (id: string) => void;
	/** The camera with drag handles, or null for none. */
	editableId: string | null;
	transformMode: TransformMode;
	onMove: (id: string, position: Vector) => void;
	onRotate: (id: string, rotation: RotationRows) => void;
};

type SceneUpdates = {
	setCameras: (cameras: SceneCamera[]) => void;
	setEditing: (id: string | null, mode: TransformMode) => void;
	setSelected: (id: string | null) => void;
};

const BOARD_SIZE_CM = 2.5;
const BOARD_THICKNESS_CM = 0.16;
const LENS_DIAMETER_CM = 1;
const LENS_HEIGHT_CM = 0.4;
const LABEL_WIDTH = 0.16;
const LABEL_HEIGHT = 0.04;
const LABEL_OFFSET_CM = 2.2;
const LABEL_STAGGER_CM = 0.85;
const MIN_CONE_LENGTH_CM = 3;
const MAX_CONE_LENGTH_CM = 8;
const CONE_TO_SPAN_RATIO = 0.4;
const MIN_GRID_SIZE_CM = 40;
const GRID_MARGIN_CM = 10;
const GRID_CELL_CM = 2;
const MAX_GRID_DIVISIONS = 100;
const FALLBACK_FOV_DEG = { horizontal: 70, vertical: 45 };
const VIEW_DIRECTION = new THREE.Vector3(24, -18, -26).normalize();

/** A theme color for the canvas, which cannot use CSS variables itself. */
export function themeColor(variable: string) {
	return getComputedStyle(document.documentElement)
		.getPropertyValue(variable)
		.trim();
}

function disposeObjects(root: THREE.Object3D) {
	const geometries = new Set<THREE.BufferGeometry>();
	const materials = new Set<THREE.Material>();
	const textures = new Set<THREE.Texture>();
	root.traverse((object) => {
		if (
			object instanceof THREE.Mesh ||
			object instanceof THREE.Line ||
			object instanceof THREE.Sprite
		) {
			geometries.add(object.geometry);
			for (const material of Array.isArray(object.material)
				? object.material
				: [object.material]) {
				materials.add(material);
				if (material instanceof THREE.SpriteMaterial && material.map) {
					textures.add(material.map);
				}
			}
		}
	});
	for (const texture of textures) texture.dispose();
	for (const material of materials) material.dispose();
	for (const geometry of geometries) geometry.dispose();
}

function createViewCone(
	camera: SceneCamera,
	color: string,
	lensFrontZ: number,
	length: number,
) {
	const intrinsics = camera.intrinsics;
	const halfWidth = Math.tan(
		THREE.MathUtils.degToRad(FALLBACK_FOV_DEG.horizontal / 2),
	);
	const halfHeight = Math.tan(
		THREE.MathUtils.degToRad(FALLBACK_FOV_DEG.vertical / 2),
	);
	const left =
		(intrinsics ? -intrinsics.cx / intrinsics.fx : -halfWidth) * length;
	const right =
		(intrinsics
			? (intrinsics.width - intrinsics.cx) / intrinsics.fx
			: halfWidth) * length;
	const top =
		(intrinsics ? -intrinsics.cy / intrinsics.fy : -halfHeight) * length;
	const bottom =
		(intrinsics
			? (intrinsics.height - intrinsics.cy) / intrinsics.fy
			: halfHeight) * length;
	const farZ = lensFrontZ + length;
	const apex = [0, 0, lensFrontZ];
	const corners = [
		[left, top, farZ],
		[right, top, farZ],
		[right, bottom, farZ],
		[left, bottom, farZ],
	];

	const surface = new THREE.BufferGeometry();
	surface.setAttribute(
		'position',
		new THREE.BufferAttribute(
			new Float32Array([...apex, ...corners.flat()]),
			3,
		),
	);
	surface.setIndex([0, 1, 2, 0, 2, 3, 0, 3, 4, 0, 4, 1]);
	surface.computeVertexNormals();

	const edges = new THREE.BufferGeometry();
	edges.setAttribute(
		'position',
		new THREE.BufferAttribute(
			new Float32Array(
				corners.flatMap((corner, index) => [
					...apex,
					...corner,
					...corner,
					...corners[(index + 1) % corners.length],
				]),
			),
			3,
		),
	);

	const group = new THREE.Group();
	group.add(
		new THREE.Mesh(
			surface,
			new THREE.MeshBasicMaterial({
				color,
				depthWrite: false,
				opacity: 0.14,
				side: THREE.DoubleSide,
				transparent: true,
			}),
		),
	);
	group.add(
		new THREE.LineSegments(
			edges,
			new THREE.LineBasicMaterial({ color, opacity: 0.7, transparent: true }),
		),
	);
	return group;
}

function highlight(color: string, selected: boolean) {
	const result = new THREE.Color(color);
	if (selected) result.lerp(new THREE.Color(0xffffff), 0.25);
	return result;
}

function drawLabel(
	context: CanvasRenderingContext2D,
	name: string,
	color: THREE.Color,
	selected: boolean,
) {
	const { canvas } = context;
	const borderWidth = selected ? 8 : 6;
	const background = themeColor('--lux-hud');
	const foreground = themeColor('--lux-hud-foreground');
	context.clearRect(0, 0, canvas.width, canvas.height);
	context.fillStyle = selected ? `#${color.getHexString()}` : background;
	context.fillRect(2, 2, canvas.width - 4, canvas.height - 4);
	context.strokeStyle = selected ? foreground : `#${color.getHexString()}`;
	context.lineWidth = borderWidth;
	context.strokeRect(
		borderWidth / 2,
		borderWidth / 2,
		canvas.width - borderWidth,
		canvas.height - borderWidth,
	);
	context.fillStyle = foreground;
	context.font = '600 28px sans-serif';
	context.textAlign = 'center';
	context.textBaseline = 'middle';
	context.fillText(name, canvas.width / 2, canvas.height / 2);
}

function createLabel(name: string, color: THREE.Color, selected: boolean) {
	const canvas = document.createElement('canvas');
	canvas.width = 256;
	canvas.height = 64;
	const context = canvas.getContext('2d');
	if (!context) return null;
	drawLabel(context, name, color, selected);
	const texture = new THREE.CanvasTexture(canvas);
	texture.colorSpace = THREE.SRGBColorSpace;
	const label = new THREE.Sprite(
		new THREE.SpriteMaterial({
			map: texture,
			depthTest: false,
			sizeAttenuation: false,
		}),
	);
	// Own the geometry so disposing this scene cannot affect another scene's sprites.
	label.geometry = label.geometry.clone();
	label.userData.name = name;
	label.scale.set(LABEL_WIDTH, LABEL_HEIGHT, 1);
	label.renderOrder = 1000;
	return label;
}

function updateLabel(
	label: THREE.Sprite,
	color: THREE.Color,
	selected: boolean,
) {
	const material = label.material;
	const context = (
		material.map?.image as HTMLCanvasElement | undefined
	)?.getContext('2d');
	if (!material.map || !context) return;
	drawLabel(context, String(label.userData.name), color, selected);
	material.map.needsUpdate = true;
}

function radiusFrom(bounds: THREE.Box3, point: THREE.Vector3) {
	let radius = 0;
	for (const x of [bounds.min.x, bounds.max.x]) {
		for (const y of [bounds.min.y, bounds.max.y]) {
			for (const z of [bounds.min.z, bounds.max.z]) {
				radius = Math.max(radius, point.distanceTo(new THREE.Vector3(x, y, z)));
			}
		}
	}
	return radius;
}

export function SensorScene({
	cameras,
	selectedId,
	onSelect,
	editableId,
	transformMode,
	onMove,
	onRotate,
}: SensorSceneProps) {
	const containerRef = useRef<HTMLDivElement | null>(null);
	const updatesRef = useRef<SceneUpdates | null>(null);
	const callbacks = useRef({ onSelect, onMove, onRotate });
	callbacks.current = { onSelect, onMove, onRotate };
	const selectedRef = useRef(selectedId);
	selectedRef.current = selectedId;
	const [graphicsUnavailable, setGraphicsUnavailable] = useState(false);
	const [generation, setGeneration] = useState(0);

	// biome-ignore lint/correctness/useExhaustiveDependencies: Reload 3D view recreates the renderer; the effects below apply ordinary updates.
	useEffect(() => {
		const container = containerRef.current;
		if (!container) return;

		const scene = new THREE.Scene();
		const background = new THREE.Color(readCanvasColor());
		scene.background = background;
		const camera = new THREE.PerspectiveCamera(45, 1, 0.1, 5000);
		// Y points down on the rig. Set before OrbitControls, which reads it once.
		camera.up.set(0, -1, 0);

		let renderer: THREE.WebGLRenderer;
		try {
			renderer = new THREE.WebGLRenderer({ antialias: true });
		} catch (error) {
			console.error('Unable to create the sensor view renderer', error);
			setGraphicsUnavailable(true);
			return;
		}
		setGraphicsUnavailable(false);
		renderer.setPixelRatio(window.devicePixelRatio);
		// Keep the canvas from setting the layout height.
		renderer.domElement.className = 'absolute inset-0';
		container.appendChild(renderer.domElement);

		const controls = new OrbitControls(camera, renderer.domElement);
		controls.enableDamping = true;
		scene.add(new THREE.AmbientLight(0xffffff, 0.7));
		const light = new THREE.DirectionalLight(0xffffff, 0.8);
		light.position.set(100, -180, -120);
		scene.add(light);

		const content = new THREE.Group();
		scene.add(content);
		const models = new Map<string, THREE.Group>();
		const labels = new Map<string, THREE.Sprite>();
		const labelOffsets = new Map<string, number>();
		const materials = new Map<string, THREE.MeshStandardMaterial[]>();
		const colors = new Map<string, string>();
		const pickable = new Map<THREE.Object3D, string>();

		const transform = new TransformControls(camera, renderer.domElement);
		transform.setSpace('world');
		scene.add(transform.getHelper());
		transform.addEventListener('dragging-changed', (event) => {
			controls.enabled = !event.value;
		});

		const placeLabel = (id: string, label: THREE.Sprite) => {
			const model = models.get(id);
			if (!model) return;
			label.position.copy(model.position);
			label.position.y -= labelOffsets.get(id) ?? LABEL_OFFSET_CM;
		};

		const setSelected = (id: string | null) => {
			for (const [cameraId, cameraColor] of colors) {
				const [board, lens] = materials.get(cameraId) ?? [];
				if (!board || !lens) continue;
				const selected = cameraId === id;
				const color = highlight(cameraColor, selected);
				board.color.copy(color);
				lens.emissive = selected ? color : new THREE.Color(0x000000);
				lens.emissiveIntensity = selected ? 0.3 : 0;
				const label = labels.get(cameraId);
				if (label) updateLabel(label, color, selected);
			}
		};

		const setCameras = (sceneCameras: SceneCamera[]) => {
			transform.detach();
			disposeObjects(content);
			content.clear();
			for (const map of [
				models,
				labels,
				labelOffsets,
				materials,
				colors,
				pickable,
			]) {
				map.clear();
			}

			const positions = sceneCameras.map((item) => item.position);
			const span = Math.max(
				...positions.flatMap((a) =>
					positions.map((b) => Math.hypot(a.x - b.x, a.y - b.y, a.z - b.z)),
				),
				BOARD_SIZE_CM * 2,
			);
			const coneLength = Math.min(
				Math.max(span * CONE_TO_SPAN_RATIO, MIN_CONE_LENGTH_CM),
				MAX_CONE_LENGTH_CM,
			);
			const xs = [0, ...positions.map((position) => position.x)];
			const zs = [0, ...positions.map((position) => position.z)];
			const gridExtent =
				Math.max(...xs.map(Math.abs), ...zs.map(Math.abs)) * 2 +
				GRID_MARGIN_CM * 2;
			const gridSize = Math.max(
				MIN_GRID_SIZE_CM,
				Math.ceil(gridExtent / GRID_MARGIN_CM) * GRID_MARGIN_CM,
			);
			const grid = new THREE.GridHelper(
				gridSize,
				Math.min(Math.round(gridSize / GRID_CELL_CM), MAX_GRID_DIVISIONS),
				themeColor('--lux-chart-axis'),
				themeColor('--lux-chart-grid'),
			);
			// The grid is the plane through the reference camera, seen from above.
			content.add(grid);

			const topColor = themeColor('--lux-hud-foreground');
			for (const [index, item] of sceneCameras.entries()) {
				const selected = item.id === selectedRef.current;
				const color = highlight(item.color, selected);
				const board = new THREE.MeshStandardMaterial({
					color,
					roughness: 0.45,
				});
				const lens = new THREE.MeshStandardMaterial({
					color: 0x111827,
					emissive: selected ? color : new THREE.Color(0x000000),
					emissiveIntensity: selected ? 0.3 : 0,
					metalness: 0.25,
					roughness: 0.3,
				});
				const model = new THREE.Group();
				model.position.set(item.position.x, item.position.y, item.position.z);
				model.quaternion.setFromRotationMatrix(rowsToMatrix(item.rotation));
				content.add(model);

				const boardMesh = new THREE.Mesh(
					new THREE.BoxGeometry(
						BOARD_SIZE_CM,
						BOARD_SIZE_CM,
						BOARD_THICKNESS_CM,
					),
					board,
				);
				const lensMesh = new THREE.Mesh(
					new THREE.CylinderGeometry(
						LENS_DIAMETER_CM / 2,
						LENS_DIAMETER_CM / 2,
						LENS_HEIGHT_CM,
						32,
					),
					lens,
				);
				lensMesh.rotation.x = Math.PI / 2;
				lensMesh.position.z = BOARD_THICKNESS_CM / 2 + LENS_HEIGHT_CM / 2;
				// A tab on the camera's top edge (-Y) shows which way is up in its image.
				const topTab = new THREE.Mesh(
					new THREE.BoxGeometry(0.7, 0.3, 0.35),
					new THREE.MeshBasicMaterial({ color: topColor }),
				);
				topTab.position.y = -(BOARD_SIZE_CM / 2 + 0.15);
				model.add(boardMesh, lensMesh, topTab);
				if (item.measured) {
					model.add(
						createViewCone(
							item,
							item.color,
							BOARD_THICKNESS_CM / 2 + LENS_HEIGHT_CM,
							coneLength,
						),
					);
				}

				models.set(item.id, model);
				labelOffsets.set(
					item.id,
					LABEL_OFFSET_CM + (index % 3) * LABEL_STAGGER_CM,
				);
				materials.set(item.id, [board, lens]);
				colors.set(item.id, item.color);
				pickable.set(boardMesh, item.id);
				pickable.set(lensMesh, item.id);
				const label = createLabel(item.id, color, selected);
				if (label) {
					placeLabel(item.id, label);
					content.add(label);
					labels.set(item.id, label);
					pickable.set(label, item.id);
				}
			}
			resize();
		};

		const setEditing = (id: string | null, mode: TransformMode) => {
			transform.setMode(mode);
			const model = id ? models.get(id) : undefined;
			if (model) transform.attach(model);
			else transform.detach();
		};

		const handleDragEnd = () => {
			const model = transform.object;
			const id = [...models].find(([, candidate]) => candidate === model)?.[0];
			if (!model || !id) return;
			if (transform.mode === 'translate') {
				const { x, y, z } = model.position;
				callbacks.current.onMove(id, { x, y, z });
				return;
			}
			callbacks.current.onRotate(
				id,
				matrixToRows(
					new THREE.Matrix4().makeRotationFromQuaternion(model.quaternion),
				),
			);
		};
		transform.addEventListener('mouseUp', handleDragEnd);

		let viewInitialized = false;
		const resize = () => {
			const { clientWidth, clientHeight } = container;
			if (clientWidth === 0 || clientHeight === 0) return;
			renderer.setSize(clientWidth, clientHeight);
			camera.aspect = clientWidth / clientHeight;
			if (!viewInitialized && models.size > 0) {
				const bounds = new THREE.Box3();
				for (const model of models.values()) bounds.expandByObject(model);
				const target = bounds.getCenter(new THREE.Vector3());
				const radius = Math.max(radiusFrom(bounds, target), BOARD_SIZE_CM);
				const verticalFov = THREE.MathUtils.degToRad(camera.fov);
				const horizontalFov =
					2 * Math.atan(Math.tan(verticalFov / 2) * camera.aspect);
				// Fits the bounding box's corners, which rarely all fill the view, so the rig stays large.
				const distance =
					radius / Math.tan(Math.min(verticalFov, horizontalFov) / 2);
				camera.position.copy(target).addScaledVector(VIEW_DIRECTION, distance);
				camera.near = Math.max(distance / 1000, 0.01);
				camera.far = Math.max(distance + radius * 4, 100);
				controls.target.copy(target);
				controls.update();
				viewInitialized = true;
			}
			camera.updateProjectionMatrix();
		};
		const resizeObserver = new ResizeObserver(resize);
		resizeObserver.observe(container);

		const raycaster = new THREE.Raycaster();
		const pointer = new THREE.Vector2();
		const pickedId = (event: PointerEvent) => {
			const rect = renderer.domElement.getBoundingClientRect();
			pointer.set(
				((event.clientX - rect.left) / rect.width) * 2 - 1,
				-((event.clientY - rect.top) / rect.height) * 2 + 1,
			);
			raycaster.setFromCamera(pointer, camera);
			const hit = raycaster.intersectObjects([...pickable.keys()], false)[0];
			return hit ? pickable.get(hit.object) : undefined;
		};
		const handlePointerDown = (event: PointerEvent) => {
			const id = pickedId(event);
			if (id) callbacks.current.onSelect(id);
		};
		const handlePointerMove = (event: PointerEvent) => {
			renderer.domElement.style.cursor = pickedId(event) ? 'pointer' : '';
		};
		renderer.domElement.addEventListener('pointerdown', handlePointerDown);
		renderer.domElement.addEventListener('pointermove', handlePointerMove);

		let frame = 0;
		const animate = () => {
			if (renderer.getContext().isContextLost()) return;
			background.set(readCanvasColor());
			controls.update();
			for (const [id, label] of labels) placeLabel(id, label);
			renderer.render(scene, camera);
			frame = requestAnimationFrame(animate);
		};
		const handleContextLost = (event: Event) => {
			event.preventDefault();
			cancelAnimationFrame(frame);
			setGraphicsUnavailable(true);
		};
		const handleContextRestored = () => {
			setGraphicsUnavailable(false);
			resize();
			cancelAnimationFrame(frame);
			animate();
		};
		renderer.domElement.addEventListener('webglcontextlost', handleContextLost);
		renderer.domElement.addEventListener(
			'webglcontextrestored',
			handleContextRestored,
		);
		updatesRef.current = { setCameras, setEditing, setSelected };
		animate();

		return () => {
			updatesRef.current = null;
			cancelAnimationFrame(frame);
			renderer.domElement.removeEventListener('pointerdown', handlePointerDown);
			renderer.domElement.removeEventListener('pointermove', handlePointerMove);
			renderer.domElement.removeEventListener(
				'webglcontextlost',
				handleContextLost,
			);
			renderer.domElement.removeEventListener(
				'webglcontextrestored',
				handleContextRestored,
			);
			resizeObserver.disconnect();
			controls.dispose();
			transform.removeEventListener('mouseUp', handleDragEnd);
			transform.dispose();
			scene.remove(transform.getHelper());
			disposeObjects(scene);
			renderer.dispose();
			renderer.forceContextLoss();
			renderer.domElement.remove();
		};
	}, [generation]);

	// biome-ignore lint/correctness/useExhaustiveDependencies: A new renderer needs the cameras even when they did not change.
	useEffect(() => {
		updatesRef.current?.setCameras(cameras);
	}, [cameras, generation]);

	// biome-ignore lint/correctness/useExhaustiveDependencies: Reattach the handles after the camera models or the renderer are replaced.
	useEffect(() => {
		updatesRef.current?.setEditing(editableId, transformMode);
	}, [editableId, transformMode, cameras, generation]);

	// biome-ignore lint/correctness/useExhaustiveDependencies: Repaint the selection on a new renderer too.
	useEffect(() => {
		updatesRef.current?.setSelected(selectedId);
	}, [selectedId, cameras, generation]);

	return (
		<div ref={containerRef} className="sensor-scene">
			{graphicsUnavailable ? (
				<output className="sensor-scene-fallback">
					<NormalText text="The 3D view is waiting for graphics to recover. Your poses are kept." />
					<Button
						label="Reload 3D view"
						variant="outline"
						intent="white"
						onClick={() => setGeneration((value) => value + 1)}
					/>
				</output>
			) : null}
		</div>
	);
}
