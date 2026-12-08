// @vitest-environment node
/**
 * Evidence integrity (A25, host, I146 tree): the review-fix slice's committed
 * docs/evidence/I146/summary.json is structurally honest — it re-affirms the
 * acceptance IDs this slice touched (A43, A45 from the embedded spec; A21,
 * whose off-by-default test was the review's flake subject) with a valid
 * status; every PASS points at JUnit testcases in THIS slice's junit that
 * exist, passed, and cover the required engines (judged from the JUnit file
 * path, like scripts/verify_evidence.py); non-PASS entries carry notes.
 * The slice's own receipts are pinned too: the RED junit must still contain
 * the EAFNOSUPPORT failure (the review's exact error, pre-fix), the four
 * GREEN junit files (both engines x both stack states) must contain the same
 * testcases passing, and the disclosed no-IPv6 probe + the a21 flake
 * investigation must be committed. The digest freshness and plan-wide
 * accounting are scripts/verify_evidence.py, run by scripts/verify.sh.
 */
import { describe, expect, it } from 'vitest';
import { existsSync, readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..', '..');
const EV = join(ROOT, 'docs', 'evidence', 'I146');
const SUMMARY = join(EV, 'summary.json');

const I146_IDS = ['A43', 'A45', 'A21'] as const;
const WEB_IDS = new Set<string>(['A43', 'A45', 'A21']);
const STATUSES = new Set(['PASS', 'PARTIAL', 'NOT_RUN', 'BLOCKED']);

interface Summary {
  slice: string;
  source_digest: string;
  acceptance: Record<string, { status: string; tests?: string[]; videos?: string[]; notes?: string }>;
}

function readJunitCaseNames(relPath: string): { name: string; failed: boolean }[] {
  const full = join(ROOT, relPath);
  if (!existsSync(full)) return [];
  const xml = readFileSync(full, 'utf-8');
  const out: { name: string; failed: boolean }[] = [];
  const re = /<testcase\b([^>]*)\/>|<testcase\b([^>]*)>([\s\S]*?)<\/testcase>/g;
  for (const m of xml.matchAll(re)) {
    const attrs = m[1] ?? m[2] ?? '';
    const body = m[3] ?? '';
    const name = attrs
      .match(/\bname="((?:[^"\\]|\\.)*)"/)?.[1]
      ?.replaceAll('\\"', '"')
      .replaceAll('&gt;', '>')
      .replaceAll('&lt;', '<')
      .replaceAll('&quot;', '"')
      .replaceAll('&apos;', "'")
      .replaceAll('&amp;', '&');
    if (!name) continue;
    out.push({ name, failed: /<(failure|error|skipped)\b/.test(body) });
  }
  return out;
}

function junitPathHasEngine(relPath: string, engine: 'chromium' | 'webkit' | 'host'): boolean {
  return new RegExp(`(^|[/_\\-.])${engine}([/_\\-.]|$)`).test(relPath.toLowerCase());
}

const A43_45_TESTCASES = [
  'a43_app_runs_inside_cross_origin_iframe_pick_flow_works_in_frame',
  'a43_copy_in_frame_without_clipboard_allow_falls_back_and_says_so',
  'a45_cross_origin_host_round_trip_load_image_to_result',
  'a45_message_from_non_allowlisted_origin_is_ignored',
];
const A21_TESTCASE = 'a21_model_cleanup_off_by_default_payload_has_no_suggestions';

