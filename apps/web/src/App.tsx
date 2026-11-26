import { Route, Routes } from 'react-router-dom';
import { Layout } from './components/Layout';
import { OverviewPage } from './pages/OverviewPage';
import { ExplorerPage } from './pages/ExplorerPage';
import { ComparePage } from './pages/ComparePage';
import { LabsPage } from './pages/LabsPage';
import { ImportPage } from './pages/ImportPage';
import { DataAssistantPage } from './pages/DataAssistantPage';
import { QualityPage } from './pages/QualityPage';
import { PrivacyPage } from './pages/PrivacyPage';

export default function App() {
  return (
    <Layout>
      <Routes>
        <Route path="/" element={<OverviewPage />} />
        <Route path="/explorer" element={<ExplorerPage />} />
        <Route path="/compare" element={<ComparePage />} />
        <Route path="/labs" element={<LabsPage />} />
        <Route path="/import" element={<ImportPage />} />
        <Route path="/assistant" element={<DataAssistantPage />} />
        <Route path="/quality" element={<QualityPage />} />
        <Route path="/privacy" element={<PrivacyPage />} />
        <Route path="*" element={<OverviewPage />} />
      </Routes>
    </Layout>
  );
}
