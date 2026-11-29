import { Suspense, lazy } from 'react';
import { Navigate, Route, Routes } from 'react-router-dom';
import { Loading } from './components/Feedback';
import { Layout } from './components/Layout';

const OverviewPage = lazy(() => import('./pages/OverviewPage').then((m) => ({ default: m.OverviewPage })));
const ExplorerPage = lazy(() => import('./pages/ExplorerPage').then((m) => ({ default: m.ExplorerPage })));
const ComparePage = lazy(() => import('./pages/ComparePage').then((m) => ({ default: m.ComparePage })));
const LabsPage = lazy(() => import('./pages/LabsPage').then((m) => ({ default: m.LabsPage })));
const ImportPage = lazy(() => import('./pages/ImportPage').then((m) => ({ default: m.ImportPage })));
const DataAssistantPage = lazy(() =>
  import('./pages/DataAssistantPage').then((m) => ({ default: m.DataAssistantPage })),
);
const QualityPage = lazy(() => import('./pages/QualityPage').then((m) => ({ default: m.QualityPage })));
const TwinPage = lazy(() => import('./pages/TwinPage').then((m) => ({ default: m.TwinPage })));
const PrivacyPage = lazy(() => import('./pages/PrivacyPage').then((m) => ({ default: m.PrivacyPage })));

export default function App() {
  return (
    <Layout>
      <Suspense fallback={<Loading label="" />}>
        <Routes>
          <Route path="/" element={<OverviewPage />} />
          <Route path="/explorer" element={<ExplorerPage />} />
          <Route path="/compare" element={<ComparePage />} />
          <Route path="/labs" element={<LabsPage />} />
          <Route path="/import" element={<ImportPage />} />
          <Route path="/assistant" element={<DataAssistantPage />} />
          <Route path="/quality" element={<QualityPage />} />
          <Route path="/twin" element={<TwinPage />} />
          <Route path="/digital-twin" element={<Navigate to="/twin" replace />} />
          <Route path="/privacy" element={<PrivacyPage />} />
          <Route path="*" element={<OverviewPage />} />
        </Routes>
      </Suspense>
    </Layout>
  );
}