describe('evidence integrity (A25, I146 review-fix)', () => {
  it('has a summary.json for the I146 slice', () => {
    expect(existsSync(SUMMARY), 'docs/evidence/I146/summary.json must exist').toBe(true);
  });

  it('accounts for every touched acceptance ID with a valid status', () => {
    const summary = JSON.parse(readFileSync(SUMMARY, 'utf-8')) as Summary;
    expect(summary.slice).toBe('I146');
    for (const id of I146_IDS) {
      expect(summary.acceptance[id], `${id} must be accounted for`).toBeDefined();
      expect(STATUSES.has(summary.acceptance[id].status), `${id} status`).toBe(true);
    }
  });

  it('every PASS points at passed JUnit testcases covering the required engines', () => {
    const summary = JSON.parse(readFileSync(SUMMARY, 'utf-8')) as Summary;
    for (const id of I146_IDS) {
      const entry = summary.acceptance[id];
      if (entry.status !== 'PASS') continue;
      expect(entry.tests, `${id} PASS must cite at least one junit ref`).toBeDefined();
      expect(entry.tests!.length, `${id} PASS must cite at least one junit ref`).toBeGreaterThan(0);
      const seen = new Set<'chromium' | 'webkit' | 'host'>();
      for (const testRef of entry.tests!) {
        const m = testRef.match(/^junit:([^:]+)::(.+)$/);
        expect(m, `${id}: malformed ref ${testRef}`).toBeTruthy();
        const [, rel, testcase] = m!;
        const cases = readJunitCaseNames(rel);
        const found = cases.find((c) => c.name === testcase);
        expect(found, `${id}: testcase ${testcase} missing in ${rel}`).toBeTruthy();
        expect(found!.failed, `${id}: testcase ${testcase} did not pass in ${rel}`).toBe(false);
        if (junitPathHasEngine(rel, 'chromium')) seen.add('chromium');
        if (junitPathHasEngine(rel, 'webkit')) seen.add('webkit');
        if (junitPathHasEngine(rel, 'host')) seen.add('host');
      }
      if (WEB_IDS.has(id)) {
        expect(seen.has('chromium'), `${id} (web) needs a chromium-engine ref`).toBe(true);
        expect(seen.has('webkit'), `${id} (web) needs a webkit-engine ref`).toBe(true);
      }
    }
  });

  it('the GREEN junit files carry the same a43/a45 testcases passing in BOTH stack states', () => {
    for (const file of [
      'chromium-ipv6-e2e.xml',
      'chromium-no-ipv6-e2e.xml',
      'webkit-ipv6-e2e.xml',
      'webkit-no-ipv6-e2e.xml',
    ]) {
      const cases = readJunitCaseNames(`docs/evidence/I146/junit/${file}`);
      for (const tc of A43_45_TESTCASES) {
        const found = cases.find((c) => c.name === tc);
        expect(found, `${file} must contain ${tc}`).toBeTruthy();
        expect(found!.failed, `${tc} must have passed in ${file}`).toBe(false);
      }
    }
  });

  it('the RED junit still records the pre-fix EAFNOSUPPORT failure in both engines', () => {
    for (const file of ['red-chromium-e2e.xml', 'red-webkit-e2e.xml']) {
      const full = join(EV, 'junit', file);
      expect(existsSync(full), `${file} must be committed`).toBe(true);
      const xml = readFileSync(full, 'utf-8');
      expect(xml, `${file} must record the review's exact error`).toContain('EAFNOSUPPORT');
      expect(xml, `${file} must record the failing host-server bind`).toContain(':::4199');
      const cases = readJunitCaseNames(`docs/evidence/I146/junit/${file}`);
      const failed = cases.find(
        (c) => c.name === 'a43_app_runs_inside_cross_origin_iframe_pick_flow_works_in_frame' && c.failed,
      );
      expect(failed, `${file}: the a43 pick-flow testcase must be the failed one`).toBeTruthy();
    }
  });

  it('the disclosed probe, the investigation note and the receipts are committed', () => {
    for (const rel of [
      'scripts/i146_no_ipv6_probe.c',
      'scripts/lib/listen-loopback.mjs',
      'scripts/lib/listen-loopback.d.mts',
      'src/tools/listen-loopback.test.ts',
      'docs/evidence/I146/red.log',
      'docs/evidence/I146/green.log',
      'docs/evidence/I146/a21-flake-investigation.md',
      'docs/evidence/I146/versions.json',
      'docs/evidence/I146/gallery-script.log',
      'docs/evidence/I146/demo-script.log',
    ]) {
      expect(existsSync(join(ROOT, rel)), `${rel} must be committed`).toBe(true);
    }
    // The red receipt discloses the probe method (G1): no real kernel switch
    // exists on this container — the log must show the attempts.
    const red = readFileSync(join(EV, 'red.log'), 'utf-8');
    expect(red).toContain('DISCLOSED PROBE');
    expect(red).toContain('Operation not permitted');
  });

  it('the a21 junit files record the flake-subject testcase passing in both engines', () => {
    for (const file of ['chromium-a21-e2e.xml', 'webkit-a21-e2e.xml']) {
      const cases = readJunitCaseNames(`docs/evidence/I146/junit/${file}`);
      const found = cases.find((c) => c.name === A21_TESTCASE);
      expect(found, `${file} must contain ${A21_TESTCASE}`).toBeTruthy();
      expect(found!.failed, `${A21_TESTCASE} must have passed in ${file}`).toBe(false);
    }
  });
});
