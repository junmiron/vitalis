import { useI18n } from '../../i18n/LanguageProvider';
import type { StringKey } from '../../i18n/strings';
import type { TwinInputsOut, TwinPointRow } from '../../api/client';

interface CalloutConfig {
  id: string;
  labelKey: StringKey;
  left: number;
  top: number;
  anchorX: number;
  anchorY: number;
  estimatedKey: string | null;
  format: (inputs: TwinInputsOut) => string | null;
}

const CALLOUTS: CalloutConfig[] = [
  {
    id: 'weight',
    labelKey: 'twinWeight',
    left: 4,
    top: 14,
    anchorX: 50,
    anchorY: 52,
    estimatedKey: null,
    format: (inputs) => `${inputs.weight_kg.toFixed(1)} kg`,
  },
  {
    id: 'body_fat',
    labelKey: 'twinBodyFat',
    left: 72,
    top: 20,
    anchorX: 52,
    anchorY: 58,
    estimatedKey: 'body_fat_pct',
    format: (inputs) =>
      inputs.body_fat_pct == null ? null : `${inputs.body_fat_pct.toFixed(1)} %`,
  },
  {
    id: 'muscle',
    labelKey: 'twinMuscle',
    left: 3,
    top: 44,
    anchorX: 37,
    anchorY: 38,
    estimatedKey: 'muscle_kg',
    format: (inputs) => `${inputs.muscle_kg.toFixed(1)} kg`,
  },
  {
    id: 'bmi',
    labelKey: 'twinBmi',
    left: 77,
    top: 46,
    anchorX: 63,
    anchorY: 41,
    estimatedKey: 'bmi',
    format: (inputs) => (inputs.bmi == null ? null : inputs.bmi.toFixed(1)),
  },
  {
    id: 'waist',
    labelKey: 'twinWaist',
    left: 74,
    top: 72,
    anchorX: 50,
    anchorY: 62,
    estimatedKey: null,
    format: (inputs) => (inputs.waist_cm == null ? null : `${inputs.waist_cm.toFixed(1)} cm`),
  },
  {
    id: 'visceral',
    labelKey: 'twinVisceral',
    left: 6,
    top: 76,
    anchorX: 47,
    anchorY: 67,
    estimatedKey: null,
    format: (inputs) =>
      inputs.visceral_fat == null ? null : inputs.visceral_fat.toFixed(0),
  },
];

interface CalloutLayerProps {
  point: TwinPointRow;
  enabled: string[];
}

export function CalloutLayer({ point, enabled }: CalloutLayerProps) {
  const { t } = useI18n();
  const visible = CALLOUTS.filter(
    (callout) => enabled.includes(callout.id) && callout.format(point.inputs) !== null,
  );
  if (visible.length === 0) return null;

  return (
    <div className="pointer-events-none absolute inset-0" aria-hidden="true">
      <svg
        className="absolute inset-0 h-full w-full"
        viewBox="0 0 100 100"
        preserveAspectRatio="none"
      >
        {visible.map((callout) => (
          <line
            key={callout.id}
            x1={callout.anchorX}
            y1={callout.anchorY}
            x2={callout.left + (callout.left < 50 ? 14 : 0)}
            y2={callout.top + 4}
            stroke="rgba(125, 211, 252, 0.65)"
            strokeWidth="0.25"
            vectorEffect="non-scaling-stroke"
          />
        ))}
        {visible.map((callout) => (
          <circle
            key={`${callout.id}-dot`}
            cx={callout.anchorX}
            cy={callout.anchorY}
            r="0.8"
            fill="#7dd3fc"
          />
        ))}
      </svg>
      {visible.map((callout) => (
        <div
          key={`${callout.id}-label`}
          className="absolute rounded-md border border-sky-400/25 bg-[#070c1b]/85 px-2 py-1 text-xs text-slate-100 shadow-sm"
          style={{ left: `${callout.left}%`, top: `${callout.top}%` }}
        >
          <span className="text-slate-400">{t(callout.labelKey)}</span>{' '}
          <strong className="font-semibold text-sky-200">{callout.format(point.inputs)}</strong>
          {callout.estimatedKey && (point.estimated ?? []).includes(callout.estimatedKey) ? (
            <span className="ml-1 text-[10px] text-amber-300">({t('twinEstimated')})</span>
          ) : null}
        </div>
      ))}
    </div>
  );
}
