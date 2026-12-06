import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import {
  createPolicyEngine,
  type ComplianceRules,
  type RefusalCategory,
} from '../src/demo/policy.ts';

interface Gate1Case {
  id: string;
  text: string;
  expected_category: RefusalCategory | null;
}

interface Gate2Case {
  id: string;
  texts: string[];
  allowed_numbers: number[];
  cited_ids: string[];
  known_evidence_ids: string[];
  correlation_ids: string[];
  tentative_ids: string[];
  experimental: boolean;
  expected_ok: boolean;
  expected_violations: string[];
}

interface GoldenFixtures {
  gate1_cases: Gate1Case[];
  gate2_cases: Gate2Case[];
}

const here = dirname(fileURLToPath(import.meta.url));
const repoRoot = resolve(here, '..', '..', '..');

const rules = JSON.parse(
  readFileSync(resolve(repoRoot, 'data', 'compliance-rules.json'), 'utf-8'),
) as ComplianceRules;
const golden = JSON.parse(
  readFileSync(resolve(repoRoot, 'tests', 'fixtures', 'compliance-golden.json'), 'utf-8'),
) as GoldenFixtures;

const engine = createPolicyEngine(rules);

let failures = 0;

for (const c of golden.gate1_cases) {
  const actual = engine.classifyProhibitedIntent(c.text);
  if (actual !== c.expected_category) {
    console.error(`Gate 1 mismatch [${c.id}]: expected=${c.expected_category} actual=${actual}`);
    failures += 1;
  }
}

for (const c of golden.gate2_cases) {
  const fn = c.experimental ? engine.verifyExperimentalCompliance : engine.verifyTextCompliance;
  const res = fn({
    texts: c.texts,
    allowedNumbers: new Set(c.allowed_numbers),
    citedIds: c.cited_ids,
    knownEvidenceIds: new Set(c.known_evidence_ids),
    correlationIds: new Set(c.correlation_ids),
    tentativeIds: new Set(c.tentative_ids),
  });
  if (res.ok !== c.expected_ok) {
    console.error(
      `Gate 2 mismatch [${c.id}]: expected_ok=${c.expected_ok} actual_ok=${res.ok} violations=${res.policy_violations.join(',')} unsourced=${res.unsourced_numbers.join(',')}`,
    );
    failures += 1;
  }
  for (const expectedV of c.expected_violations) {
    if (!res.policy_violations.includes(expectedV)) {
      console.error(
        `Gate 2 missing violation [${c.id}]: expected=${expectedV} actual=${res.policy_violations.join(',')}`,
      );
      failures += 1;
    }
  }
}

const total = golden.gate1_cases.length + golden.gate2_cases.length;
if (failures > 0) {
  console.error(`Policy parity FAILED: ${failures}/${total} case(s) failed.`);
  process.exit(1);
}
console.log(`Policy parity PASSED: ${total}/${total} Gate 1 & Gate 2 golden cases matched.`);
