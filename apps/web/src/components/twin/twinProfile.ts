export type TwinPreset = 'study' | 'studio' | 'v2';
export type TwinPresentation = 'masculine' | 'feminine';
export type TwinHairStyle = 'short' | 'long';

export interface TwinProfile {
  version: 1;
  preset: TwinPreset;
  /** Visual style; provisional until the user confirms the shape profile. */
  presentation: TwinPresentation;
  /** User-supplied identity used only for the offline shape regression. */
  sex: TwinPresentation | null;
  heightCm: number | null;
  ageYears: number | null;
  /** Reference date (YYYY-MM-DD) for manual tape calibration measurements. */
  calibrationDate: string | null;
  hipCm: number | null;
  /** Visual-fit overrides; never stored as health measurements. */
  waistCm: number | null;
  chestCm: number | null;
  hairStyle: TwinHairStyle;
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
  presentation: 'masculine',
  sex: null,
  heightCm: null,
  ageYears: null,
  calibrationDate: null,
  hipCm: null,
  waistCm: null,
  chestCm: null,
  hairStyle: 'short',
  callouts: DEFAULT_CALLOUTS,
  autoRotate: false,
  skin: SKIN_SWATCHES[0],
  hair: HAIR_SWATCHES[0],
  eyes: EYE_SWATCHES[0],
};

export function resolvedPresentation(profile: TwinProfile): TwinPresentation {
  // The visible selector is authoritative; sex is kept in sync with it so the
  // regression coefficients, calibration key and asset URL never diverge.
  return profile.presentation;
}

function optionalNumber(value: unknown, min: number, max: number): number | null {
  return typeof value === 'number' && Number.isFinite(value) && value >= min && value <= max
    ? value
    : null;
}

function optionalIsoDate(value: unknown): string | null {
  return typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value) ? value : null;
}

export function loadTwinProfile(): TwinProfile {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return DEFAULT_PROFILE;
    const parsed = JSON.parse(raw) as Partial<TwinProfile>;
    if (parsed.version !== 1) return DEFAULT_PROFILE;
    const presentation = parsed.presentation === 'feminine' ? 'feminine' : 'masculine';
    const storedSex =
      parsed.sex === 'feminine' ? 'feminine' : parsed.sex === 'masculine' ? 'masculine' : null;
    return {
      ...DEFAULT_PROFILE,
      ...parsed,
      preset: parsed.preset === 'studio' ? 'studio' : parsed.preset === 'v2' ? 'v2' : 'study',
      presentation,
      sex: storedSex !== null && storedSex !== presentation ? presentation : storedSex,
      heightCm: optionalNumber(parsed.heightCm, 80, 250),
      ageYears: optionalNumber(parsed.ageYears, 1, 120),
      calibrationDate: optionalIsoDate(parsed.calibrationDate),
      hipCm: optionalNumber(parsed.hipCm, 40, 220),
      waistCm: optionalNumber(parsed.waistCm, 40, 220),
      chestCm: optionalNumber(parsed.chestCm, 40, 220),
      hairStyle: parsed.hairStyle === 'long' ? 'long' : 'short',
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
