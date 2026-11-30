import { useEffect, useMemo, useRef, useState } from 'react';
import studyMasculineUrl from '../assets/body-study-masculine.glb';
import studyFeminineUrl from '../assets/body-study-feminine.glb';
import studioMasculineUrl from '../assets/body-studio-masculine.glb';
import studioFeminineUrl from '../assets/body-studio-feminine.glb';
import hairShortMasculineUrl from '../assets/hair-short-masculine.glb';
import hairShortFeminineUrl from '../assets/hair-short-feminine.glb';
import hairLongMasculineUrl from '../assets/hair-long-masculine.glb';
import hairLongFeminineUrl from '../assets/hair-long-feminine.glb';
import { api, type BodyModelResponse, type TwinPointRow } from '../api/client';
import { CalloutLayer } from '../components/twin/CalloutLayer';
import { TwinScene } from '../components/twin/TwinScene';
import {
  EYE_SWATCHES,
  HAIR_SWATCHES,
  SKIN_SWATCHES,
  loadTwinProfile,
  resolvedPresentation,
  saveTwinProfile,
  type TwinHairStyle,
  type TwinPresentation,
  type TwinPreset,
} from '../components/twin/twinProfile';
import { ErrorNote, Loading } from '../components/Feedback';
import { demoMode } from '../demo/config';
import { useI18n } from '../i18n/LanguageProvider';
import type { StringKey } from '../i18n/strings';

type RangeKey = '90' | '365' | 'all';

const CALLOUT_KEYS: Array<{ id: string; labelKey: StringKey }> = [
  { id: 'weight', labelKey: 'twinWeight' },
  { id: 'body_fat', labelKey: 'twinBodyFat' },
  { id: 'muscle', labelKey: 'twinMuscle' },
  { id: 'bmi', labelKey: 'twinBmi' },
  { id: 'waist', labelKey: 'twinWaist' },
  { id: 'visceral', labelKey: 'twinVisceral' },
];

const RANGES: Array<{ key: RangeKey; labelKey: StringKey; days: number | null }> = [
  { key: '90', labelKey: 'twinRange90', days: 90 },
  { key: '365', labelKey: 'twinRange365', days: 365 },
  { key: 'all', labelKey: 'twinRangeAll', days: null },
];

interface ActiveTwinModel {
  preset: TwinPreset;
  response: BodyModelResponse;
  assetUrl: string;
  hairUrl?: string;
}

function assetUrlFor(preset: TwinPreset, presentation: TwinPresentation): string {
  if (preset === 'studio') {
    return presentation === 'feminine' ? studioFeminineUrl : studioMasculineUrl;
  }
  return presentation === 'feminine' ? studyFeminineUrl : studyMasculineUrl;
}

function hairUrlFor(
  preset: TwinPreset,
  presentation: TwinPresentation,
  style: TwinHairStyle,
): string | undefined {
  if (preset !== 'studio') return undefined;
  if (style === 'long') {
    return presentation === 'feminine' ? hairLongFeminineUrl : hairLongMasculineUrl;
  }
  return presentation === 'feminine' ? hairShortFeminineUrl : hairShortMasculineUrl;
}

