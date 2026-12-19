import { useEffect, useMemo, useRef, useState } from 'react';
import studyMasculineUrl from '../assets/body-study-masculine.glb';
import studyFeminineUrl from '../assets/body-study-feminine.glb';
import studioMasculineUrl from '../assets/body-studio-masculine.glb';
import studioFeminineUrl from '../assets/body-studio-feminine.glb';
import hairShortMasculineUrl from '../assets/hair-short-masculine.glb';
import hairShortFeminineUrl from '../assets/hair-short-feminine.glb';
import hairLongMasculineUrl from '../assets/hair-long-masculine.glb';
import hairLongFeminineUrl from '../assets/hair-long-feminine.glb';
import {
  api,
  type BodyModelResponse,
  type TwinDeltaPointOut,
  type TwinPointRow,
  type TwinTimelineResponse,
} from '../api/client';
import { CalloutLayer } from '../components/twin/CalloutLayer';
import { TwinDeltaScene, type TwinCameraPreset } from '../components/twin/TwinDeltaScene';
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
}

function assetUrlFor(preset: TwinPreset, presentation: TwinPresentation): string {
  if (preset === 'studio') {
    return presentation === 'feminine' ? studioFeminineUrl : studioMasculineUrl;
  }
  return presentation === 'feminine' ? studyFeminineUrl : studyMasculineUrl;
}

function deltaPointToTwinRow(pt: TwinDeltaPointOut): TwinPointRow {
  const st = pt.state;
  const mass = st.mass_kg.value;
  const fat = st.fat_mass_kg.value;
  const hM = st.height_cm.value / 100;
  const est: string[] = [];
  if (st.height_cm.quality === 'imputed' || st.height_cm.quality === 'derived') est.push('height_cm');
  if (st.age_years.quality === 'imputed') est.push('age_years');
  if (st.fat_mass_kg.quality === 'imputed') est.push('fat_mass_kg', 'body_fat_pct');
  if (st.skeletal_muscle_kg.quality === 'imputed') est.push('muscle_kg');
  return {
    date: pt.date,
    inputs: {
      height_cm: st.height_cm.value,
      weight_kg: mass,
      body_fat_pct: mass > 0 ? Number(((100 * fat) / mass).toFixed(2)) : null,
      fat_mass_kg: fat,
      muscle_kg: st.skeletal_muscle_kg.value,
      bmi: hM > 0 ? Number((mass / (hM * hM)).toFixed(2)) : null,
      visceral_fat: st.visceral_rating?.value ?? null,
      waist_cm: st.circumferences?.waist?.value ?? null,
      chest_cm: st.circumferences?.chest?.value ?? null,
      sex: st.sex_physiology,
      age_years: st.age_years.value,
      hip_cm: st.circumferences?.hip?.value ?? null,
      source_system: st.mass_kg.source_system,
      mixed_source: (st.flags ?? []).includes('mixed_source'),
    },
    morphs: {},
    estimated: est,
    model_approximate: pt.out_of_envelope,
  };
}

function hairUrlFor(
  preset: TwinPreset,
  presentation: TwinPresentation,
  style: TwinHairStyle,
): string | undefined {
  if (preset !== 'studio' && preset !== 'v2') return undefined;
  if (style === 'long') {
    return presentation === 'feminine' ? hairLongFeminineUrl : hairLongMasculineUrl;
  }
  return presentation === 'feminine' ? hairShortFeminineUrl : hairShortMasculineUrl;
}

