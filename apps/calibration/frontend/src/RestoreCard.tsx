import {
	Accordion,
	AccordionContent,
	AccordionItem,
	AccordionTrigger,
	Button,
	NormalText,
	SubLabel,
} from '@luxonis/ui-components';
import { useState } from 'react';
import type { CalibrationService } from './services.ts';
import type { HistoryEntry } from './types.ts';

type RestoreCardProps = {
	history: HistoryEntry[];
	send: (service: CalibrationService, body?: Record<string, unknown>) => void;
	disabled: boolean;
};

export function RestoreCard({ history, send, disabled }: RestoreCardProps) {
	const [confirming, setConfirming] = useState<string | null>(null);
	const restore = (id: string) => {
		if (confirming !== id) {
			setConfirming(id);
			return;
		}
		setConfirming(null);
		send('Restore Calibration', { id });
	};
	const entries = [
		{ id: 'factory', label: 'Factory calibration', createdAt: null },
		...history,
	];

	return (
		<Accordion type="single" collapsible>
			<AccordionItem value="restore">
				<AccordionTrigger>Restore a previous calibration</AccordionTrigger>
				<AccordionContent>
					<div className="calibration-card">
						<SubLabel text="Restoring writes the selected calibration to the device. The current calibration is kept in this list." />
						<ul className="calibration-history">
							{entries.map((entry) => (
								<li key={entry.id}>
									<div>
										<NormalText text={entry.label} />
										{entry.createdAt ? (
											<SubLabel
												text={new Date(entry.createdAt * 1000).toLocaleString()}
											/>
										) : null}
									</div>
									<Button
										size="sm"
										variant={confirming === entry.id ? 'filled' : 'outline'}
										intent={confirming === entry.id ? 'warning' : undefined}
										label={
											confirming === entry.id ? 'Confirm restore' : 'Restore'
										}
										disabled={disabled}
										onClick={() => restore(entry.id)}
									/>
								</li>
							))}
						</ul>
					</div>
				</AccordionContent>
			</AccordionItem>
		</Accordion>
	);
}
