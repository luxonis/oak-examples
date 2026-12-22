import {
	Accordion,
	AccordionContent,
	AccordionItem,
	AccordionTrigger,
	Badge,
	Button,
	Card,
	Label,
	SubLabel,
} from '@luxonis/ui-components';
import type { ReactNode } from 'react';
import type { DeviceInfo, Phase, View } from './api.ts';

export function Panel({
	title,
	children,
}: {
	title: string;
	children: ReactNode;
}) {
	return (
		<Card
			title={title}
			variant="outline"
			intent="white"
			contentClassName="flex flex-col gap-3"
		>
			{children}
		</Card>
	);
}

const STEPS: [Phase, string][] = [
	['setup', 'Setup'],
	['capture', 'Capture'],
	['processing', 'Process'],
	['results', 'Results'],
];

export function StepBadges({ phase }: { phase: Phase }) {
	const current = STEPS.findIndex(([key]) => key === phase);
	return (
		<ol className="cam-steps" aria-label="Steps">
			{STEPS.map(([key, name], i) => (
				<li key={key} aria-current={i === current ? 'step' : undefined}>
					<Label
						color={
							i < current ? 'success' : i === current ? 'active' : 'lightGray'
						}
						text={`${i < current ? '✓' : i + 1} ${name}`}
					/>
				</li>
			))}
		</ol>
	);
}

const VIEWS: View[] = ['Live', '3D view'];

export function ViewSwitch({
	view,
	setView,
	liveLabel = 'Live',
}: {
	view: View;
	setView: (v: View) => void;
	liveLabel?: string;
}) {
	return (
		<div className="cam-view" aria-label="Main view">
			{VIEWS.map((v) => (
				<Button
					key={v}
					size="sm"
					variant={view === v ? 'filled' : 'outline'}
					intent={view === v ? 'active' : 'gray'}
					onClick={() => setView(v)}
				>
					{v === 'Live' ? liveLabel : v}
				</Button>
			))}
		</div>
	);
}

export function Field({
	label,
	children,
}: {
	label: string;
	children: ReactNode;
}) {
	return (
		<div className="flex flex-col gap-1">
			<SubLabel text={label} />
			{children}
		</div>
	);
}

export function DeviceCard({ device }: { device: DeviceInfo }) {
	const rows: [string, string][] = [
		['Name', device.name || '-'],
		['Device ID', device.id || '-'],
		['Platform', device.platform || '-'],
		['Product', device.productName || '-'],
		[
			'Board',
			device.boardName
				? `${device.boardName}${device.boardRev ? ` (${device.boardRev})` : ''}`
				: '-',
		],
		['Cameras', String(device.cameraCount)],
	];

	return (
		<Card
			variant="outline"
			intent="white"
			contentClassName="flex flex-col gap-2"
		>
			<Accordion type="single" collapsible>
				<AccordionItem value="device">
					<AccordionTrigger>
						<div className="flex items-center gap-2">
							<Label text="Device" />
							<Badge
								intent={device.eepromCalibrated ? 'success' : 'warning'}
								variant="light"
							>
								{device.eepromCalibrated ? 'EEPROM calibrated' : 'Uncalibrated'}
							</Badge>
						</div>
					</AccordionTrigger>
					<AccordionContent>
						<div className="flex flex-col gap-1.5 pt-2">
							{rows.map(([k, v]) => (
								<div
									key={k}
									className="flex items-center justify-between gap-2"
								>
									<SubLabel text={k} />
									<SubLabel font="monospace" text={v} />
								</div>
							))}
						</div>
					</AccordionContent>
				</AccordionItem>
			</Accordion>
		</Card>
	);
}