export function TwinPage() {
  const { t, lang } = useI18n();
  const [active, setActive] = useState<ActiveTwinModel | null>(null);
  const [v2Response, setV2Response] = useState<TwinTimelineResponse | null>(null);
  const [referenceLink, setReferenceLink] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [profile, setProfile] = useState(() => loadTwinProfile());
  const effectivePreset: TwinPreset = profile.preset;
  const presentation = resolvedPresentation(profile);
  const [showProfile, setShowProfile] = useState(false);
  const [profileDismissed, setProfileDismissed] = useState(false);
  const [draftProfile, setDraftProfile] = useState(() => loadTwinProfile());
  const [range, setRange] = useState<RangeKey>('all');
  const [index, setIndex] = useState(0);
  const [v2Cursor, setV2Cursor] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [useFiltered, setUseFiltered] = useState(true);
  const [showHeatmap, setShowHeatmap] = useState(false);
  const [cameraPreset, setCameraPreset] = useState<TwinCameraPreset>('front');
  const generationRef = useRef(0);

  useEffect(() => {
    const generation = ++generationRef.current;
    const ctrl = new AbortController();
    setLoading(true);
    setError(null);
    if (effectivePreset === 'v2') {
      Promise.all([
        api.twinsTimeline(
          presentation,
          3650,
          24,
          {
            height_cm: profile.heightCm ?? undefined,
            sex: profile.sex ?? presentation,
            age_years: profile.ageYears ?? undefined,
            hip_cm: profile.hipCm ?? undefined,
            waist_cm: profile.waistCm ?? undefined,
            chest_cm: profile.chestCm ?? undefined,
            calibration_date: profile.calibrationDate ?? undefined,
            use_filtered: useFiltered,
          },
          ctrl.signal,
        ),
        api.referenceFor('weight.kg', lang, ctrl.signal),
      ])
        .then(([v2Data, reference]) => {
          if (ctrl.signal.aborted || generation !== generationRef.current) return;
          setV2Response(v2Data);
          setReferenceLink(reference.sources[0]?.url ?? null);
          setLoading(false);
        })
        .catch((err: unknown) => {
          if (ctrl.signal.aborted || generation !== generationRef.current) return;
          setError(err instanceof Error ? err.message : t('twinError'));
          setLoading(false);
        });
      return () => ctrl.abort();
    }

    Promise.all([
      api.bodyModel(
        effectivePreset,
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
          calibration_date: profile.calibrationDate ?? undefined,
        },
        ctrl.signal,
      ),
      api.referenceFor('weight.kg', lang, ctrl.signal),
    ])
      .then(([body, reference]) => {
        if (ctrl.signal.aborted || generation !== generationRef.current) return;
        setActive({
          preset: effectivePreset,
          response: body,
          assetUrl: assetUrlFor(effectivePreset, presentation),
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
    effectivePreset,
    profile.presentation,
    profile.sex,
    profile.heightCm,
    profile.ageYears,
    profile.calibrationDate,
    profile.hipCm,
    profile.waistCm,
    profile.chestCm,
    useFiltered,
    presentation,
    lang,
    t,
  ]);

  useEffect(() => saveTwinProfile(profile), [profile]);

  const drawerOpen = (profile.sex === null && !profileDismissed) || showProfile;
  useEffect(() => {
    if (!drawerOpen) {
      setDraftProfile(profile);
    }
  }, [drawerOpen, profile]);

  const v2Points = useMemo<TwinDeltaPointOut[]>(() => {
    const rows = v2Response?.points ?? [];
    if (rows.length === 0) return [];
    const selected = RANGES.find((item) => item.key === range);
    if (!selected?.days) return rows;
    const last = new Date(`${rows[rows.length - 1].date}T00:00:00Z`).getTime();
    const cutoff = last - (selected.days - 1) * 86_400_000;
    return rows.filter((pt) => new Date(`${pt.date}T00:00:00Z`).getTime() >= cutoff);
  }, [v2Response, range]);

  const matchedV2Points = useMemo<TwinDeltaPointOut[]>(
    () => (v2Response?.presentation === presentation ? v2Points : []),
    [v2Response, presentation, v2Points],
  );

  useEffect(() => {
    if (!playing || effectivePreset !== 'v2' || matchedV2Points.length < 2) return;
    let rafId = 0;
    let lastTs = 0;
    const step = (ts: number) => {
      if (!lastTs) lastTs = ts;
      const dt = (ts - lastTs) / 1000;
      lastTs = ts;
      setV2Cursor((prev) => {
        const next = prev + dt * Math.max(0.8, matchedV2Points.length / 7);
        return next > matchedV2Points.length - 1 ? 0 : next;
      });
      rafId = requestAnimationFrame(step);
    };
    rafId = requestAnimationFrame(step);
    return () => cancelAnimationFrame(rafId);
  }, [playing, effectivePreset, matchedV2Points.length]);

  const model = active?.response ?? null;
  const points = useMemo<TwinPointRow[]>(() => {
    if (effectivePreset === 'v2') {
      return matchedV2Points.map(deltaPointToTwinRow);
    }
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
  }, [effectivePreset, matchedV2Points, model, range]);

  const clampedV2Cursor = Math.min(Math.max(v2Cursor, 0), Math.max(points.length - 1, 0));
  const safeIndex =
    effectivePreset === 'v2'
      ? Math.min(Math.round(clampedV2Cursor), Math.max(points.length - 1, 0))
      : Math.min(index, Math.max(points.length - 1, 0));
  const activeV2Point = effectivePreset === 'v2' ? matchedV2Points[safeIndex] : undefined;
  const point = points[safeIndex];
  const estimated = point?.estimated ?? [];
  const needsSexPrompt = profile.sex === null && !profileDismissed;

  const updateProfile = (changes: Partial<typeof profile>) =>
    setProfile((current) => ({ ...current, ...changes }));

  if (loading && ((effectivePreset === 'v2' && !v2Response) || (effectivePreset !== 'v2' && !active))) {
    return <Loading label={t('twinLoading')} />;
  }
  if ((effectivePreset !== 'v2' && !active) || !point) {
    return (
      <div className="space-y-4">
        <h1 className="text-2xl font-semibold text-white">{t('twinTitle')}</h1>
        {error ? (
          <ErrorNote message={error} />
        ) : (
          <p className="text-sm text-slate-300">{t('twinNoData')}</p>
        )}
        <div className="flex flex-wrap gap-2">
          {(['study', 'studio', 'v2'] as TwinPreset[]).map((preset) => (
            <button
              key={preset}
              type="button"
              onClick={() => updateProfile({ preset })}
              className="rounded-md border border-slate-700 px-3 py-1 text-sm text-slate-300"
            >
              {t(preset === 'study' ? 'twinStudy' : preset === 'studio' ? 'twinStudio' : 'twinV2')}
            </button>
          ))}
        </div>
      </div>
    );
  }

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
          {effectivePreset === 'v2' ? (
            <TwinDeltaScene
              baseMeshUrl={api.twinBaseMeshUrl(presentation)}
              studioAssetUrl={assetUrlFor('studio', presentation)}
              hairUrl={hairUrlFor(effectivePreset, presentation, profile.hairStyle)}
              points={matchedV2Points}
              cursor={clampedV2Cursor}
              skinColor={profile.skin}
              hairColor={profile.hair}
              eyeColor={profile.eyes}
              autoRotate={profile.autoRotate}
              showHeatmap={showHeatmap}
              heatmapBaselineHint={t('twinHeatmapBaseline')}
              cameraPreset={cameraPreset}
              ariaLabel={t('twinSceneAlt')}
              fallbackLabel={t('twinFallback')}
            />
          ) : active ? (
            <TwinScene
              modelUrl={active.assetUrl}
              hairUrl={hairUrlFor(active.preset, presentation, profile.hairStyle)}
              point={point}
              reference={active.response.reference}
              profile={profile}
              ariaLabel={t('twinSceneAlt')}
              fallbackLabel={t('twinFallback')}
            />
          ) : null}
          {error ? (
            <p className="absolute left-2 top-2 z-10 rounded-md border border-red-500/40 bg-red-950/80 px-2 py-1 text-xs text-red-200">
              {error}
            </p>
          ) : null}
          <CalloutLayer point={point} enabled={profile.callouts} />
          {effectivePreset === 'v2' && activeV2Point ? (
            <div className="absolute right-2 top-2 z-10 rounded-md border border-sky-400/40 bg-slate-950/80 px-2.5 py-1 text-xs text-sky-200">
              {t('twinTierLabel')}: <strong>{activeV2Point.state.composition_tier} · {activeV2Point.state.geometry_tier}</strong>
              <span className="ml-2 text-slate-400">({v2Response?.engine})</span>
            </div>
          ) : null}
          {point.model_approximate ? (
            <p className="absolute bottom-2 left-2 right-2 rounded-md border border-amber-500/40 bg-amber-950/70 px-2 py-1 text-xs text-amber-200">
              {t('twinApprox')}
            </p>
          ) : null}
        </div>

        <aside className="space-y-4 rounded-xl border border-slate-800 bg-slate-900/40 p-4 text-sm">
          <div>
            <p className="text-xs uppercase tracking-wide text-slate-400">{t('twinPreset')}</p>
            <div className="mt-2 flex flex-wrap gap-2">
              {(['study', 'studio', 'v2'] as TwinPreset[]).map((preset) => (
                <button
                  key={preset}
                  type="button"
                  onClick={() => {
                    setPlaying(false);
                    updateProfile({ preset });
                  }}
                  aria-pressed={effectivePreset === preset}
                  className={`rounded-md border px-2 py-1 text-xs ${
                    effectivePreset === preset
                      ? 'border-sky-400/60 bg-sky-500/15 text-sky-200'
                      : 'border-slate-700 text-slate-400'
                  }`}
                >
                  {t(preset === 'study' ? 'twinStudy' : preset === 'studio' ? 'twinStudio' : 'twinV2')}
                </button>
              ))}
            </div>
          </div>

          {effectivePreset === 'v2' ? (
            <div className="space-y-2 rounded-md border border-slate-800 bg-slate-950/50 p-2">
              <label className="flex items-center gap-2 text-xs text-slate-300">
                <input
                  type="checkbox"
                  checked={useFiltered}
                  onChange={(event) => setUseFiltered(event.target.checked)}
                />
                {useFiltered ? t('twinFiltered') : t('twinRaw')}
              </label>
              <label className="flex items-center gap-2 text-xs text-slate-300">
                <input
                  type="checkbox"
                  checked={showHeatmap}
                  onChange={(event) => {
                    const checked = event.target.checked;
                    setShowHeatmap(checked);
                    if (checked && clampedV2Cursor < 0.05 && matchedV2Points.length > 1) {
                      setPlaying(false);
                      setV2Cursor(matchedV2Points.length - 1);
                    }
                  }}
                />
                {t('twinHeatmap')}
              </label>
              <div className="flex flex-wrap gap-1 pt-1">
                {(
                  [
                    ['front', 'twinCamFront'],
                    ['threeq', 'twinCamThreeQ'],
                    ['side', 'twinCamSide'],
                    ['back', 'twinCamBack'],
                  ] as const
                ).map(([cam, labelKey]) => (
                  <button
                    key={cam}
                    type="button"
                    onClick={() => setCameraPreset(cam)}
                    aria-pressed={cameraPreset === cam}
                    className={`rounded border px-2 py-0.5 text-[11px] ${
                      cameraPreset === cam
                        ? 'border-sky-400/60 bg-sky-500/15 text-sky-200'
                        : 'border-slate-700 text-slate-400'
                    }`}
                  >
                    {t(labelKey)}
                  </button>
                ))}
              </div>
              {activeV2Point ? (
                <div className="border-t border-slate-800 pt-2 text-[11px] text-slate-300">
                  <p className="mb-1 text-slate-400">{t('twinUncertainty')}</p>
                  {(['waist_cm', 'hip_cm', 'chest_cm', 'volume_l'] as const).map((mkey) => {
                    const val = activeV2Point.achieved[mkey];
                    const sd = activeV2Point.uncertainty_sd[mkey];
                    if (val === undefined) return null;
                    const unit = mkey === 'volume_l' ? 'L' : 'cm';
                    return (
                      <div key={mkey} className="flex justify-between font-mono">
                        <span className="text-slate-400">{mkey.replace('_', ' ')}</span>
                        <span>
                          {val.toFixed(1)} {sd !== undefined ? `± ${sd.toFixed(1)}` : ''} {unit}
                        </span>
                      </div>
                    );
                  })}
                </div>
              ) : null}
            </div>
          ) : null}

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

          {(effectivePreset === 'studio' || effectivePreset === 'v2') && (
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

          {!demoMode && (needsSexPrompt || showProfile) && (
            <div className="space-y-3 rounded-md border border-amber-500/40 bg-amber-950/30 p-2.5">
              <p className="text-xs uppercase tracking-wide text-amber-200">{t('twinShapeProfile')}</p>
              <p className="text-xs text-slate-300">{t('twinShapeHint')}</p>

              <div className="space-y-2 border-t border-amber-500/20 pt-2">
                <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-300">
                  {t('twinShapeTraitsHeading')}
                </p>
                <div>
                  <p className="text-xs text-slate-400">{t('twinShapeSex')}</p>
                  <div className="mt-1 flex gap-2">
                    {(['masculine', 'feminine'] as TwinPresentation[]).map((option) => (
                      <button
                        key={option}
                        type="button"
                        onClick={() => {
                          updateProfile({ sex: option, presentation: option });
                          setDraftProfile((cur) => ({ ...cur, sex: option, presentation: option }));
                        }}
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
                  ] as const
                ).map(([labelKey, field, min, max]) => (
                  <label key={field} className="block text-xs text-slate-300">
                    {t(labelKey)}
                    <input
                      type="number"
                      min={min}
                      max={max}
                      value={draftProfile[field] ?? ''}
                      onChange={(event) => {
                        const raw = event.target.value.trim();
                        const value = Number(raw);
                        setDraftProfile((cur) => ({
                          ...cur,
                          [field]: raw !== '' && Number.isFinite(value) && value >= min && value <= max ? value : null,
                        }));
                      }}
                      className="mt-1 w-full rounded border border-slate-700 bg-slate-900 px-2 py-1 text-sm text-white"
                    />
                  </label>
                ))}
              </div>

              <div className="space-y-2 border-t border-amber-500/20 pt-2">
                <p className="text-[11px] font-semibold uppercase tracking-wide text-sky-200">
                  {t('twinShapeCalibrationHeading')}
                </p>
                <p className="text-[11px] text-slate-400">{t('twinShapeCalibrationHint')}</p>
                <div>
                  <label className="block text-xs text-slate-300">
                    {t('twinShapeCalibrationDate')}
                    <input
                      type="date"
                      value={draftProfile.calibrationDate ?? ''}
                      onChange={(event) => {
                        const val = event.target.value.trim();
                        setDraftProfile((cur) => ({
                          ...cur,
                          calibrationDate: /^\d{4}-\d{2}-\d{2}$/.test(val) ? val : null,
                        }));
                      }}
                      className="mt-1 w-full rounded border border-slate-700 bg-slate-900 px-2 py-1 text-xs text-white"
                    />
                  </label>
                  <button
                    type="button"
                    onClick={() =>
                      setDraftProfile((cur) => ({ ...cur, calibrationDate: point.date }))
                    }
                    className="mt-1 text-[11px] text-sky-300 underline"
                  >
                    {t('twinShapeUseSliderDate')} ({point.date})
                  </button>
                </div>
                {(
                  [
                    ['twinShapeWaist', 'waistCm', 50, 220],
                    ['twinShapeHip', 'hipCm', 50, 220],
                    ['twinShapeChest', 'chestCm', 50, 220],
                  ] as const
                ).map(([labelKey, field, min, max]) => (
                  <label key={field} className="block text-xs text-slate-300">
                    {t(labelKey)}
                    <input
                      type="number"
                      min={min}
                      max={max}
                      value={draftProfile[field] ?? ''}
                      onChange={(event) => {
                        const raw = event.target.value.trim();
                        const value = Number(raw);
                        const parsed =
                          raw !== '' && Number.isFinite(value) && value >= min && value <= max ? value : null;
                        setDraftProfile((cur) => ({
                          ...cur,
                          [field]: parsed,
                          calibrationDate: parsed !== null ? (cur.calibrationDate ?? point.date) : cur.calibrationDate,
                        }));
                      }}
                      className="mt-1 w-full rounded border border-slate-700 bg-slate-900 px-2 py-1 text-sm text-white"
                    />
                  </label>
                ))}
              </div>

              {estimated.includes('age_years') && (
                <p className="text-xs text-amber-200">{t('twinShapeMetabolic')}</p>
              )}
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  onClick={() => {
                    const hasAnyTape =
                      draftProfile.waistCm !== null ||
                      draftProfile.hipCm !== null ||
                      draftProfile.chestCm !== null;
                    updateProfile({
                      heightCm: draftProfile.heightCm,
                      ageYears: draftProfile.ageYears,
                      calibrationDate: hasAnyTape ? (draftProfile.calibrationDate ?? point.date) : null,
                      waistCm: draftProfile.waistCm,
                      hipCm: draftProfile.hipCm,
                      chestCm: draftProfile.chestCm,
                    });
                    setShowProfile(false);
                    setProfileDismissed(true);
                  }}
                  className="rounded-md border border-sky-400/50 bg-sky-500/15 px-2 py-1 text-xs text-sky-200 hover:bg-sky-500/25"
                >
                  {t('twinShapeApply')}
                </button>
                <button
                  type="button"
                  onClick={() => {
                    const cleared = {
                      heightCm: null,
                      ageYears: null,
                      calibrationDate: null,
                      waistCm: null,
                      hipCm: null,
                      chestCm: null,
                    };
                    setDraftProfile((cur) => ({ ...cur, ...cleared }));
                    updateProfile(cleared);
                    setShowProfile(false);
                    setProfileDismissed(true);
                  }}
                  className="rounded-md border border-amber-500/40 px-2 py-1 text-xs text-amber-200 hover:bg-amber-500/10"
                >
                  {t('twinShapeClear')}
                </button>
              </div>
            </div>
          )}
          {!demoMode && !needsSexPrompt && !showProfile && (
            <div className="space-y-1.5">
              {(profile.waistCm !== null || profile.hipCm !== null || profile.chestCm !== null) && (
                <p className="rounded border border-sky-500/40 bg-sky-950/30 px-2 py-1 text-[11px] text-sky-200">
                  {t('twinShapeCalibratedOn')} ({profile.calibrationDate ?? points[points.length - 1]?.date ?? ''}):{' '}
                  {[
                    profile.waistCm !== null ? `${t('twinWaist')} ${profile.waistCm} cm` : null,
                    profile.hipCm !== null ? `Hip ${profile.hipCm} cm` : null,
                    profile.chestCm !== null ? `Chest ${profile.chestCm} cm` : null,
                  ]
                    .filter(Boolean)
                    .join(' · ')}
                </p>
              )}
              <button
                type="button"
                onClick={() => {
                  setDraftProfile(profile);
                  setShowProfile(true);
                }}
                className="text-xs text-sky-300 underline"
              >
                {t('twinShapeEdit')}
              </button>
            </div>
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
          {effectivePreset === 'v2' && points.length > 1 ? (
            <button
              type="button"
              onClick={() => setPlaying((p) => !p)}
              className="rounded-md border border-sky-400/50 bg-sky-500/15 px-3 py-1 text-xs text-sky-200"
            >
              {t(playing ? 'twinPause' : 'twinPlay')}
            </button>
          ) : null}
          <label htmlFor="twin-date" className="text-xs uppercase tracking-wide text-slate-400">
            {t('twinDate')}
          </label>
          <input
            id="twin-date"
            type="range"
            min={0}
            max={Math.max(points.length - 1, 0)}
            step={effectivePreset === 'v2' ? 0.05 : 1}
            value={effectivePreset === 'v2' ? clampedV2Cursor : safeIndex}
            onChange={(event) => {
              const val = Number(event.target.value);
              if (effectivePreset === 'v2') {
                setPlaying(false);
                setV2Cursor(val);
              } else {
                setIndex(val);
              }
            }}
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
                setV2Cursor(0);
                setPlaying(false);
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
