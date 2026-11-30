import { demoApi } from './api';

window.__VITALIS_DEMO_API__ = demoApi as unknown as Record<string, unknown>;

void import('../main');
