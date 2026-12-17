import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import './index.css';
import '@luxonis/depthai-viewer-common/styles';
import '@luxonis/ui-components/styles.css';
import '@luxonis/depthai-pipeline-lib/styles';
import { DepthAIContext } from '@luxonis/depthai-viewer-common';
import { BrowserRouter, Route, Routes } from 'react-router';
import App from './App.tsx';
import { NotificationProvider } from './Notifications.tsx';

function getBasePath(): string {
	return window.location.pathname.match(/^\/\d+\.\d+\.\d+\/$/)?.[0] ?? '';
}

const rootElement = document.getElementById('root');

if (!rootElement) {
	throw new Error('Root element was not found.');
}

createRoot(rootElement).render(
	<StrictMode>
		<BrowserRouter basename={getBasePath()}>
			<DepthAIContext>
				<NotificationProvider>
					<Routes>
						<Route path="/" element={<App />} />
					</Routes>
				</NotificationProvider>
			</DepthAIContext>
		</BrowserRouter>
	</StrictMode>,
);
