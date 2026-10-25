const STAGES = {
  researcher: 'проверка фактов', news_expert: 'разбор новостей',
  reasoned_reviewer: 'ревью экспертных выводов', strategist: 'подготовка стратегии',
  strategy_reviewer: 'ревью стратегии',
};

export function uncoveredNewsFacts(report) {
  const events = new Map(report.sources.map(s => [s.source_id, s.cluster_id || s.source_id]));
  const eventId = evidence => events.get(evidence.source_id) || evidence.source_id;
  const covered = new Set([...report.expert_cards, ...report.strategy_cards].flatMap(c => c.fact_ids));
  const coveredEvents = new Set(report.facts.filter(f => covered.has(f.id)).flatMap(f => f.evidence.map(eventId)));
  const excluded = new Set((report.excluded_events || []).filter(e => e.attempts === 2).flatMap(e => e.fact_ids));
  return report.facts.filter(f => !excluded.has(f.id) && !covered.has(f.id) && !f.evidence.some(e => coveredEvents.has(eventId(e))));
}

export function partialAnalysisMessage(report) {
  const coverage = report.coverage;
  if (!coverage) return 'Анализ готов частично. Показаны только проверенные выводы.';
  const reasons = [];
  const missing = coverage.uninterpreted_fact_ids?.length || 0;
  if (missing) reasons.push(`Фактов без подтверждённого разбора: ${missing}.`);
  const failed = [...new Set(coverage.failed_stages || [])].map(role => STAGES[role] || 'проверка анализа');
  if (failed.length) reasons.push(`Не завершены этапы: ${failed.join(', ')}.`);
  if (!coverage.personal_opinions) reasons.push('Персональные выводы пока не прошли проверку.');
  return ['Анализ готов частично. Показаны только проверенные выводы.', ...reasons].join(' ');
}