export function TwinPage() {
  const { t, lang } = useI18n();
  const [active, setActive] = useState<ActiveTwinModel | null>(null);
  const [referenceLink, setReferenceLink] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [profile, setProfile] = useState(() => loadTwinProfile());
  const presentation = resolvedPresentation(profile);
  const [showProfile, setShowProfile] = useState(false);
  const [range, setRange] = useState<RangeKey>('all');
  const [index, setIndex] = useState(0);
  const generationRef = useRef(0);

  useEffect(() => {
    const generation = ++generationRef.current;
    const ctrl = new AbortController();
    setLoading(true);
    setError(null);
    Promise.all([
      api.bodyModel(
        profile.preset,
        presentation,
        3650,
        400,
        {
          height_cm: profile.heightCm ?? undefined,
          sex: profile.sex ?? presentation,
          age_years: profile.ageYears ?? undefined,
          hip_cm: profile.hipCm ?? undefined,
          waist_cm: profile.waistCm ?? undefined,
          chest_cm: profile.chestCm ?? undefined,
        },
        ctrl.signal,
      ),
      api.referenceFor('weight.kg', lang, ctrl.signal),
    ])
      .then(([body, reference]) => {
        if (ctrl.signal.aborted || generation !== generationRef.current) return;
        setActive({
          preset: profile.preset,
          response: body,
          assetUrl: assetUrlFor(profile.preset, presentation),
          hairUrl: hairUrlFor(profile.preset, presentation, profile.hairStyle),
        });
        setReferenceLink(reference.sources[0]?.url ?? null);
        setLoading(false);
      })
      .catch((err: unknown) => {
        if (ctrl.signal.aborted || generation !== generationRef.current) return;
        setError(err instanceof Error ? err.message : t('twinError'));
        setLoading(false);
      });
    return () => ctrl.abort();
  }, [
    profile.preset,
    profile.presentation,
    profile.sex,
    profile.heightCm,
    profile.ageYears,
    profile.hipCm,
    profile.waistCm,
    profile.chestCm,
    profile.hairStyle,
    presentation,
    lang,
    t,
  ]);

  useEffect(() => saveTwinProfile(profile), [profile]);

  const model = active?.response ?? null;
  const points = useMemo<TwinPointRow[]>(() => {
    const rows = model?.points ?? [];
    if (rows.length === 0) return [];
    const selected = RANGES.find((item) => item.key === range);
    if (!selected?.days) return rows;
    const last = new Date(`${rows[rows.length - 1].date}T00:00:00Z`).getTime();
    const cutoff = last - (selected.days - 1) * 86_400_000;
    return rows.filter((point) => {
      const time = new Date(`${point.date}T00:00:00Z`).getTime();
      return time >= cutoff;
    });
  }, [model, range]);

  const safeIndex = Math.min(index, Math.max(points.length - 1, 0));
  const point = points[safeIndex];
  const estimated = point?.estimated ?? [];
  const missingProfile =
    profile.sex === null ||
    profile.hipCm === null ||
    profile.waistCm === null ||
    profile.chestCm === null ||
    (!profile.heightCm && estimated.includes('height_cm')) ||
    (!profile.ageYears && estimated.includes('age_years'));

  if (loading && !active) return <Loading label={t('twinLoading')} />;
  if (!active || !point) {
    return (
      <div className="space-y-4">
        <h1 className="text-2xl font-semibold text-white">{t('twinTitle')}</h1>
        {error ? (
          <ErrorNote message={error} />
        ) : (
          <p className="text-sm text-slate-300">{t('twinNoData')}</p>
        )}
        <div className="flex gap-2">
          {(['study', 'studio'] as TwinPreset[]).map((preset) => (
            <button
              key={preset}
              type="button"
              onClick={() => updateProfile({ preset })}
              className="rounded-md border border-slate-700 px-3 py-1 text-sm text-slate-300"
            >
              {t(preset === 'study' ? 'twinStudy' : 'twinStudio')}
            </button>
          ))}
        </div>
      </div>
    );
  }

  const updateProfile = (changes: Partial<typeof profile>) =>
    setProfile((current) => ({ ...current, ...changes }));

  const toggleCallout = (id: string) =>
    updateProfile({
      callouts: profile.callouts.includes(id)
        ? profile.callouts.filter((item) => item !== id)
        : [...profile.callouts, id],
    });

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-2xl font-semibold text-white">{t('twinTitle')}</h1>
        <p className="mt-1 max-w-3xl text-sm text-slate-300">{t('twinIntro')}</p>
        <p className="mt-1 max-w-3xl text-xs text-slate-400">{t('twinDisclaimer')}</p>
      </div>

      <div className="grid gap-4 lg:grid-cols-[1fr_260px]">
        <div className="relative overflow-hidden rounded-xl">
          <TwinScene
            modelUrl={active.assetUrl}
            hairUrl={active.hairUrl}
            point={point}
            reference={active.response.reference}
            profile={profile}
            ariaLabel={t('twinSceneAlt')}
            fallbackLabel={t('twinFallback')}
          />
          {error ? (
            <p className="absolute left-2 top-2 z-10 rounded-md border border-red-500/40 bg-red-950/80 px-2 py-1 text-xs text-red-200">
              {error}
            </p>
          ) : null}
          <CalloutLayer point={point} enabled={profile.callouts} />
          {point.model_approximate ? (
            <p className="absolute bottom-2 left-2 right-2 rounded-md border border-amber-500/40 bg-amber-950/70 px-2 py-1 text-xs text-amber-200">
              {t('twinApprox')}
            </p>
          ) : null}
        </div>

        <aside className="space-y-4 rounded-xl border border-slate-800 bg-slate-900/40 p-4 text-sm">
          <div>
            <p className="text-xs uppercase tracking-wide text-slate-400">{t('twinPreset')}</p>
            <div className="mt-2 flex gap-2">
              {(['study', 'studio'] as TwinPreset[]).map((preset) => (
                <button
                  key={preset}
                  type="button"
                  onClick={() => updateProfile({ preset })}
                  aria-pressed={profile.preset === preset}
                  className={`rounded-md border px-2 py-1 text-xs ${
                    profile.preset === preset
                      ? 'border-sky-400/60 bg-sky-500/15 text-sky-200'
                      : 'border-slate-700 text-slate-400'
                  }`}
                >
                  {t(preset === 'study' ? 'twinStudy' : 'twinStudio')}
                </button>
              ))}
            </div>
          </div>

          <div>
            <p className="text-xs uppercase tracking-wide text-slate-400">{t('twinPresentation')}</p>
            <div className="mt-2 flex gap-2">
              {(['masculine', 'feminine'] as TwinPresentation[]).map((option) => (
                <button
                  key={option}
                  type="button"
                  onClick={() => updateProfile({ presentation: option, sex: option })}
                  aria-pressed={profile.presentation === option}
                  className={`rounded-md border px-2 py-1 text-xs ${
                    profile.presentation === option
                      ? 'border-sky-400/60 bg-sky-500/15 text-sky-200'
                      : 'border-slate-700 text-slate-400'
                  }`}
                >
                  {t(option === 'masculine' ? 'twinMasculine' : 'twinFeminine')}
                </button>
              ))}
            </div>
          </div>

          {profile.preset === 'studio' && (
            <div>
              <p className="text-xs uppercase tracking-wide text-slate-400">{t('twinHairStyle')}</p>
              <div className="mt-2 flex gap-2">
                {(['short', 'long'] as TwinHairStyle[]).map((style) => (
                  <button
                    key={style}
                    type="button"
                    onClick={() => updateProfile({ hairStyle: style })}
                    aria-pressed={profile.hairStyle === style}
                    className={`rounded-md border px-2 py-1 text-xs ${
                      profile.hairStyle === style
                        ? 'border-sky-400/60 bg-sky-500/15 text-sky-200'
                        : 'border-slate-700 text-slate-400'
                    }`}
                  >
                    {t(style === 'short' ? 'twinHairShort' : 'twinHairLong')}
                  </button>
                ))}
              </div>
            </div>
          )}

          {!demoMode && (missingProfile || showProfile) && (
            <div className="space-y-2 rounded-md border border-amber-500/40 bg-amber-950/30 p-2">
              <p className="text-xs uppercase tracking-wide text-amber-200">{t('twinShapeProfile')}</p>
              <p className="text-xs text-slate-300">{t('twinShapeHint')}</p>
              <div>
                <p className="text-xs text-slate-400">{t('twinShapeSex')}</p>
                <div className="mt-1 flex gap-2">
                  {(['masculine', 'feminine'] as TwinPresentation[]).map((option) => (
                    <button
                      key={option}
                      type="button"
                      onClick={() => updateProfile({ sex: option, presentation: option })}
                      aria-pressed={profile.sex === option}
                      className={`rounded-md border px-2 py-1 text-xs ${
                        profile.sex === option
                          ? 'border-sky-400/60 bg-sky-500/15 text-sky-200'
                          : 'border-slate-700 text-slate-400'
                      }`}
                    >
                      {t(option === 'masculine' ? 'twinMasculine' : 'twinFeminine')}
                    </button>
                  ))}
                </div>
              </div>
              {(
                [
                  ['twinShapeHeight', 'heightCm', 80, 250],
                  ['twinShapeAge', 'ageYears', 1, 120],
                  ['twinShapeWaist', 'waistCm', 40, 220],
                  ['twinShapeHip', 'hipCm', 40, 220],
                  ['twinShapeChest', 'chestCm', 40, 220],
                ] as const
              ).map(([labelKey, field, min, max]) => (
                <label key={field} className="block text-xs text-slate-300">
                  {t(labelKey)}
                  <input
                    type="number"
                    min={min}
                    max={max}
                    value={profile[field] ?? ''}
                    onChange={(event) => {
                      const value = Number(event.target.value);
                      updateProfile({
                        [field]: Number.isFinite(value) && value >= min && value <= max ? value : null,
                      });
                    }}
                    className="mt-1 w-full rounded border border-slate-700 bg-slate-900 px-2 py-1 text-sm text-white"
                  />
                </label>
              ))}
              {estimated.includes('age_years') && (
                <p className="text-xs text-amber-200">{t('twinShapeMetabolic')}</p>
              )}
              <button
                type="button"
                onClick={() => setShowProfile(false)}
                className="rounded-md border border-slate-700 px-2 py-1 text-xs text-slate-300"
              >
                {t('twinShapeDone')}
              </button>
            </div>
          )}
          {!demoMode && !missingProfile && !showProfile && (
            <button
              type="button"
              onClick={() => setShowProfile(true)}
              className="text-xs text-sky-300 underline"
            >
              {t('twinShapeEdit')}
            </button>
          )}

          <fieldset>
            <legend className="text-xs uppercase tracking-wide text-slate-400">
              {t('twinCallouts')}
            </legend>
            <div className="mt-2 space-y-1">
              {CALLOUT_KEYS.map((item) => (
                <label key={item.id} className="flex items-center gap-2 text-slate-300">
                  <input
                    type="checkbox"
                    checked={profile.callouts.includes(item.id)}
                    onChange={() => toggleCallout(item.id)}
                  />
                  {t(item.labelKey)}
                </label>
              ))}
            </div>
          </fieldset>

          <label className="flex items-center gap-2 text-slate-300">
            <input
              type="checkbox"
              checked={profile.autoRotate}
              onChange={(event) => updateProfile({ autoRotate: event.target.checked })}
            />
            {t('twinAutoRotate')}
          </label>

          {(
            [
              ['twinSkin', SKIN_SWATCHES, 'skin'],
              ['twinHair', HAIR_SWATCHES, 'hair'],
              ['twinEyes', EYE_SWATCHES, 'eyes'],
            ] as const
          ).map(([labelKey, swatches, field]) => (
            <div key={field}>
              <p className="text-xs text-slate-400">{t(labelKey)}</p>
              <div className="mt-1 flex flex-wrap gap-1">
                {swatches.map((colour) => (
                  <button
                    key={colour}
                    type="button"
                    aria-label={colour}
                    aria-pressed={profile[field] === colour}
                    onClick={() => updateProfile({ [field]: colour })}
                    style={{ backgroundColor: colour }}
                    className={`h-6 w-6 rounded border ${
                      profile[field] === colour ? 'ring-2 ring-sky-300' : 'border-white/20'
                    }`}
                  />
                ))}
              </div>
            </div>
          ))}
        </aside>
      </div>

      <section className="rounded-xl border border-slate-800 bg-slate-900/40 p-4">
        <div className="flex flex-wrap items-center gap-4">
          <label htmlFor="twin-date" className="text-xs uppercase tracking-wide text-slate-400">
            {t('twinDate')}
          </label>
          <input
            id="twin-date"
            type="range"
            min={0}
            max={Math.max(points.length - 1, 0)}
            value={safeIndex}
            onChange={(event) => setIndex(Number(event.target.value))}
            className="min-w-[220px] flex-1"
          />
          <output htmlFor="twin-date" className="font-mono text-sm text-sky-200">
            {point.date}
          </output>
        </div>
        <div className="mt-3 flex gap-2">
          {RANGES.map((item) => (
            <button
              key={item.key}
              type="button"
              onClick={() => {
                setRange(item.key);
                setIndex(0);
              }}
              aria-pressed={range === item.key}
              className={`rounded-md border px-2 py-1 text-xs ${
                range === item.key
                  ? 'border-sky-400/60 bg-sky-500/15 text-sky-200'
                  : 'border-slate-700 text-slate-400'
              }`}
            >
              {t(item.labelKey)}
            </button>
          ))}
        </div>
        {point.inputs.mixed_source ? (
          <p className="mt-2 text-xs text-slate-400">{t('twinMixedSource')}</p>
        ) : null}
        {referenceLink ? (
          <p className="mt-2 text-xs text-slate-400">
            <a href={referenceLink} target="_blank" rel="noreferrer" className="underline">
              {t('twinWeight')}
            </a>
          </p>
        ) : null}
      </section>
    </div>
  );
}
