import { Button, Card, NormalText, SubLabel } from '@luxonis/ui-components';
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
	// Newest first: after a bad save, the calibration it replaced is at the top.
	const entries = [
		...history,
		{ id: 'factory', label: 'Factory calibration', createdAt: null },
	];

	return (
		<Card title="Restore calibration" variant="outline" intent="white">
			<div className="calibration-card">
				<SubLabel text="Every save keeps the calibration it replaced. Restoring writes the selected calibration to the device and adds the current one to this list." />
				{disabled ? (
					<SubLabel text="Available when no calibration run is in progress." />
				) : null}
				<ul className="calibration-history">
					{entries.map((entry) => (
						<li key={entry.id}>
							<div className="calibration-history-entry">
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
								label={confirming === entry.id ? 'Confirm restore' : 'Restore'}
								disabled={disabled}
								onClick={() => restore(entry.id)}
							/>
						</li>
					))}
				</ul>
			</div>
		</Card>
	);
}
