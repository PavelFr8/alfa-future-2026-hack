const STAGES = {
  researcher: 'проверка фактов', news_expert: 'разбор новостей',
  reasoned_reviewer: 'ревью экспертных выводов', strategist: 'подготовка стратегии',
  strategy_reviewer: 'ревью стратегии',
};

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
