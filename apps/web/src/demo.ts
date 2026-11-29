import { api } from './api/client';

const CONFIRM_MESSAGE =
  'Replace all local user data with the synthetic demo pack? This cannot be undone.';

export async function loadDemoWithConfirmation(): Promise<boolean> {
  if (!window.confirm(CONFIRM_MESSAGE)) return false;
  await api.loadDemo(true, 'DELETE ALL DATA');
  return true;
}
