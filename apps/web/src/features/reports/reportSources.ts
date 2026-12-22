import type { ReportData } from './documentContent';

export function sourceDomain(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./i, '').toLowerCase();
  } catch {
    return '未知域名';
  }
}

export function referenceDomains(report: ReportData): Map<string, string> {
  const nativeDomains = new Map(
    report.search_sources?.map((source) => [source.evidence_id, source.domain]),
  );
  return new Map(
    report.references?.map((reference) => [
      reference.evidence_id,
      nativeDomains.get(reference.evidence_id) ?? sourceDomain(reference.url),
    ]),
  );
}
