export type TwinPreset = 'study' | 'studio';

export interface TwinProfile {
  version: 1;
  preset: TwinPreset;
  callouts: string[];
  autoRotate: boolean;
  skin: string;
  hair: string;
  eyes: string;
}

const STORAGE_KEY = 'vitalis.twin';

export const DEFAULT_CALLOUTS = [
  'weight',
  'body_fat',
  'muscle',
  'bmi',
  'visceral',
];

export const SKIN_SWATCHES = ['#c98f6a', '#a96f4f', '#7d5039', '#4f3225', '#e0b291', '#8d5d45'];
export const HAIR_SWATCHES = ['#1c1512', '#4a2f1c', '#8a6134', '#b9a37a', '#6b6b6b', '#2b2338'];
export const EYE_SWATCHES = ['#3f79a6', '#4c8062', '#7a5a34', '#5b4b8a', '#2f3c48', '#9a5b5b'];

export const DEFAULT_PROFILE: TwinProfile = {
  version: 1,
  preset: 'study',
  callouts: DEFAULT_CALLOUTS,
  autoRotate: false,
  skin: SKIN_SWATCHES[0],
  hair: HAIR_SWATCHES[0],
  eyes: EYE_SWATCHES[0],
};

export function loadTwinProfile(): TwinProfile {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return DEFAULT_PROFILE;
    const parsed = JSON.parse(raw) as Partial<TwinProfile>;
    if (parsed.version !== 1) return DEFAULT_PROFILE;
    return {
      ...DEFAULT_PROFILE,
      ...parsed,
      preset: parsed.preset === 'studio' ? 'studio' : 'study',
      callouts: Array.isArray(parsed.callouts) ? parsed.callouts : DEFAULT_CALLOUTS,
      autoRotate: Boolean(parsed.autoRotate),
    };
  } catch {
    return DEFAULT_PROFILE;
  }
}

export function saveTwinProfile(profile: TwinProfile): void {
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(profile));
  } catch {
    // Private browsing or a full quota: the profile stays in memory for this session.
  }
}
