import { demoApi } from './api';

window.__VITALIS_DEMO_API__ = demoApi as unknown as Record<string, unknown>;
window.__VITALIS_DEMO_WEBGPU__ = () => import('./webgpuEngine');

void import('../main');
