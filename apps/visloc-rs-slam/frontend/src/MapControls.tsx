import { useDaiConnection } from '@luxonis/depthai-viewer-common';
import {
	Alert,
	Button,
	Card,
	Flex,
	Input,
	Label,
	NormalText,
	SubLabel,
} from '@luxonis/ui-components';
import { type FormEvent, useState } from 'react';
import {
	type MapState,
	type ServiceReply,
	type SlamService,
	callSlamService,
} from './services.ts';

const NAME_PATTERN = /^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/;

type Feedback = { intent: 'success' | 'error'; text: string } | null;

type MapControlsProps = {
	state: MapState | null;
	refresh: () => void;
};

export function MapControls({ state, refresh }: MapControlsProps) {
	const connection = useDaiConnection();
	const [name, setName] = useState('');
	const [replace, setReplace] = useState(false);
	const [busy, setBusy] = useState(false);
	const [feedback, setFeedback] = useState<Feedback>(null);

	const running = state?.phase === 'running';
	const mapping = state?.mode === 'mapping';
	const save = state?.live.save;
	const saving = busy || !!save?.pending;

	const call = async (
		service: SlamService,
		body: Record<string, unknown>,
	): Promise<ServiceReply | null> => {
		setBusy(true);
		setFeedback(null);
		try {
			const reply = await callSlamService<ServiceReply>(
				connection.daiConnection,
				service,
				body,
			);
			if (!reply.ok && !reply.exists) {
				setFeedback({ intent: 'error', text: reply.message ?? 'Failed.' });
			}
			return reply;
		} catch (error) {
			setFeedback({ intent: 'error', text: String(error) });
			return null;
		} finally {
			setBusy(false);
			refresh();
		}
	};

	const submitSave = async (event: FormEvent) => {
		event.preventDefault();
		const reply = await call('Save Map', { name, replace });
		if (reply?.exists) {
			setReplace(true);
			setFeedback({
				intent: 'error',
				text: `A map named ${name} exists. Save again to replace it.`,
			});
		} else if (reply?.ok) {
			setReplace(false);
		}
	};

	const validName = NAME_PATTERN.test(name);

	return (
		<>
			{mapping ? (
				<Card title="Save map" variant="outline" intent="white">
					<form onSubmit={submitSave}>
						<Flex direction="column" gap="sm">
							<label htmlFor="map-name">
								<SubLabel text="Saves the current map; mapping continues." />
							</label>
							<Flex direction="row" gap="sm" align="center">
								<Input
									id="map-name"
									value={name}
									placeholder="Map name"
									onChange={(event) => {
										setName(event.target.value);
										setReplace(false);
									}}
								/>
								<Button
									type="submit"
									disabled={!running || saving || !validName}
								>
									{replace ? 'Replace' : 'Save'}
								</Button>
							</Flex>
							{name && !validName ? (
								<SubLabel
									color="error"
									text="Use letters, digits, '_' and '-' (at most 64 characters)."
								/>
							) : null}
							{save?.pending ? (
								<SubLabel text={`Saving ${save.name}...`} />
							) : null}
							{save && !save.pending && save.ok ? (
								<Alert
									intent="success"
									title={`Saved ${save.name}`}
									description={`${save.images} keyframe images, ${save.landmarks} landmarks, in ${save.seconds} s.`}
								/>
							) : null}
							{save && !save.pending && !save.ok ? (
								<Alert
									intent="error"
									title={`Not saved: ${save.name}`}
									description={save.error ?? 'Saving failed.'}
								/>
							) : null}
						</Flex>
					</form>
				</Card>
			) : (
				<Card title="Localization" variant="outline" intent="white">
					<Flex direction="column" gap="sm">
						<SubLabel
							text={`Localizing in ${state?.map}. No new map is built.`}
						/>
						<Button
							disabled={!running || busy}
							onClick={() => call('Start Mapping', {})}
						>
							Back to mapping
						</Button>
					</Flex>
				</Card>
			)}

			<Card title="Saved maps" variant="outline" intent="white">
				<Flex direction="column" gap="sm">
					{state?.maps.length ? null : <SubLabel text="No saved maps yet." />}
					{state?.maps.map((map) => {
						const active =
							state.mode === 'localization' && state.map === map.name;
						return (
							<Flex
								key={map.name}
								direction="column"
								gap="xs"
								className="slam-map-row"
							>
								<NormalText text={map.name} weight="medium" />
								<SubLabel
									text={`${map.saved}, ${map.images} keyframe images, ${map.landmarks} landmarks`}
								/>
								<Flex direction="row" gap="sm">
									<Button
										disabled={!running || busy || active || map.landmarks === 0}
										onClick={() => call('Load Map', { name: map.name })}
									>
										{active ? 'Localizing' : 'Load and localize'}
									</Button>
									<Button
										variant="outline"
										intent="gray"
										disabled={busy || active}
										onClick={() => call('Delete Map', { name: map.name })}
									>
										Delete
									</Button>
								</Flex>
							</Flex>
						);
					})}
					{feedback ? (
						<Label
							text={feedback.text}
							color={feedback.intent === 'error' ? 'error' : 'success'}
						/>
					) : null}
				</Flex>
			</Card>
		</>
	);
}
